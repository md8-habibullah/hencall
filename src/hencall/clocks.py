"""Timers and the stopwatch: plain bookkeeping with no sound, screen or clock of its own.

Every call takes `now` (epoch seconds), so tests drive it with a made-up clock. Times are wall-clock moments
(`ends_at`, `started_at`), never "seconds left" counters that something has to keep ticking: a timer or stopwatch
therefore keeps true time across a restart of the service, a reboot and a suspend, and any front end can work out
what to show from the numbers alone.

  * Timer: counts down. Any number run side by side. Pause, resume, restart, add or take time, repeat in cycles.
    It is a record only while it runs or is paused; when it ends it is removed (the ring is the engine's job).
  * Stopwatch: one, with laps. Resetting a stopwatch that ran keeps a short history.
"""

from __future__ import annotations

import copy
from dataclasses import asdict, dataclass, field, fields

from . import fmt
from .timeparse import MAX_SPAN

TIMER_RING_BASE = 1_000_000  # an alarm screen entry for a timer has this id plus the timer's id
MAX_TIMERS = 30
MAX_LAPS = 999
MAX_HISTORY = 10
MAX_PRESETS = 12
MAX_CYCLES = 99
MIN_HISTORY_SECONDS = 1.0  # a stopwatch reset before this is not worth remembering
TIMER_STATES = ("running", "paused")
STOPWATCH_STATES = ("idle", "running", "paused")

DEFAULT_PRESETS = [{"label": "", "seconds": s, "cycles": 1} for s in (300, 600, 1500, 3600)]


class ClockError(ValueError):
    """Something the user asked for that cannot be done, in one plain sentence."""


def is_timer_ring(alarm_id: int) -> bool:
    return alarm_id >= TIMER_RING_BASE


def timer_of_ring(alarm_id: int) -> int:
    return alarm_id - TIMER_RING_BASE


@dataclass
class Timer:
    id: int
    duration: int  # seconds in one run
    label: str = ""
    state: str = "running"  # running | paused
    ends_at: float = 0.0  # running: the moment this run ends
    left: float = 0.0  # paused: seconds still to go
    total: float = 0.0  # length of the current run, for the progress bar (grows when time is added)
    cycles: int = 1  # runs in all; 0 = until it is deleted
    run: int = 1  # which run this is
    sound: bool = True
    notify: bool = True
    popup: bool = True
    dim: bool = True
    created: float = 0.0

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "Timer":
        known = {f.name for f in fields(cls)}
        t = cls(**{k: v for k, v in data.items() if k in known})
        t.validate()
        return t

    def validate(self) -> None:
        if not isinstance(self.duration, int) or isinstance(self.duration, bool) or not 1 <= self.duration <= MAX_SPAN:
            raise ClockError("A timer is 1 second to 99 hours 59 minutes 59 seconds long.")
        if self.state not in TIMER_STATES:
            raise ClockError(f"A timer is {' or '.join(TIMER_STATES)}.")
        if not isinstance(self.cycles, int) or isinstance(self.cycles, bool) or not 0 <= self.cycles <= MAX_CYCLES:
            raise ClockError(f"Cycles are 1 to {MAX_CYCLES}, or 0 for no end.")
        if not isinstance(self.run, int) or self.run < 1:
            self.run = 1
        self.label = str(self.label or "").strip()[:80]
        self.ends_at, self.left, self.total = float(self.ends_at), float(self.left), float(self.total)
        if self.total <= 0:
            self.total = float(self.duration)

    def seconds_left(self, now: float) -> float:
        return max(0.0, self.ends_at - now) if self.state == "running" else max(0.0, self.left)

    def title(self) -> str:
        return self.label or f"Timer {fmt.span(self.duration)}"


