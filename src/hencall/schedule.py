"""When does an alarm ring next? Pure functions, local time, no I/O."""

from __future__ import annotations

import calendar
from datetime import date, datetime, time, timedelta

from .model import Alarm


def _last_day(d: date) -> int:
    return calendar.monthrange(d.year, d.month)[1]


def _on_day(a: Alarm, d: date) -> bool:
    if a.repeat == "daily":
        return True
    if a.repeat == "weekly":
        return d.weekday() in a.days
    if a.repeat == "monthly":
        last = _last_day(d)
        want = last if a.month_day == -1 else min(a.month_day, last)  # day 31 in April -> 30th
        return d.day == want
    return False


def next_fire(a: Alarm, after: float) -> float | None:
    """Epoch seconds of the first ring strictly after `after`, or None if there is none."""
    if not a.enabled or a.repeat == "every":  # a reminder has no clock time: see reminders.py
        return None
    h, m, s = a.hms()
    at = time(h, m, s)
    if a.repeat in ("once", "dates"):
        for iso in sorted(a.dates):
            ts = datetime.combine(date.fromisoformat(iso), at).timestamp()
            if ts > after:
                return ts
        return None
    day = datetime.fromtimestamp(after).date()
    for offset in range(0, 400):  # a monthly alarm always matches within 31 days
        d = day + timedelta(days=offset)
        if _on_day(a, d):
            ts = datetime.combine(d, at).timestamp()
            if ts > after:
                return ts
    return None


def cursor(a: Alarm) -> float:
    """Occurrences at or before this moment have already been handled."""
    return max(a.armed_from, a.last_fired)


def resolve_once_date(time_str: str, now: datetime) -> str:
    """The next date on which the clock time `time_str` happens: today if still ahead, else tomorrow."""
    parts = [int(p) for p in time_str.split(":")]
    h, m, s = parts[0], parts[1], parts[2] if len(parts) > 2 else 0
    today = datetime.combine(now.date(), time(h, m, s))
    return (now.date() if today > now else now.date() + timedelta(days=1)).isoformat()
