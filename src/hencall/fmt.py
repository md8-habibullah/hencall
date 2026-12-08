"""Small text helpers for showing times and gaps."""

from __future__ import annotations

from datetime import datetime


def delta(seconds: float) -> str:
    """'45s', '12m', '3h 05m', '2d 4h'."""
    s = max(0, int(round(seconds)))
    if s < 60:
        return f"{s}s"
    m = s // 60
    if m < 60:
        return f"{m}m"
    h, m = divmod(m, 60)
    if h < 24:
        return f"{h}h {m:02d}m"
    d, h = divmod(h, 24)
    return f"{d}d {h}h"


def when(ts: float, now: float) -> str:
    """'Today 06:30', 'Tomorrow 06:30', 'Wed 06:30', 'Wed 9 Dec 06:30'."""
    t, n = datetime.fromtimestamp(ts), datetime.fromtimestamp(now)
    days = (t.date() - n.date()).days
    clock = t.strftime("%H:%M:%S") if t.second else t.strftime("%H:%M")
    if days == 0:
        return f"Today {clock}"
    if days == 1:
        return f"Tomorrow {clock}"
    if 0 < days < 7:
        return f"{t.strftime('%a')} {clock}"
    year = f" {t.year}" if t.year != n.year else ""
    return f"{t.strftime('%a')} {t.day} {t.strftime('%b')}{year} {clock}"
