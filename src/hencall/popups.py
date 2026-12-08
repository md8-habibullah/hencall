"""The built-in popup and reminder strip, for desktops without the Noctalia plugin.

Nothing here imports GTK: this module decides when the window process is needed and starts it, and holds the
wording and sizes the windows use, so all of that can be tested without a display. gtkui.py does the drawing.

The windows are a separate, short-lived process: it is started when there is something to show and quits when
there is nothing left, so it uses no memory the rest of the time.
"""

from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Callable

CHECK_TIMEOUT = 8.0
RETRY_AFTER = 60.0  # after finding that windows cannot be drawn, look again no sooner than this
EARLY_EXIT = 5.0  # a window process that fails this quickly cannot draw here at all
RESTART_GAP = 2.0  # one that quits at once (another already has the windows) is not started again and again
SYSTEM_PYTHON = "/usr/bin/python3"  # the distribution's GTK bindings are installed for this one

# how see-through the card is, by the "glass" setting: more solid than the Noctalia plugin's cards, because
# without a blur rule in the compositor the windows behind stay sharp and would compete with the words
BODY_ALPHA = {"popup": {"clear": 0.91, "balanced": 0.96, "solid": 1.0},
              "strip": {"clear": 0.96, "balanced": 0.98, "solid": 1.0}}


def pythons() -> list[str]:
    """Interpreters worth trying: the one running now, then the system one (a venv or pyenv has no GTK)."""
    found = [sys.executable]
    if os.path.exists(SYSTEM_PYTHON) and os.path.realpath(SYSTEM_PYTHON) != os.path.realpath(sys.executable):
        found.append(SYSTEM_PYTHON)
    return found


def command(python: str, *args: str) -> tuple[list[str], dict]:
    """How to start `hencall ui` from this copy of the package."""
    env = dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parent.parent))
    env.setdefault("GSK_RENDERER", "cairo")  # a few cards need no GPU, and it uses much less memory
    return [python, "-m", "hencall", "ui", *args], env


class Popups:
    def __init__(self, log: Callable[[str], None], clock: Callable[[], float] = time.monotonic):
        self.log = log
        self.clock = clock
        self.python: str | None = None  # the interpreter that can draw, once found
        self.checked: float | None = None
        self.proc: subprocess.Popen | None = None
        self.started = 0.0

    def available(self) -> bool:
        """Can windows be drawn here? (A Wayland session with layer-shell, and GTK installed.)"""
        if self.python:
            return True
        if not os.environ.get("WAYLAND_DISPLAY"):
            return False
        now = self.clock()
        if self.checked is not None and now - self.checked < RETRY_AFTER:
            return False
        self.checked = now
        for python in pythons():
            cmd, env = command(python, "--check")
            try:
                done = subprocess.run(cmd, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                      stderr=subprocess.DEVNULL, timeout=CHECK_TIMEOUT)
            except (OSError, subprocess.SubprocessError):
                continue
            if done.returncode == 0:
                self.python = python
                return True
        return False

    def show(self) -> None:
        """Make sure the window process is running. It reads the state file itself and quits on its own."""
        if self.proc is not None:
            code = self.proc.poll()
            if code is None:
                return
            age = self.clock() - self.started
            if code != 0 and age < EARLY_EXIT:
                # stop promising popups for a while, so the next one arrives as a notification instead
                self.log(f"the built-in popup could not start (exit {code})")
                self.proc, self.python, self.checked = None, None, self.clock()
                return
            if age < RESTART_GAP:
                return
            self.proc = None
        if not self.available():
            return
        cmd, env = command(self.python)  # type: ignore[arg-type]
        try:
            self.proc = subprocess.Popen(cmd, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL)
        except OSError as err:
            self.log(f"could not start the built-in popup: {err}")
            return
        self.started = self.clock()


# -- what the windows say ---------------------------------------------------
def snooze_choices(minutes: int) -> list[int]:
    """The strip's snooze buttons: your own length, then up to two longer ones (1, 5, 10 by default)."""
    minutes = max(1, int(minutes))
    return ([minutes] + [m for m in (5, 10, 15, 30) if m > minutes])[:3]


def span(minutes: int) -> str:
    if minutes < 60:
        return f"{minutes} min"
    hours, rest = divmod(minutes, 60)
    return f"{hours} h" if not rest else f"{hours} h {rest} min"


def strip_note(nudge: dict) -> str:
    """The quiet line under the reminders (the seconds left are shown next to it)."""
    note = []
    if int(nudge.get("minutes") or 0) >= 1:
        note.append(f"{span(int(nudge['minutes']))} at the screen")
    if nudge.get("again"):
        note.append(f"repeat {nudge['again']} of {nudge.get('repeats')}")
    return ", ".join(note) if note else "closes in"


def time_left(deadline: float, total: float, now: float) -> tuple[int, float]:
    """Whole seconds still to go, and the share of the whole time they are."""
    left = max(0.0, deadline - now)
    return int(-(-left // 1)), min(1.0, left / max(1.0, total))


def ring_hint(ring: dict, seconds: int) -> str:
    if seconds <= 0:
        return "Finishing"
    unit = "second" if seconds == 1 else "seconds"
    return f"{'The sound stops' if ring.get('sound') else 'This closes'} in {seconds} {unit}"


def to_show(state: dict) -> tuple[dict | None, dict | None]:
    """(alarm screen, reminder strip) from the state file; only what wants a window."""
    ring, nudge = state.get("ringing"), state.get("nudge")
    return (ring if ring and ring.get("popup") else None), (nudge if nudge and nudge.get("popup") else None)


def layout_key(ring: dict | None, nudge: dict | None, glass: str) -> tuple:
    """Windows are rebuilt only when this changes; otherwise just the countdown moves."""
    return (
        None if ring is None else (ring.get("started"), tuple((i["id"], i["time"]) for i in ring["items"]),
                                   bool(ring.get("many")), bool(ring.get("dim")), ring.get("dim_level")),
        None if nudge is None else (nudge.get("started"), tuple(i["id"] for i in nudge["items"]),
                                    bool(nudge.get("dim")), nudge.get("dim_level"), nudge.get("again")),
        glass,
    )
