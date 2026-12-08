"""The real-world side: sound, notifications, waking the screen, publishing state."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Callable

from . import paths
from .idle import IdleWatcher
from .popups import Popups, to_show

FRONTEND_FRESH_SECONDS = 15.0  # a front end must touch its heartbeat file at least this often
MAX_SOUND_FAILURES = 5
IDLE_AFTER = 120.0  # no key or pointer input for this long means you are not at the screen
PRESENCE_CACHE = 5.0  # how long one look at the lock and monitor state is trusted...
PRESENCE_CACHE_IDLE = 30.0  # ...or this long when idle input is reported anyway (each look runs a few commands)
DISK_EVERY = 300.0  # the reminder counts go to disk at most this often (and when the service stops)


def _player_command(path: str, volume: float) -> list[str] | None:
    """The first audio player found, as a command that plays `path` once."""
    pct = max(0, min(100, round(volume * 100)))
    candidates = [
        ("pw-play", ["pw-play", "--volume", f"{volume:.2f}", path]),
        ("paplay", ["paplay", f"--volume={round(volume * 65536)}", path]),
        ("ffplay", ["ffplay", "-nodisp", "-autoexit", "-loglevel", "quiet", "-volume", str(pct), path]),
        ("mpv", ["mpv", "--no-video", "--really-quiet", f"--volume={pct}", path]),
        ("aplay", ["aplay", "-q", path]),
    ]
    for name, cmd in candidates:
        if shutil.which(name):
            return cmd
    return None


def _query(cmd: list[str], timeout: float = 1.5) -> str | None:
    """Output of a small status command, or None if it is missing, fails or is slow."""
    try:
        done = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout if done.returncode == 0 else None


# Switch the monitors on, tried in this order until one says it worked. Hyprland takes a Lua call when it is
# configured in Lua and the classic words when it is configured the old way; each rejects the other's form.
WAKE_COMMANDS = (
    ["noctalia", "msg", "dpms-on"],
    ["hyprctl", "dispatch", 'hl.dsp.dpms({ action = "on" })'],
    ["hyprctl", "dispatch", "dpms", "on"],
)


def wake_monitors() -> bool:
    """True once a command has switched the screens on. hyprctl can exit 0 and still print an error."""
    for cmd in WAKE_COMMANDS:
        if shutil.which(cmd[0]) is None:
            continue
        try:
            done = subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=2)
        except (OSError, subprocess.SubprocessError):
            continue
        if done.returncode == 0 and "error" not in (done.stdout + done.stderr).lower():
            return True
    return False


def screen_locked() -> bool:
    """True while the screen is locked. Noctalia (like most lockers) tells logind through the session's LockedHint."""
    sessions = (_query(["loginctl", "show-user", str(os.getuid()), "-p", "Sessions", "--value"]) or "").split()
    for session in sessions:
        info = dict(line.split("=", 1) for line in
                    (_query(["loginctl", "show-session", session, "-p", "LockedHint", "-p", "Active"]) or "").splitlines()
                    if "=" in line)
        if info.get("LockedHint") == "yes" and info.get("Active") == "yes":
            return True
    return False


def screens_off() -> bool:
    """True when every monitor is switched off (idle timeout or by hand). Hyprland reports it per monitor."""
    if shutil.which("hyprctl") is None:
        return False
    try:
        monitors = json.loads(_query(["hyprctl", "-j", "monitors"]) or "")
    except ValueError:
        return False
    return bool(monitors) and all(m.get("dpmsStatus") is False for m in monitors)


def fullscreen_window() -> bool:
    """True while the window you are using is full screen (a film, a talk, a game). A maximised one does not
    count. Hyprland gives each window a mode: 0 = normal, 1 = maximised, 2 = full screen (bits, so 3 = both).
    (The workspace's own `hasfullscreen` also turns on for a maximised window, so it is not used.)"""
    if shutil.which("hyprctl") is None:
        return False
    try:
        window = json.loads(_query(["hyprctl", "-j", "activewindow"]) or "")
    except ValueError:
        return False
    mode = window.get("fullscreen") if isinstance(window, dict) else None
    return isinstance(mode, int) and bool(mode & 2)