@dataclass
class Stopwatch:
    state: str = "idle"  # idle | running | paused
    started_at: float = 0.0  # running: when the current stretch began
    base: float = 0.0  # seconds counted before the current stretch
    laps: list[float] = field(default_factory=list)  # total elapsed at each lap press
    began: float = 0.0  # when it was first started (for the history)

    def elapsed(self, now: float) -> float:
        if self.state == "running":
            return self.base + max(0.0, now - self.started_at)
        return self.base

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "Stopwatch":
        sw = cls()
        if not isinstance(data, dict):
            return sw
        if data.get("state") in STOPWATCH_STATES:
            sw.state = data["state"]
        for name in ("started_at", "base", "began"):
            try:
                setattr(sw, name, max(0.0, float(data.get(name, 0.0))))
            except (TypeError, ValueError):
                pass
        laps = data.get("laps")
        if isinstance(laps, list):
            last = 0.0
            for x in laps[:MAX_LAPS]:
                try:
                    x = float(x)
                except (TypeError, ValueError):
                    continue
                if x >= last:
                    sw.laps.append(x)
                    last = x
        if sw.state == "idle":
            sw.base, sw.laps = 0.0, []
        return sw


def lap_table(laps: list[float]) -> list[dict]:
    """Each lap with its own time (`split`), the running total, and the fastest and slowest marked.
    The two are marked only when there are at least two laps and they differ."""
    rows, previous = [], 0.0
    for n, total in enumerate(laps, 1):
        rows.append({"n": n, "split": round(total - previous, 3), "total": round(total, 3), "best": False, "worst": False})
        previous = total
    if len(rows) >= 2:
        fastest = min(r["split"] for r in rows)
        slowest = max(r["split"] for r in rows)
        if fastest != slowest:
            for r in rows:
                r["best"] = r["split"] == fastest
                r["worst"] = r["split"] == slowest
    return rows


