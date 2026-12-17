"""Alarms and settings on disk: JSON files, written atomically, guarded by a lock."""

from __future__ import annotations

import copy
import fcntl
import json
import os
import tempfile
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from . import paths
from .clocks import Clocks
from .model import Alarm

DEFAULT_SETTINGS: dict = {
    "ring_seconds": 20,  # how long an alarm rings if nobody reacts
    "snooze_minutes": 5,  # default snooze length
    "on_timeout": "dismiss",  # after ring_seconds: "dismiss" (counts as missed) or "snooze"
    "grace_minutes": 10,  # an alarm missed while the PC was off/asleep still rings if this recent
    "dim_level": 0.7,  # how dark the screen gets behind the popup (0 to 0.95)
    "wake_screen": True,  # switch the monitor on when an alarm rings
    "volume": 1.0,  # 0 to 1
    "sound_file": "",  # "" = the bundled sound
    "sound_enabled": True,  # master switch for all alarm sound
    "notifications_enabled": True,  # master switch for all alarm notifications
    "timer_extra_minutes": 1,  # the "+ N min" button on a timer that has rung
    "countdown": True,  # bar button: count the last 59 seconds before any alarm, snooze, timer or reminder
    "break_minutes": 5,  # reminders start over after this long away from the screen
    "reminder_seconds": 30,  # how long the reminder strip counts down before it closes itself
    "reminder_snooze_minutes": 1,  # "snooze" on the strip: back after this much more screen time
    "reminder_repeats": 5,  # a strip nobody answers comes back (after the same wait) this many times; 0 = never
    "vary_words": True,  # HenCall's own reminders are worded differently each time
    "calm_minutes": 10,  # at least this long between two different strips (never longer than a reminder's own gap)
    "gentle_wait_minutes": 30,  # a gentle reminder that is due waits this long to join another strip
    "gentle_repeats": 1,  # a gentle strip nobody answers comes back this many times...
    "gentle_repeat_minutes": 10,  # ...after this much more screen time
    "long_break_minutes": 240,  # gentle reminders start over only after this long away (a night, not a tea break)
    "gentle_keep_minutes": 120,  # a gentle reminder at a clock time waits this long for you to be there
    "reminder_dim_level": 0.4,  # the light, click-through dim behind the strip (0 to 0.8)
    "hold_fullscreen": 30,  # a reminder that falls due while a window is full screen waits for it to end, this many minutes at most (0 = never)
    "glass": "clear",  # how see-through the popup and the strip are: "clear", "balanced" or "solid"
    "defaults": {"sound": True, "notify": True, "popup": True, "dim": True},  # for new alarms
}

GLASS_LOOKS = ("clear", "balanced", "solid")

_RANGES = {
    "ring_seconds": (1, 600),
    "snooze_minutes": (1, 120),
    "timer_extra_minutes": (1, 60),
    "grace_minutes": (0, 240),
    "dim_level": (0.0, 0.95),
    "volume": (0.0, 1.0),
    "break_minutes": (1, 60),
    "reminder_seconds": (5, 300),
    "reminder_snooze_minutes": (1, 60),
    "reminder_repeats": (0, 20),
    "calm_minutes": (0, 60),
    "gentle_wait_minutes": (0, 240),
    "gentle_repeats": (0, 20),
    "gentle_repeat_minutes": (1, 60),
    "long_break_minutes": (30, 1440),
    "gentle_keep_minutes": (5, 720),
    "reminder_dim_level": (0.0, 0.8),
    "hold_fullscreen": (0, 180),
}


def normalize_settings(raw: dict | None) -> dict:
    """Merge `raw` over the defaults, drop unknown keys, clamp numbers, fix types."""
    out = copy.deepcopy(DEFAULT_SETTINGS)
    raw = raw or {}
    for key, default in DEFAULT_SETTINGS.items():
        if key not in raw:
            continue
        value = raw[key]
        if key == "defaults":
            if isinstance(value, dict):
                for k in default:
                    if k in value:
                        out["defaults"][k] = bool(value[k])
        elif key in _RANGES:
            lo, hi = _RANGES[key]
            try:
                num = float(value)
            except (TypeError, ValueError):
                continue
            num = min(max(num, lo), hi)
            out[key] = int(num) if isinstance(default, int) else round(num, 2)
        elif key == "on_timeout":
            if value in ("dismiss", "snooze"):
                out[key] = value
        elif key == "glass":
            if value in GLASS_LOOKS:
                out[key] = value
        elif isinstance(default, bool):
            out[key] = bool(value)
        elif isinstance(default, str):
            out[key] = str(value)
    return out


