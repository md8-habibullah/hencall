"""The alarm record and its plain-English description."""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field, fields, replace
from datetime import date

from .timeparse import parse_clock

REPEATS = ("once", "daily", "weekly", "monthly", "dates", "every")
DAY_SHORT = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")


@dataclass
class Alarm:
    id: int
    time: str  # "HH:MM" or "HH:MM:SS", local time
    label: str = ""
    repeat: str = "once"  # once | daily | weekly | monthly | dates | every
    days: list[int] = field(default_factory=list)  # weekly: 0 = Monday ... 6 = Sunday; every: only these days (none = all)
    month_day: int = 0  # monthly: 1-31 (clamped to the month's length) or -1 = last day
    dates: list[str] = field(default_factory=list)  # once / dates: ISO dates
    every_minutes: int = 0  # every (a reminder): minutes at the screen before it is shown, 1 to 1440
    until: str = ""  # every: used only from `time` to `until` ("HH:MM"); "" = any hour, and `time` is not used
    enabled: bool = True
    sound: bool = True
    notify: bool = True
    popup: bool = True
    dim: bool = True
    skip_if_away: bool = False  # a nudge for when you are at the PC: skipped while locked, screen off or asleep
    snooze_minutes: int = 0  # 0 = use the global default
    sound_file: str = ""  # "" = use the global sound
    timer: bool = False  # made from a duration; removed once it has rung
    gentle: bool = False  # a soft reminder, see reminders.py. On a clock time: the strip instead of the alarm screen
    sitting: bool = False  # every: counts the time since your last break; `every_minutes` is when it comes
    then_minutes: int = 0  # sitting: and again after each this many more minutes (0 = once per sitting)
    armed_from: float = 0.0  # only occurrences after this moment may ring
    last_fired: float = 0.0

    # -- (de)serialisation -------------------------------------------------
    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "Alarm":
        known = {f.name for f in fields(cls)}
        alarm = cls(**{k: v for k, v in data.items() if k in known})
        alarm.validate()
        return alarm

    # -- checks ------------------------------------------------------------
    def validate(self) -> None:
        self.time = parse_clock(self.time)
        if self.repeat not in REPEATS:
            raise ValueError(f"Repeat must be one of: {', '.join(REPEATS)}.")
        if self.repeat == "weekly":
            if not self.days or any(not isinstance(d, int) or not 0 <= d <= 6 for d in self.days):
                raise ValueError("A weekly alarm needs at least one day.")
            self.days = sorted(set(self.days))
        if self.repeat == "monthly" and not (self.month_day == -1 or 1 <= self.month_day <= 31):
            raise ValueError("A monthly alarm needs a day of the month (1 to 31, or last).")
        if self.repeat == "every":
            if not isinstance(self.every_minutes, int) or isinstance(self.every_minutes, bool) \
                    or not 1 <= self.every_minutes <= 1440:
                raise ValueError("An interval is between 1 minute and 24 hours.")
            if any(not isinstance(d, int) or not 0 <= d <= 6 for d in self.days):
                raise ValueError("Days are Monday (0) to Sunday (6).")
            self.days = sorted(set(self.days))
            if not isinstance(self.then_minutes, int) or not 0 <= self.then_minutes <= 1440:
                raise ValueError("'Then every' is between 1 minute and 24 hours (0 = only once).")
            if self.then_minutes and not self.sitting:
                raise ValueError("'Then every' is only for a sitting reminder.")
            if self.until:
                self.until = parse_clock(self.until)
                if clock_seconds(self.until) < clock_seconds(self.time):
                    raise ValueError("The last ring of the day must not be earlier than the first.")
        if self.repeat != "every" and (self.sitting or self.then_minutes):
            raise ValueError("A sitting reminder counts time at the PC, not a clock time.")
        if self.gentle and self.timer:
            raise ValueError("A timer rings. 'Gentle' is for reminders and clock times.")
        if self.repeat in ("once", "dates"):
            if not self.dates:
                raise ValueError("This alarm needs a date.")
            for d in self.dates:
                date.fromisoformat(d)
            self.dates = sorted(set(self.dates))
            if self.repeat == "once" and len(self.dates) != 1:
                raise ValueError("A one-time alarm has exactly one date.")
        if self.snooze_minutes < 0 or self.snooze_minutes > 120:
            raise ValueError("Snooze must be between 0 and 120 minutes (0 = default).")

    def hms(self) -> tuple[int, int, int]:
        parts = [int(p) for p in self.time.split(":")]
        return parts[0], parts[1], parts[2] if len(parts) > 2 else 0

    def title(self) -> str:
        return self.label or ("Reminder" if self.is_reminder() else "Alarm")

    def is_reminder(self) -> bool:
        """Shown on the reminder strip rather than on the alarm screen."""
        return self.repeat == "every" or self.gentle