class Clocks:
    """All timers, the stopwatch, its history and the timer presets."""

    def __init__(self) -> None:
        self.timers: list[Timer] = []
        self.next_id = 1
        self.stopwatch = Stopwatch()
        self.history: list[dict] = []
        self.presets: list[dict] = copy.deepcopy(DEFAULT_PRESETS)

    # -- saving ------------------------------------------------------------
    def to_dict(self) -> dict:
        return {"version": 1, "next_id": self.next_id, "timers": [t.to_dict() for t in self.timers],
                "stopwatch": self.stopwatch.to_dict(), "history": self.history, "presets": self.presets}

    @classmethod
    def from_dict(cls, data: dict | None) -> "Clocks":
        c = cls()
        data = data or {}
        items = data.get("timers")
        for item in items if isinstance(items, list) else []:
            try:
                c.timers.append(Timer.from_dict(item))
            except (ValueError, TypeError, AttributeError):
                continue  # a hand-edited broken record must not stop the others
        try:
            c.next_id = int(data.get("next_id", 1) or 1)
        except (TypeError, ValueError):
            c.next_id = 1
        c.next_id = max([c.next_id] + [t.id + 1 for t in c.timers])
        c.stopwatch = Stopwatch.from_dict(data.get("stopwatch") or {})
        history = data.get("history")
        if isinstance(history, list):
            c.history = [h for h in history if isinstance(h, dict) and isinstance(h.get("elapsed"), (int, float))][:MAX_HISTORY]
        presets = data.get("presets")
        if isinstance(presets, list):
            c.presets = []
            for p in presets[:MAX_PRESETS]:
                try:
                    c.presets.append(_clean_preset(p.get("seconds"), p.get("label", ""), p.get("cycles", 1)))
                except (ValueError, TypeError, AttributeError):
                    continue
        return c

    # -- timers ------------------------------------------------------------
    def get(self, timer_id: int) -> Timer | None:
        return next((t for t in self.timers if t.id == timer_id), None)

    def _need(self, timer_id: int) -> Timer:
        t = self.get(timer_id)
        if t is None:
            raise ClockError(f"There is no timer {timer_id}. See: hencall timer list")
        return t

    def start(self, seconds: int, now: float, label: str = "", cycles: int = 1, *, sound: bool = True,
              notify: bool = True, popup: bool = True, dim: bool = True) -> Timer:
        if len(self.timers) >= MAX_TIMERS:
            raise ClockError(f"That is {MAX_TIMERS} timers. Delete one first.")
        t = Timer(id=self.next_id, duration=int(seconds), label=label, ends_at=now + int(seconds), total=float(seconds),
                  cycles=cycles, sound=sound, notify=notify, popup=popup, dim=dim, created=now)
        t.validate()
        self.next_id += 1
        self.timers.append(t)
        return t

    def pause(self, timer_id: int, now: float) -> bool:
        t = self._need(timer_id)
        if t.state != "running":
            return False
        t.left = t.seconds_left(now)
        t.state = "paused"
        return True

    def resume(self, timer_id: int, now: float) -> bool:
        t = self._need(timer_id)
        if t.state != "paused":
            return False
        t.ends_at = now + t.left
        t.state = "running"
        return True

    def restart(self, timer_id: int, now: float) -> Timer:
        """Back to a full first run, counting."""
        t = self._need(timer_id)
        t.state, t.run, t.ends_at, t.total, t.left = "running", 1, now + t.duration, float(t.duration), 0.0
        return t

    def add_time(self, timer_id: int, seconds: int, now: float) -> Timer:
        """Add (or, negative, take) seconds. A timer never drops below one second this way: use delete to stop it."""
        t = self._need(timer_id)
        seconds = int(seconds)
        current = t.seconds_left(now)
        new_left = max(1.0, current + seconds)
        total = max(t.total + max(seconds, 0), new_left)
        if total > MAX_SPAN:
            raise ClockError("A timer can run for 99 hours 59 minutes 59 seconds at most.")
        if t.state == "running":
            t.ends_at = now + new_left
        else:
            t.left = new_left
        t.total = total
        return t

    def rename(self, timer_id: int, label: str) -> Timer:
        t = self._need(timer_id)
        t.label = str(label or "").strip()[:80]
        return t

    def remove(self, timer_id: int) -> Timer:
        t = self._need(timer_id)
        self.timers.remove(t)
        return t

    def due(self, now: float) -> list[Timer]:
        return sorted((t for t in self.timers if t.state == "running" and t.ends_at <= now), key=lambda t: t.ends_at)

    def next_end(self) -> float | None:
        ends = [t.ends_at for t in self.timers if t.state == "running"]
        return min(ends) if ends else None

    def finish(self, t: Timer, now: float) -> tuple[Timer, bool]:
        """A running timer reached its end. Returns a snapshot of it and whether that was its last run.
        The last run removes the timer; otherwise it goes on with the next run at once, counted from where this
        one ended (so a cycle never drifts), or from now if the PC slept through more than a whole run."""
        snap = copy.copy(t)
        final = t.cycles != 0 and t.run >= t.cycles
        if final:
            self.timers.remove(t)
        else:
            t.run += 1
            t.ends_at += t.duration
            if t.ends_at <= now:
                t.ends_at = now + t.duration
            t.total = float(t.duration)
        return snap, final

    def revive(self, snap: Timer, seconds: int, now: float) -> Timer:
        """"+ N min" on a timer that already ended and was removed: it runs again, for just those minutes."""
        existing = self.get(snap.id)
        if existing is not None:
            return self.add_time(snap.id, seconds, now)
        t = copy.copy(snap)
        t.state, t.cycles, t.run = "running", 1, 1
        t.ends_at, t.total, t.left = now + seconds, float(seconds), 0.0
        self.timers.append(t)
        self.next_id = max(self.next_id, t.id + 1)
        return t

    def timer_views(self, now: float) -> list[dict]:
        out = []
        for t in sorted(self.timers, key=lambda x: (x.ends_at if x.state == "running" else now + x.left, x.id)):
            left = t.seconds_left(now)
            d = t.to_dict()
            d.update(left=left, title=t.title(), progress=min(1.0, max(0.0, 1.0 - left / t.total)) if t.total > 0 else 0.0,
                     ring_id=TIMER_RING_BASE + t.id)
            out.append(d)
        return out

    # -- stopwatch ---------------------------------------------------------
    def sw_start(self, now: float) -> bool:
        """Start from zero, or carry on after a pause. False if it already runs."""
        sw = self.stopwatch
        if sw.state == "running":
            return False
        if sw.state == "idle":
            sw.base, sw.laps, sw.began = 0.0, [], now
        sw.started_at, sw.state = now, "running"
        return True

    def sw_pause(self, now: float) -> bool:
        sw = self.stopwatch
        if sw.state != "running":
            return False
        sw.base = sw.elapsed(now)
        sw.state = "paused"
        return True

    def sw_lap(self, now: float) -> dict:
        sw = self.stopwatch
        if sw.state != "running":
            raise ClockError("The stopwatch is not running, so there is nothing to lap.")
        if len(sw.laps) >= MAX_LAPS:
            raise ClockError(f"That is {MAX_LAPS} laps. Reset the stopwatch to start again.")
        total = max(sw.elapsed(now), sw.laps[-1] if sw.laps else 0.0)
        sw.laps.append(total)
        return lap_table(sw.laps)[-1]

    def sw_reset(self, now: float) -> bool:
        """Stop and clear. A stopwatch that really ran is kept in the history. False if there was nothing to clear."""
        sw = self.stopwatch
        if sw.state == "idle":
            return False
        elapsed = sw.elapsed(now)
        if elapsed >= MIN_HISTORY_SECONDS:
            self.history.insert(0, {"began": sw.began, "ended": now, "elapsed": round(elapsed, 3),
                                    "laps": [round(x, 3) for x in sw.laps]})
            del self.history[MAX_HISTORY:]
        self.stopwatch = Stopwatch()
        return True

    def clear_history(self) -> int:
        n = len(self.history)
        self.history = []
        return n

    def stopwatch_view(self, now: float) -> dict:
        sw = self.stopwatch
        rows = lap_table(sw.laps)
        elapsed = sw.elapsed(now)
        splits = [r["split"] for r in rows]
        return {
            "state": sw.state, "started_at": sw.started_at, "base": sw.base, "elapsed": elapsed, "began": sw.began,
            "laps": rows, "lap_start": sw.laps[-1] if sw.laps else 0.0,
            "average": round(sum(splits) / len(splits), 3) if splits else None,
        }

    def history_views(self) -> list[dict]:
        out = []
        for h in self.history:
            rows = lap_table([float(x) for x in h.get("laps", []) if isinstance(x, (int, float))])
            out.append({"began": h.get("began", 0), "ended": h.get("ended", 0), "elapsed": h["elapsed"], "laps": rows})
        return out

    # -- presets (one-tap timers) --------------------------------------------
    def add_preset(self, seconds: int, label: str = "", cycles: int = 1) -> dict:
        p = _clean_preset(seconds, label, cycles)
        if p in self.presets:
            raise ClockError("That preset is already there.")
        if len(self.presets) >= MAX_PRESETS:
            raise ClockError(f"That is {MAX_PRESETS} presets. Delete one first.")
        self.presets.append(p)
        return p

    def remove_preset(self, number: int) -> dict:
        """`number` counts from 1, as `hencall timer preset` and the panel list them."""
        if not isinstance(number, int) or not 1 <= number <= len(self.presets):
            raise ClockError(f"There is no preset {number}. See: hencall timer preset")
        return self.presets.pop(number - 1)


def _clean_preset(seconds, label, cycles) -> dict:
    if not isinstance(seconds, int) or isinstance(seconds, bool) or not 1 <= seconds <= MAX_SPAN:
        raise ClockError("A preset is 1 second to 99 hours 59 minutes 59 seconds long.")
    if not isinstance(cycles, int) or isinstance(cycles, bool) or not 0 <= cycles <= MAX_CYCLES:
        raise ClockError(f"Cycles are 1 to {MAX_CYCLES}, or 0 for no end.")
    return {"label": str(label or "").strip()[:80], "seconds": seconds, "cycles": cycles}