def away_reason() -> str | None:
    """Why nobody is looking at the screen right now, or None when you are here."""
    if screen_locked():
        return "the screen is locked"
    if screens_off():
        return "the screen is off"
    return None


def player_name() -> str | None:
    cmd = _player_command("x", 1.0)
    return cmd[0] if cmd else None


class SystemEffects:
    """`post(action)` is called from a helper thread when a notification button is pressed."""

    def __init__(self, post: Callable[[str], None] | None = None):
        self.post = post or (lambda action: None)
        self._sound: subprocess.Popen | None = None
        self._sound_args: tuple[str, float] | None = None
        self._sound_failures = 0
        self._notify: subprocess.Popen | None = None
        self._notify_id: str | None = None
        self.idle: IdleWatcher | None = None
        self.popups = Popups(self.log)
        self._wants_window = False  # the last published state has something that needs a popup or strip
        self._looked = 0.0
        self._hidden_since: float | None = None  # locked or screens off since
        self._saved_to_disk = 0.0

    # -- logging -----------------------------------------------------------
    def log(self, message: str) -> None:
        print(message, file=sys.stderr, flush=True)

    # -- state for front ends ---------------------------------------------
    def publish(self, snapshot: dict) -> None:
        snapshot = dict(snapshot, pid=os.getpid())
        path = paths.state_path()
        paths.ensure_runtime_dir()
        fd, tmp = tempfile.mkstemp(dir=path.parent, prefix="state.")
        try:
            with os.fdopen(fd, "w") as fh:
                json.dump(snapshot, fh)
            os.chmod(tmp, 0o600)
            os.replace(tmp, path)
        except BaseException:
            try:
                os.unlink(tmp)
            except FileNotFoundError:
                pass
            raise
        self._wants_window = any(to_show(snapshot))
        self.keep_windows()

    def keep_windows(self) -> None:
        """Without the plugin, the built-in windows must be running while there is something to show."""
        if self._wants_window and not self.plugin_alive():
            self.popups.show()

    def frontend_alive(self) -> bool:
        """Can something draw a popup: the Noctalia plugin, or failing that the built-in windows."""
        return self.plugin_alive() or self.popups.available()

    def plugin_alive(self) -> bool:
        try:
            return time.time() - paths.frontend_path().stat().st_mtime < FRONTEND_FRESH_SECONDS
        except FileNotFoundError:
            return False

    # -- screen ------------------------------------------------------------
    def user_away(self) -> bool:
        return away_reason() is not None

    def fullscreen(self) -> bool:
        return fullscreen_window()

    def connect_idle(self) -> IdleWatcher | None:
        self.idle = IdleWatcher.connect(IDLE_AFTER)
        return self.idle

    def drop_idle(self) -> None:
        if self.idle:
            self.idle.close()
        self.idle = None

    def idle_detection(self) -> bool:
        return self.idle is not None

    def away_since(self, now: float) -> float | None:
        """None while you are at the screen, else the moment you left: no input, locked or screens off."""
        idle = self.idle.idle_since if self.idle else None
        if idle is not None:
            self._looked = 0.0  # look again as soon as there is input
            return min(idle, self._hidden_since) if self._hidden_since is not None else idle
        trust = PRESENCE_CACHE if self.idle is None else PRESENCE_CACHE_IDLE
        if not 0 <= now - self._looked < trust:
            self._looked = now
            if away_reason() is None:
                self._hidden_since = None
            elif self._hidden_since is None:
                self._hidden_since = now
        return self._hidden_since

    # -- reminder counts: in memory, and now and then on disk ------------------
    def load_screen_time(self) -> dict:
        for path in (paths.screen_time_path(), paths.saved_counts_path()):  # the disk copy: after a reboot
            try:
                data = json.loads(path.read_text())
            except (OSError, ValueError):
                continue
            if isinstance(data, dict):
                return data
        return {}

    def save_screen_time(self, data: dict, lasting: bool = False) -> None:
        text = json.dumps(data)
        targets = [paths.screen_time_path()]
        if lasting or not 0 <= time.time() - self._saved_to_disk < DISK_EVERY:  # go easy on the disk
            targets.append(paths.saved_counts_path())
            self._saved_to_disk = time.time()
        for path in targets:
            try:
                path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                tmp = path.with_suffix(".tmp")
                tmp.write_text(text)
                os.chmod(tmp, 0o600)
                os.replace(tmp, path)
            except OSError as err:
                self.log(f"could not save the reminder counts: {err}")

    def wake_screen(self) -> None:
        if not wake_monitors():
            self.log("could not switch the screen on")

    # -- sound -------------------------------------------------------------
    def sound_start(self, path: str, volume: float) -> None:
        file = Path(path).expanduser().resolve() if path else paths.bundled_sound()  # absolute: never read as an option
        if not file.is_file():
            self.log(f"sound file {file} not found, using the bundled sound")
            file = paths.bundled_sound()
        self._sound_args = (str(file), volume)
        self._sound_failures = 0
        self._spawn_sound()

    def _spawn_sound(self) -> None:
        if not self._sound_args:
            return
        cmd = _player_command(*self._sound_args)
        if cmd is None:
            self.log("no audio player found (install pipewire, pulseaudio, ffmpeg or mpv)")
            self._sound_args = None
            return
        try:
            self._sound = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                           stderr=subprocess.DEVNULL, start_new_session=True)
        except OSError as err:
            self.log(f"could not start {cmd[0]}: {err}")
            self._sound = None
            self._sound_failures += 1

    def sound_tick(self) -> None:
        """Play the sound again when it has finished, so it rings until the engine stops it."""
        if not self._sound_args or self._sound_failures >= MAX_SOUND_FAILURES:
            return
        if self._sound is None or self._sound.poll() is not None:
            if self._sound is not None and self._sound.returncode != 0:
                self._sound_failures += 1
            self._spawn_sound()

    def sound_stop(self) -> None:
        self._sound_args = None
        proc, self._sound = self._sound, None
        if proc and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=1)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()

    # -- notifications -----------------------------------------------------
    def notify(self, title: str, body: str, *, actions: bool, snooze_label: str, seconds: int) -> None:
        if not shutil.which("notify-send"):
            self.log("notify-send not found, no notification shown")
            return
        self.notify_close()
        cmd = ["notify-send", "--app-name=HenCall", "--urgency=critical", "--icon=alarm-clock",
               f"--expire-time={seconds * 1000}", "--print-id"]
        if actions:
            cmd += ["--action=stop=Stop", f"--action=snooze={snooze_label}", "--wait"]
        cmd += ["--", title, body]  # "--": a label starting with a dash is text, not an option
        try:
            proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                    stderr=subprocess.DEVNULL, text=True, start_new_session=True)
        except OSError as err:
            self.log(f"could not run notify-send: {err}")
            return
        self._notify = proc
        self._notify_id = None
        threading.Thread(target=self._read_notify, args=(proc,), daemon=True).start()

    def _read_notify(self, proc: subprocess.Popen) -> None:
        """First line is the notification id; with --wait a second line names the button pressed."""
        try:
            assert proc.stdout is not None
            first = proc.stdout.readline().strip()
            if first.isdigit():
                if proc is self._notify:
                    self._notify_id = first
                else:  # the ring ended before we learned the id: remove the notification now
                    self._dbus_close(first)
                    return
            for line in proc.stdout:
                action = line.strip()
                if action in ("stop", "snooze") and proc is self._notify:
                    self.post(action)
                    return
        except (OSError, ValueError):
            return

    def _dbus_close(self, notification_id: str) -> None:
        if not shutil.which("gdbus"):
            return
        try:
            subprocess.Popen(["gdbus", "call", "--session", "--dest", "org.freedesktop.Notifications",
                              "--object-path", "/org/freedesktop/Notifications",
                              "--method", "org.freedesktop.Notifications.CloseNotification", notification_id],
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, start_new_session=True)
        except OSError:
            pass

    def notify_close(self) -> None:
        proc, self._notify = self._notify, None
        notification_id, self._notify_id = self._notify_id, None
        if notification_id:
            self._dbus_close(notification_id)
        if proc and proc.poll() is None:
            proc.terminate()

    def notify_missed(self, title: str, body: str) -> None:
        if not shutil.which("notify-send"):
            return
        try:
            subprocess.Popen(["notify-send", "--app-name=HenCall", "--urgency=normal",
                              "--icon=alarm-clock", "--", title, body],
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, start_new_session=True)
        except OSError:
            pass
