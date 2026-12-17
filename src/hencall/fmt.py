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


def clock(seconds: float, centis: bool = False) -> str:
    """A running time as a clock shows it: '05:00', '1:02:03', and with centis '00:12.34'. Rounds down, so a
    stopwatch never shows a moment that has not happened yet."""
    s = max(0.0, float(seconds))
    whole = int(s)
    h, rem = divmod(whole, 3600)
    m, sec = divmod(rem, 60)
    text = f"{h}:{m:02d}:{sec:02d}" if h else f"{m:02d}:{sec:02d}"
    if centis:
        text += f".{int((s - whole) * 100):02d}"
    return text


def span(seconds: float) -> str:
    """The length of a timer in words: '25 min', '1 h 30 min', '90 s', '1 min 30 s'."""
    s = max(0, int(round(seconds)))
    h, rem = divmod(s, 3600)
    m, sec = divmod(rem, 60)
    parts = [f"{h} h" if h else "", f"{m} min" if m else "", f"{sec} s" if sec else ""]
    return " ".join(p for p in parts if p) or "0 s"