# Line icons from the theme's own set (Tabler). The first match wins; words are matched from their start, so
# "boil" is not "oil".
_ICON_WORDS = {
    "moon-stars": ("sleep", "bed", "night"),
    "droplet-heart": ("lip", "balm", "vaseline"),
    "hand-sanitizer": ("skin", "moisturi", "lotion", "cream", "oil", "face", "hand"),  # a pump bottle
    "soup": ("eat", "food", "meal", "lunch", "dinner", "breakfast"),
    "bottle": ("water", "drink", "hydrat"),
    "shoe": ("walk", "stand", "stretch", "move"),
    "eye": ("eye", "look", "screen", "blink"),
    "coffee": ("break", "rest"),
}


def reminder_icon(a: Alarm) -> str:
    """A fitting glyph name for the popup and the panel, guessed from the words of the label."""
    text = a.label.lower()
    # a long sitting is about stopping: "drink some water" in it matters less than "stretch" or "eat"
    order = ("soup", "shoe") if a.sitting else tuple(_ICON_WORDS)
    found = next((icon for icon in order if any(re.search(rf"\b{w}", text) for w in _ICON_WORDS[icon])), None)
    return found or ("coffee" if a.sitting else "bell")


def clock_seconds(text: str) -> int:
    """'HH:MM' or 'HH:MM:SS' -> seconds since midnight."""
    parts = [int(p) for p in text.split(":")]
    return parts[0] * 3600 + parts[1] * 60 + (parts[2] if len(parts) > 2 else 0)


def _ordinal(n: int) -> str:
    if 10 <= n % 100 <= 20:
        return f"{n}th"
    return f"{n}{ {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th') }"


def _short_date(iso: str, today: date) -> str:
    d = date.fromisoformat(iso)
    year = f" {d.year}" if d.year != today.year else ""
    return f"{d.day} {d.strftime('%b')}{year}"


def _days_text(days: list[int]) -> str:
    days = sorted(set(days))
    if days == list(range(7)):
        return "Every day"
    if days == list(range(5)):
        return "Weekdays"
    if days == [5, 6]:
        return "Weekends"
    return ", ".join(DAY_SHORT[d] for d in days)


def interval_text(minutes: int) -> str:
    """30 -> '30 min', 60 -> 'hour', 120 -> '2 h', 90 -> '90 min'."""
    if minutes == 60:
        return "hour"
    if minutes % 60 == 0:
        return f"{minutes // 60} h"
    return f"{minutes} min"


def span_text(minutes: int) -> str:
    """A length of time: 60 -> '1 h', 90 -> '90 min'."""
    return "1 h" if minutes == 60 else interval_text(minutes)


def describe(a: Alarm, today: date | None = None) -> str:
    """How the repeat reads to a person: 'Weekdays', 'Mon, Wed', 'Monthly on the 15th'."""
    today = today or date.today()
    if a.timer:
        return "Timer"
    if a.repeat != "every" and a.gentle:
        return f"{describe(replace(a, gentle=False), today)}, gentle"
    if a.repeat == "every":
        if a.sitting:
            text = f"After {span_text(a.every_minutes)} without a break"
            if a.then_minutes:
                text += f", then every {interval_text(a.then_minutes)}"
        else:
            text = f"Every {interval_text(a.every_minutes)}"
        if a.until:
            text += f", {a.time[:5]}-{a.until[:5]}"
        if a.days and sorted(set(a.days)) != list(range(7)):
            text += f", {_days_text(a.days).lower()}"
        return f"{text}, gentle" if a.gentle and not a.sitting else text
    if a.repeat == "daily":
        return "Every day"
    if a.repeat == "weekly":
        return _days_text(a.days)
    if a.repeat == "monthly":
        if a.month_day == -1:
            return "Monthly, last day"
        return f"Monthly on the {_ordinal(a.month_day)}"
    if a.repeat == "dates":
        shown = ", ".join(_short_date(d, today) for d in a.dates[:3])
        more = len(a.dates) - 3
        return f"{shown} and {more} more" if more > 0 else shown
    return f"Once on {_short_date(a.dates[0], today)}" if a.dates else "Once"
