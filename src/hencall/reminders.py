"""Reminders count time spent at the screen, not time on the clock. Pure logic, no I/O.

The rules:
  * only time while you are using the PC counts;
  * a short absence pauses the count, a real break (`break_seconds`) starts every reminder over,
    and so does sleep or a reboot;
  * reminders that are due together, or nearly so, come as one group;
  * a reminder that was shown starts over, and pressing "done" starts it over again from that moment, so the
    next one comes a full interval after you pressed it;
  * one that nobody answers is asked again a few times, then let go until it is next due;
  * "snooze" brings the group back after a little more screen time, and keeps all of them quiet until then.
"""

from __future__ import annotations

from datetime import datetime

from .model import Alarm, clock_seconds

SLEEP_GAP = 90.0  # two looks at the clock this far apart: the PC slept (or the service was stopped)
BUNDLE = 300.0  # a reminder due within this long joins one that is due now...
BUNDLE_SHARE = 0.25  # ...but never earlier than the last quarter of its own interval


def in_window(a: Alarm, now: float) -> bool:
    """Is this reminder in use right now (its days and hours)?"""
    moment = datetime.fromtimestamp(now)
    if a.days and moment.weekday() not in a.days:
        return False
    if a.until:
        seconds = moment.hour * 3600 + moment.minute * 60 + moment.second
        return clock_seconds(a.time) <= seconds <= clock_seconds(a.until) + 59
    return True


class ScreenTime:
    def __init__(self) -> None:
        self.used: dict[int, float] = {}  # reminder id -> seconds at the screen since it was last shown
        self.session = 0.0  # seconds at the screen since the last real break
        self.last: float | None = None  # when we last looked
        self.away_since: float | None = None
        self.quiet = 0.0  # seconds of screen time during which nothing is shown (a snooze)
        self.ignored: dict[int, int] = {}  # reminder id -> times in a row it has been asked again unanswered
        self._armed: dict[int, float] = {}  # reminder id -> the armed_from its count belongs to

    # -- keeping count -------------------------------------------------------
    def sync(self, reminders: list[Alarm]) -> None:
        """Forget reminders that are gone or off; one that was added, edited or switched on starts at zero."""
        current = {a.id: a.armed_from for a in reminders}
        for rid in list(self._armed):
            if rid not in current:
                self._armed.pop(rid)
                self.used.pop(rid, None)
                self.ignored.pop(rid, None)
        for rid, armed in current.items():
            if self._armed.get(rid) != armed:
                self._armed[rid] = armed
                self.used[rid] = 0.0
                self.ignored.pop(rid, None)

    def advance(self, now: float, away_since: float | None, reminders: list[Alarm], break_seconds: float) -> None:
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
            if now - self.away_since >= break_seconds:
                self.start_over()
            return
        if self.away_since is not None:  # you are back
            if now - self.away_since >= break_seconds:
                self.start_over()
            self.away_since = None
            return
        self.session += step
        self.quiet = max(0.0, self.quiet - step)
        for a in reminders:
            if in_window(a, now):
                self.used[a.id] += step

    def _take_back(self, seconds: float) -> None:
        self.session = max(0.0, self.session - seconds)
        for rid in self.used:
            self.used[rid] = max(0.0, self.used[rid] - seconds)

    def start_over(self) -> None:
        self.session = 0.0
        self.quiet = 0.0
        self.ignored.clear()
        for rid in self.used:
            self.used[rid] = 0.0

    # -- what is due ---------------------------------------------------------
    def left(self, a: Alarm) -> float:
        """Seconds of screen time until this reminder is due."""
        return max(0.0, a.every_minutes * 60 - self.used.get(a.id, 0.0))

    def wait(self, a: Alarm) -> float:
        """Seconds of screen time until it can actually appear (a snooze holds everything back)."""
        return max(self.left(a), self.quiet)

    def due(self, reminders: list[Alarm], now: float) -> bool:
        """Is something due to be shown right now? (Nothing changes.)"""
        return self.quiet <= 0 and any(self.left(a) <= 0 for a in reminders if in_window(a, now))

    def take_due(self, reminders: list[Alarm], now: float) -> list[Alarm]:
        """The group to show now, shortest interval first, or []. Taking it starts those counts over."""
        live = [a for a in reminders if in_window(a, now)]
        if not self.due(live, now):
            return []
        group = [a for a in live if self.left(a) <= min(BUNDLE, a.every_minutes * 60 * BUNDLE_SHARE)]
        for a in group:
            self.used[a.id] = 0.0
        return sorted(group, key=lambda a: (a.every_minutes, a.id))

    def come_back_in(self, group: list[Alarm], seconds: float) -> None:
        """Snooze: bring these back after `seconds` more at the screen, and show nothing before then."""
        self.quiet = float(seconds)
        for a in group:
            if a.id in self.used:
                self.used[a.id] = max(0.0, a.every_minutes * 60 - seconds)

    def ask_again(self, group: list[Alarm], seconds: float, times: int) -> bool:
        """Nobody answered. Bring back, after `seconds` more at the screen, those that have not yet been asked
        again `times` times; the rest are let go until they are next due. False if none come back."""
        again = [a for a in group if a.id in self.used and self.ignored.get(a.id, 0) < times]
        keep = {a.id for a in again}
        for a in group:
            if a.id in keep:
                self.ignored[a.id] = self.ignored.get(a.id, 0) + 1
            else:
                self.ignored.pop(a.id, None)
        if again:
            self.come_back_in(again, seconds)
        return bool(again)

    def answered(self, group: list[Alarm]) -> None:
        """You pressed Done or Snooze: the next time nobody answers is the first again, and the interval counts
        from this moment (you looked away, drank the water now), not from when the strip came up. A snooze
        sets its own, shorter wait right after this."""
        for a in group:
            self.ignored.pop(a.id, None)
            if a.id in self.used:
                self.used[a.id] = 0.0

    # -- surviving a restart of the service (the file lives in RAM) ------------
    def dump(self) -> dict:
        return {"used": self.used, "armed": self._armed, "session": self.session, "quiet": self.quiet,
                "ignored": self.ignored, "last": self.last, "away_since": self.away_since}

    def load(self, data: dict) -> None:
        try:
            used = {int(k): float(v) for k, v in data.get("used", {}).items()}
            armed = {int(k): float(v) for k, v in data.get("armed", {}).items()}
            session = float(data.get("session", 0.0))
            quiet = float(data.get("quiet", 0.0))
            ignored = {int(k): int(v) for k, v in data.get("ignored", {}).items()}
            last, away = data.get("last"), data.get("away_since")
            last = None if last is None else float(last)
            away = None if away is None else float(away)
        except (AttributeError, TypeError, ValueError):
            return
        self.used = {rid: used.get(rid, 0.0) for rid in armed}
        self.ignored = {rid: n for rid, n in ignored.items() if rid in armed}
        self._armed, self.session, self.quiet, self.last, self.away_since = armed, session, quiet, last, away
