"""Where HenCall keeps its files (XDG base directories)."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

APP = "hencall"


def config_dir() -> Path:
    base = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(base) / APP


def runtime_dir() -> Path:
    """RAM-backed folder for the socket and live state (no disk writes)."""
    base = os.environ.get("XDG_RUNTIME_DIR")
    if base:
        return Path(base) / APP
    return Path(tempfile.gettempdir()) / f"{APP}-{os.getuid()}"


def ensure_runtime_dir() -> Path:
    path = runtime_dir()
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    return path


def alarms_path() -> Path:
    return config_dir() / "alarms.json"


def clocks_path() -> Path:
    """Timers, the stopwatch, its history and the timer presets."""
    return config_dir() / "clocks.json"


def settings_path() -> Path:
    return config_dir() / "settings.json"


def lock_path() -> Path:
    """The file lock lives in RAM beside the socket, so the synced config folder holds only data."""
    return runtime_dir() / "lock"


def socket_path() -> Path:
    return runtime_dir() / "daemon.sock"


def state_path() -> Path:
    return runtime_dir() / "state.json"


def screen_time_path() -> Path:
    """The live reminder counts, in memory."""
    return runtime_dir() / "screen.json"


def saved_counts_path() -> Path:
    """A copy of the counts on disk, written now and then, so a reboot does not lose a three-hour count."""
    base = os.environ.get("XDG_STATE_HOME") or str(Path.home() / ".local" / "state")
    return Path(base) / APP / "counts.json"


def frontend_path() -> Path:
    """Touched every few seconds by a running front end (the Noctalia plugin)."""
    return runtime_dir() / "frontend"


def bundled_sound() -> Path:
    return Path(__file__).resolve().parent / "data" / "alarm.wav"
