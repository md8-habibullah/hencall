"""Parsing of the small text formats people type: times, durations, days, dates."""

from __future__ import annotations

import re
from datetime import date, timedelta

_DURATION = re.compile(r"(?:(\d+)h)?(?:(\d+)m)?(?:(\d+)s)?", re.IGNORECASE)
_CLOCK = re.compile(r"(\d{1,2})(?::(\d{2}))?(?::(\d{2}))?(am|pm|a|p)?")
_HHMM = re.compile(r"(\d{2})(\d{2})")

DAY_NAMES = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
_PRESETS = {
    "daily": range(7),
    "everyday": range(7),
    "all": range(7),
    "weekdays": range(5),
    "weekday": range(5),
    "weekends": (5, 6),
    "weekend": (5, 6),
}


def parse_duration(text: str) -> int | None:
    """'25m', '1h30m', '90s' -> seconds. None when the text is not a duration."""
    t = re.sub(r"\s+", "", text.lower())
    m = _DURATION.fullmatch(t)
    if not t or not m or not any(m.groups()):
        return None
    h, mi, s = (int(x or 0) for x in m.groups())
    total = h * 3600 + mi * 60 + s
    return total if total > 0 else None


MAX_SPAN = 100 * 3600 - 1  # 99:59:59


def parse_span(text: str) -> int:
    """A length of time for a timer, in seconds: '25m', '1h30m', '90s', '5:00' (minutes and seconds),
    '1:30:00' (hours, minutes, seconds) or a bare '10' (minutes). 1 second to 99:59:59."""
    t = re.sub(r"\s+", "", str(text).lower())
    bad = ValueError(f"'{text}' is not a length of time. Write it like 25m, 1h30m, 90s, 5:00 or 1:30:00.")
    if re.fullmatch(r"\d+(?::\d{1,2}){1,2}", t):
        parts = [int(p) for p in t.split(":")]
        if len(parts) == 2:
            parts = [0] + parts
        h, m, s = parts
        if m > 59 or s > 59:
            raise bad
        seconds: int | None = h * 3600 + m * 60 + s
    elif t.isdigit():
        seconds = int(t) * 60
    else:
        seconds = parse_duration(t)
    if seconds is None or seconds < 1:
        raise bad
    if seconds > MAX_SPAN:
        raise ValueError("A timer can run for 99 hours 59 minutes 59 seconds at most.")
    return seconds


def parse_interval(text: str) -> int:
    """'30m', '1h', '90m', '1h30m', or a bare '45' (minutes) -> whole minutes, 1 to 1440."""
    t = re.sub(r"\s+", "", str(text).lower())
    seconds = int(t) * 60 if t.isdigit() else parse_duration(t)
    bad = ValueError(f"'{text}' is not an interval. Write it like 30m, 1h or 1h30m (1 minute to 24 hours).")
    if seconds is None or seconds % 60 or not 60 <= seconds <= 86400:
        raise bad
    return seconds // 60


def parse_clock(text: str) -> str:
    """'6:30', '06:30', '6:30pm', '6am', '0630', '18:30:15' -> 'HH:MM' or 'HH:MM:SS'."""
    t = re.sub(r"[\s.]", "", text.lower())
    bad = ValueError(f"'{text}' is not a time. Write it like 06:30, 6:30pm or 6am.")
    four = _HHMM.fullmatch(t)
    if four:
        h, mi, s, ap = int(four[1]), int(four[2]), 0, None
    else:
        m = _CLOCK.fullmatch(t)
        if not m:
            raise bad
        h, mi, s, ap = int(m[1]), int(m[2] or 0), int(m[3] or 0), m[4]
        if m[2] is None and ap is None:
            raise bad
    if ap:
        if not 1 <= h <= 12:
            raise bad
        h = h % 12 + (12 if ap.startswith("p") else 0)
    if h > 23 or mi > 59 or s > 59:
        raise bad
    return f"{h:02d}:{mi:02d}" + (f":{s:02d}" if s else "")


def parse_when(text: str) -> tuple[str, object]:
    """Either ('duration', seconds) or ('clock', 'HH:MM[:SS]')."""
    seconds = parse_duration(text)
    if seconds is not None:
        return "duration", seconds
    return "clock", parse_clock(text)


def _day_index(token: str) -> int:
    t = token.strip().lower()
    if len(t) >= 3:
        for i, name in enumerate(DAY_NAMES):
            if name.startswith(t):
                return i
    raise ValueError(f"'{token}' is not a day. Use mon, tue, wed, thu, fri, sat or sun.")


def parse_days(text: str) -> list[int]:
    """'mon,wed,fri', 'mon-fri', 'weekdays', 'sat,sun' -> sorted weekday numbers (Mon=0)."""
    out: set[int] = set()
    for part in text.lower().split(","):
        part = part.strip()
        if not part:
            continue
        if part in _PRESETS:
            out.update(_PRESETS[part])
        elif "-" in part:
            a, b = part.split("-", 1)
            i, j = _day_index(a), _day_index(b)
            k = i
            while True:  # ranges may wrap: fri-mon
                out.add(k)
                if k == j:
                    break
                k = (k + 1) % 7
        else:
            out.add(_day_index(part))
    if not out:
        raise ValueError("Pick at least one day, for example mon,wed,fri.")
    return sorted(out)


def parse_month_day(text: str) -> int:
    """'15' -> 15, 'last' -> -1."""
    t = text.strip().lower()
    if t == "last":
        return -1
    if t.isdigit() and 1 <= int(t) <= 31:
        return int(t)
    raise ValueError(f"'{text}' is not a day of the month. Use 1 to 31, or 'last'.")


def parse_dates(text: str, today: date) -> list[str]:
    """'2026-12-25,2027-01-01', 'today', 'tomorrow' -> sorted ISO dates."""
    out: set[str] = set()
    for part in text.lower().split(","):
        part = part.strip()
        if not part:
            continue
        if part == "today":
            out.add(today.isoformat())
        elif part == "tomorrow":
            out.add((today + timedelta(days=1)).isoformat())
        else:
            try:
                out.add(date.fromisoformat(part).isoformat())
            except ValueError:
                raise ValueError(f"'{part}' is not a date. Write it like 2026-12-25.") from None
    if not out:
        raise ValueError("Give at least one date, for example 2026-12-25.")
    return sorted(out)