def _write_atomic(path: Path, data: dict) -> None:
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=path.name + ".")
    try:
        with os.fdopen(fd, "w") as fh:
            json.dump(data, fh, indent=2, ensure_ascii=False)
            fh.write("\n")
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except FileNotFoundError:
            pass
        raise


def _read_json(path: Path) -> dict:
    try:
        with open(path) as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except FileNotFoundError:
        return {}
    except json.JSONDecodeError as err:
        raise ValueError(f"{path} is not valid JSON ({err}). Fix or remove it.") from err


class Store:
    """Holds the alarms and settings in memory; `transaction()` is the only way to change them."""

    def __init__(self, alarms_path: Path | None = None, settings_path: Path | None = None,
                 lock_path: Path | None = None):
        self.alarms_path = alarms_path or paths.alarms_path()
        self.settings_path = settings_path or paths.settings_path()
        self.lock_path = lock_path or paths.lock_path()
        self.alarms: list[Alarm] = []
        self.settings: dict = normalize_settings(None)
        self.next_id = 1
        self._stamp: tuple = ()
        self.reload()

    # -- reading -----------------------------------------------------------
    def _disk_stamp(self) -> tuple:
        def mt(p: Path):
            try:
                st = p.stat()
                return (st.st_mtime_ns, st.st_size)
            except FileNotFoundError:
                return None
        return (mt(self.alarms_path), mt(self.settings_path))

    def changed_on_disk(self) -> bool:
        return self._disk_stamp() != self._stamp

    def reload(self) -> None:
        stamp = self._disk_stamp()
        data = _read_json(self.alarms_path)
        alarms = []
        for item in data.get("alarms", []):
            try:
                alarms.append(Alarm.from_dict(item))
            except (ValueError, TypeError):
                continue  # a hand-edited broken record must not stop the others
        self.alarms = alarms
        self.next_id = max([int(data.get("next_id", 1))] + [a.id + 1 for a in alarms])
        self.settings = normalize_settings(_read_json(self.settings_path))
        self._stamp = stamp

    def get(self, alarm_id: int) -> Alarm | None:
        return next((a for a in self.alarms if a.id == alarm_id), None)

    # -- writing -----------------------------------------------------------
    @contextmanager
    def transaction(self) -> Iterator["Store"]:
        """Lock, re-read from disk, let the caller change self, then save."""
        self.lock_path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with open(self.lock_path, "a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            self.reload()
            yield self
            _write_atomic(self.alarms_path, {
                "version": 1,
                "next_id": self.next_id,
                "alarms": [a.to_dict() for a in self.alarms],
            })
            _write_atomic(self.settings_path, self.settings)
            self._stamp = self._disk_stamp()

    def add(self, alarm: Alarm) -> Alarm:
        """Assign an id and append. Call inside `transaction()`."""
        alarm.id = self.next_id
        self.next_id += 1
        alarm.validate()
        self.alarms.append(alarm)
        return alarm

    def remove(self, alarm_id: int) -> bool:
        before = len(self.alarms)
        self.alarms = [a for a in self.alarms if a.id != alarm_id]
        return len(self.alarms) != before


class ClockStore:
    """`clocks.json`: the timers, the stopwatch, its history and the presets. Only the service writes it (it is the
    one owner of every clock); the command line reads it to answer `timer list` while the service is down."""

    def __init__(self, path: Path | None = None):
        self.path = path or paths.clocks_path()
        self.problem = ""  # set when the file could not be read and was set aside

    def load(self, set_aside: bool = True) -> Clocks:
        """The saved clocks. A file that cannot be read must not keep the service from starting: it is set aside
        (`set_aside`; the command line only looks, and leaves it) and the clocks start empty."""
        try:
            return Clocks.from_dict(_read_json(self.path))
        except ValueError as err:
            aside = self.path.with_name(self.path.name + ".broken")
            if set_aside:
                try:
                    os.replace(self.path, aside)
                except OSError:
                    pass
            self.problem = f"{err} Set aside as {aside}; starting with no timers."
            return Clocks()

    def save(self, clocks: Clocks) -> None:
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        _write_atomic(self.path, clocks.to_dict())
