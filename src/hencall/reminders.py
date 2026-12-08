"""Reminders count time spent at the screen, not time on the clock. Pure logic, no I/O.

The rules:
  * only time while you are using the PC counts, and a short absence pauses the count;
  * a real break (`break_seconds`) starts the ordinary reminders over, and so does sleep or a reboot. A gentle one
    (skin care, say) keeps its count, because a tea break does not do it for you: only a long absence resets it;
  * a "sitting" reminder looks at the time since your last real break, and comes at its mark;
  * reminders that are due together, or nearly so, come as one group;
  * two different groups are never close together (the calm gap), unless a reminder's own interval is shorter;
  * a gentle reminder does not interrupt: it waits to join another group, for a while;
  * a reminder that was shown starts over, and pressing "done" starts it over again from that moment, so the
    next one comes a full interval after you pressed it;
  * one that nobody answers is asked again a few times, then let go until it is next due;
  * "snooze" brings the group back after a little more screen time, and keeps all of them quiet until then.

A gentle reminder at a clock time ("note") has no count: once the clock says so it waits here to be shown.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from .model import Alarm, clock_seconds

SLEEP_GAP = 90.0  # two looks at the clock this far apart: the PC slept (or the service was stopped)
BUNDLE = 300.0  # a reminder due within this long (or the calm gap, if longer) joins one that is due now...
BUNDLE_SHARE = 0.25  # ...but never earlier than the last quarter of its own interval
NEVER = 1e12  # not due: a sitting reminder that has had its turn


@dataclass(frozen=True)
class Timing:
    """The settings the scheduler needs, in seconds."""

    calm: float = 600.0
    patience: float = 1800.0  # how long a due gentle reminder waits for another strip to join


def in_window(a: Alarm, now: float) -> bool:
    """Is this reminder in use right now (its days and hours)? A note has its time already."""
    if a.repeat != "every":
        return True
    moment = datetime.fromtimestamp(now)
    if a.days and moment.weekday() not in a.days:
        return False
    if a.until:
        seconds = moment.hour * 3600 + moment.minute * 60 + moment.second
        return clock_seconds(a.time) <= seconds <= clock_seconds(a.until) + 59
    return True


def next_mark(a: Alarm, session: float) -> float:
    """The first mark of a sitting reminder that is still ahead after `session` seconds."""
    mark, then = a.every_minutes * 60.0, a.then_minutes * 60.0
    if mark > session:
        return mark
    if not then:
        return NEVER
    return mark + ((session - mark) // then + 1) * then


class ScreenTime:
    def __init__(self) -> None:
        self.used: dict[int, float] = {}  # reminder id -> seconds at the screen since it was last shown
        self.session = 0.0  # seconds at the screen since the last real break
        self.last: float | None = None  # when we last looked
        self.away_since: float | None = None
        self.quiet = 0.0  # seconds of screen time during which nothing is shown (a snooze)
        self.since: float | None = None  # seconds of screen time since a strip closed (None: long ago)
        self.retry: dict[int, float] = {}  # reminder id -> seconds of screen time until it is asked again
        self.ignored: dict[int, int] = {}  # reminder id -> times in a row it has been asked again unanswered
        self.marks: dict[int, float] = {}  # sitting reminder id -> its next mark, once the first has passed
        self.notes: dict[int, float] = {}  # note id -> the clock time until which it waits to be shown
        self._armed: dict[int, float] = {}  # reminder id -> the armed_from its count belongs to
        self._gentle: set[int] = set()

    # -- keeping count -------------------------------------------------------
    def sync(self, reminders: list[Alarm]) -> None:
        """Forget reminders that are gone or off; one that was added, edited or switched on starts at zero."""
        current = {a.id: a for a in reminders}
        for rid in list(self._armed):
            if rid not in current:
                self._armed.pop(rid)
                self.forget(rid)
        self._gentle = {a.id for a in reminders if a.gentle}
        for rid, a in current.items():
            if self._armed.get(rid) != a.armed_from:
                self.forget(rid)
                self._armed[rid] = a.armed_from
                self.used[rid] = 0.0
                if a.sitting and a.every_minutes * 60 <= self.session:  # its moment has passed: do not jump in
                    self.marks[rid] = next_mark(a, self.session)

    def forget(self, rid: int) -> None:
        for table in (self.used, self.retry, self.ignored, self.marks, self.notes):
            table.pop(rid, None)

    def advance(self, now: float, away_since: float | None, reminders: list[Alarm], break_seconds: float,
                long_seconds: float = NEVER) -> None:
        """Account for the time since the last call. `away_since` is None while you are at the screen,
        else the moment you left."""
        self.sync(reminders)
        last, self.last = self.last, now
        if last is None:
            return
        step = max(0.0, now - last)
        if step > SLEEP_GAP:
            if self.away_since is None:
                self.away_since = last
            step = 0.0
        if away_since is not None:
            if self.away_since is None:
                # We learn that you left a little after you did: take back the time counted since then.
                self._take_back(max(0.0, last - away_since))
                self.away_since = away_since
            self.away_since = min(self.away_since, away_since)
            self._rested(now - self.away_since, break_seconds, long_seconds)
            return
        if self.away_since is not None:  # you are back
            self._rested(now - self.away_since, break_seconds, long_seconds)
            self.away_since = None
            return
        self.session += step
        self.quiet = max(0.0, self.quiet - step)
        if self.since is not None:
            self.since += step
        for rid in self.retry:
            self.retry[rid] = max(0.0, self.retry[rid] - step)
        for a in reminders:
            if in_window(a, now):
                self.used[a.id] += step

    def _take_back(self, seconds: float) -> None:
        self.session = max(0.0, self.session - seconds)
        for rid in self.used:
            self.used[rid] = max(0.0, self.used[rid] - seconds)

    def _rested(self, away: float, break_seconds: float, long_seconds: float) -> None:
        if away >= break_seconds:
            self.start_over(long=away >= long_seconds)

    def start_over(self, long: bool = False) -> None:
        """You took a break. After a `long` one the gentle reminders start from zero too."""
        self.session = 0.0
        self.quiet = 0.0
        self.since = None
        self.retry.clear()
        self.ignored.clear()
        self.marks.clear()
        for rid in self.used:
            if long or rid not in self._gentle:
                self.used[rid] = 0.0

    # -- what is due ---------------------------------------------------------
    def left(self, a: Alarm) -> float:
        """Seconds of screen time until this reminder is due."""
        if a.id in self.retry:
            return self.retry[a.id]
        if a.repeat != "every":
            return 0.0 if a.id in self.notes else NEVER
        if a.sitting:
            mark = self.marks.get(a.id, a.every_minutes * 60.0)
            return NEVER if mark >= NEVER else max(0.0, mark - self.session)
        return max(0.0, a.every_minutes * 60 - self.used.get(a.id, 0.0))

    def calm_left(self, a: Alarm, t: Timing) -> float:
        """How long the calm gap after the last strip still holds this one back."""
        if self.since is None:
            return 0.0
        own = a.every_minutes * 60 if a.repeat == "every" and not (a.sitting or a.gentle) else t.calm
        return max(0.0, min(t.calm, own) - self.since)

    def wait(self, a: Alarm, t: Timing = Timing()) -> float:
        """Seconds of screen time until it can appear (a snooze or the calm gap holds it back)."""
        if a.id in self.retry:
            # Your snooze, and the quick repeats you set up, come on time. A gentle follow-up stays calm.
            calm = self.calm_left(a, t) if a.gentle and a.id in self.ignored else 0.0
            return max(self.retry[a.id], self.quiet, calm)
        return max(self.left(a), self.quiet, self.calm_left(a, t))

    def opens_in(self, a: Alarm, t: Timing = Timing()) -> float:
        """Seconds of screen time until it would bring up a strip by itself."""
        if a.repeat == "every" and a.gentle and not a.sitting and a.id not in self.retry:
            overdue_in = a.every_minutes * 60 + t.patience - self.used.get(a.id, 0.0)
            return max(0.0, overdue_in, self.quiet, self.calm_left(a, t))
        return self.wait(a, t)

    def due(self, reminders: list[Alarm], now: float, t: Timing = Timing()) -> bool:
        """Should a strip come up right now? (Nothing changes.)"""
        return any(self.opens_in(a, t) <= 0 for a in reminders if in_window(a, now))

    def _joins(self, a: Alarm, t: Timing) -> bool:
        """With a strip coming up anyway: does this one belong on it?"""
        if a.id in self.retry or a.repeat != "every" or a.sitting:
            return self.left(a) <= 0
        return self.left(a) <= min(max(BUNDLE, t.calm), a.every_minutes * 60 * BUNDLE_SHARE)

    def take_due(self, reminders: list[Alarm], now: float, t: Timing = Timing()) -> list[Alarm]:
        """The group to show now, in the order to show it, or []. Taking it starts those counts over."""
        live = [a for a in reminders if in_window(a, now)]
        if not self.due(live, now, t):
            return []
        group = [a for a in live if self._joins(a, t)]
        sitting = sorted((a for a in group if a.sitting), key=lambda a: a.every_minutes)
        for a in group:
            self.retry.pop(a.id, None)
            self.notes.pop(a.id, None)
            if a.sitting:
                self.marks[a.id] = next_mark(a, self.session)
            elif a.repeat == "every":
                self.used[a.id] = 0.0
        # "6 hours" says everything "4 hours" would: only the longest sitting reminder is shown
        dropped = {a.id for a in sitting[:-1]}
        return in_order([a for a in group if a.id not in dropped])

    # -- what you did with it --------------------------------------------------
    def come_back_in(self, group: list[Alarm], seconds: float) -> None:
        """Snooze: bring these back after `seconds` more at the screen, and show nothing before then."""
        self.quiet = float(seconds)
        for a in group:
            self.retry[a.id] = float(seconds)

    def ask_again(self, group: list[Alarm], policy) -> bool:
        """Nobody answered. `policy(reminder)` is (seconds, times): bring back after that much more screen time
        those that have not yet been asked again that often; the rest are let go. False if none come back."""
        any_again = False
        for a in group:
            seconds, times = policy(a)
            if self.ignored.get(a.id, 0) < times:
                self.ignored[a.id] = self.ignored.get(a.id, 0) + 1
                self.retry[a.id] = float(seconds)
                any_again = True
            else:
                self.ignored.pop(a.id, None)
        return any_again

    def answered(self, group: list[Alarm]) -> None:
        """You pressed Done or Snooze: the next time nobody answers is the first again, and the interval counts
        from this moment (you looked away, drank the water now), not from when the strip came up. A snooze
        sets its own, shorter wait right after this."""
        for a in group:
            self.ignored.pop(a.id, None)
            self.retry.pop(a.id, None)
            self.notes.pop(a.id, None)
            if a.id in self.used:
                self.used[a.id] = 0.0

    def closed(self) -> None:
        """A strip went away: the calm gap starts."""
        self.since = 0.0

    def waiting_ids(self) -> set[int]:
        """Everything that is due to be shown again, or at all, whatever its counter says."""
        return set(self.notes) | set(self.retry)

    # -- surviving a restart of the service and a reboot -----------------------
    def dump(self) -> dict:
        return {"used": self.used, "armed": self._armed, "session": self.session, "quiet": self.quiet,
                "ignored": self.ignored, "last": self.last, "away_since": self.away_since, "since": self.since,
                "retry": self.retry, "marks": self.marks, "notes": self.notes, "gentle": sorted(self._gentle)}

    def load(self, data: dict) -> None:
        def table(name: str, kind=float) -> dict:
            return {int(k): kind(v) for k, v in data.get(name, {}).items()}

        def number(name: str, default=None):
            value = data.get(name, default)
            return None if value is None else float(value)

        try:
            used, armed, ignored = table("used"), table("armed"), table("ignored", int)
            retry, marks, notes = table("retry"), table("marks"), table("notes")
            session, quiet = float(data.get("session", 0.0)), float(data.get("quiet", 0.0))
            last, away, since = number("last"), number("away_since"), number("since")
            gentle = {int(i) for i in data.get("gentle", [])}
        except (AttributeError, TypeError, ValueError):
            return
        self.used = {rid: used.get(rid, 0.0) for rid in armed}
        self.ignored, self.retry, self.marks, self.notes = ignored, retry, marks, notes
        self._armed, self._gentle = armed, gentle
        self.session, self.quiet, self.last, self.away_since, self.since = session, quiet, last, away, since


def in_order(group: list[Alarm]) -> list[Alarm]:
    """How a strip lists them: the long-sitting warning first, then by interval, gentle ones after the others."""
    return sorted(group, key=lambda a: (not a.sitting, a.repeat != "every", a.gentle, a.every_minutes, a.id))
