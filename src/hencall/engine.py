"""The ringing logic: what is due, what is ringing, snooze, timeout, missed alarms, reminders.

Two things can be on screen, and never both:
  * the ring:  the alarm screen. Every alarm that is ringing is on it, each can be stopped or snoozed alone.
  * the nudge: the reminder strip. Gentle, it never blocks the desktop; everything due is on the one strip.

The engine never touches sound, notifications or the screen itself. It calls an
"effects" object (see effects.py), so the whole behaviour can be tested with a
fake clock and a fake effects object.
"""

from __future__ import annotations

import time as _time
from dataclasses import dataclass, field, replace
from typing import Callable, Protocol

from . import clocks as clk
from . import fmt, phrases
from .model import Alarm, describe, reminder_icon
from .reminders import NEVER, ScreenTime, Timing, in_order, in_window
from .schedule import cursor, next_fire
from .store import ClockStore, Store

MAX_SLEEP = 20.0  # re-check the wall clock at least this often (covers suspend and clock jumps)
PRESENCE_GRACE = 60.0  # an alarm that skips when you are away is dropped if it is more than this late (the PC slept)
SOUND_POLL = 0.5  # while ringing: how often to make sure the sound is still playing
REMINDER_POLL = 10.0  # while reminders are on: how often to see whether you are at the screen, and republish
MAX_AUTO_SNOOZES = 10  # "snooze if ignored" gives up after this many unanswered rings in a row
HOLD_POLL = 3.0  # while a reminder waits for a full-screen window to end: how often to look again


class Effects(Protocol):
    def publish(self, snapshot: dict) -> None: ...
    def frontend_alive(self) -> bool: ...
    def user_away(self) -> bool: ...
    def away_since(self, now: float) -> float | None: ...
    def idle_detection(self) -> bool: ...
    def fullscreen(self) -> bool: ...
    def load_screen_time(self) -> dict: ...
    def save_screen_time(self, data: dict) -> None: ...
    def wake_screen(self) -> None: ...
    def sound_start(self, path: str, volume: float) -> None: ...
    def sound_tick(self) -> None: ...
    def sound_stop(self) -> None: ...
    def notify(self, title: str, body: str, *, actions: bool, snooze_label: str, seconds: int) -> None: ...
    def notify_close(self) -> None: ...
    def notify_missed(self, title: str, body: str) -> None: ...
    def log(self, message: str) -> None: ...


@dataclass
class Pending:
    alarm: Alarm  # snapshot taken when it came due
    cause: str  # "alarm" | "snooze" | "test"


@dataclass
class Ring:
    entries: list[Pending]  # every alarm on the screen
    started: float
    deadline: float
    popup: bool  # a front end will show the alarm screen
    dim: bool  # ...and darken everything behind it
    sound: bool
    many: bool = False  # there has been more than one: keep showing a list while they are answered one by one

    def labels(self) -> list[str]:
        return [e.alarm.title() for e in self.entries]


@dataclass
class Nudge:
    group: list[Alarm]  # every reminder on the strip, shortest interval first
    started: float
    deadline: float
    cause: str  # "reminder" | "test"
    popup: bool  # a front end will show the strip
    dim: bool  # ...with a light dim that does not block the desktop
    sound: bool
    minutes: int  # minutes at the screen since your last break
    words: dict[int, str] = field(default_factory=dict)  # reminder id -> the sentence it is shown with


class Engine:
    def __init__(self, store: Store, fx: Effects, clock: Callable[[], float] = _time.time,
                 clock_store: ClockStore | None = None):
        self.store = store
        self.fx = fx
        self.clock = clock
        # Timers and the stopwatch live beside the alarms. Only this engine changes them.
        self.clock_store = clock_store or ClockStore(store.alarms_path.with_name("clocks.json"))
        self.clocks = self.clock_store.load()
        if self.clock_store.problem:
            fx.log(self.clock_store.problem)
        # timer ring id -> (what the timer was, whether that was its last run): needed for "+ N min" afterwards
        self.timer_rings: dict[int, tuple[clk.Timer, bool]] = {}
        self.ring: Ring | None = None
        self.nudge: Nudge | None = None
        self.queue: list[Pending] = []
        self.snoozed: dict[int, tuple[float, Alarm]] = {}  # alarm id -> (rings again at, snapshot)
        self.auto_snoozes: dict[int, int] = {}  # alarm id -> unanswered rings in a row
        self.screen = ScreenTime()
        saved = fx.load_screen_time()
        self.screen.load(saved)
        said = saved.get("said")  # sentence set -> how many have been used
        self.said = {str(k): v for k, v in said.items() if isinstance(v, int)} if isinstance(said, dict) else {}
        self._published = 0.0
        self.held = False  # a reminder is due but waits: a window is full screen
        self._full = False  # what we saw when we last looked
        self._looked: float | None = None  # ...and when
        self._held_since: float | None = None  # when the wait began

    # -- helpers -----------------------------------------------------------
    @property
    def settings(self) -> dict:
        return self.store.settings

    def next_of(self, a: Alarm) -> float | None:
        return next_fire(a, cursor(a))

    def _snooze_minutes(self, a: Alarm) -> int:
        return a.snooze_minutes or int(self.settings["snooze_minutes"])

    # -- the clock tick ----------------------------------------------------
    def tick(self) -> None:
        now = self.clock()
        changed = False
        if self.ring and now >= self.ring.deadline:
            self._timeout(now)
            changed = True
        if self._collect_due(now):
            changed = True
        if self._collect_timers(now):
            changed = True
        if self.queue:
            changed = True
            pending, self.queue = self.queue, []
            ready = []
            for p in pending:
                if p.alarm.skip_if_away and self.fx.user_away():
                    self._skipped(p.alarm, "you are away")
                else:
                    ready.append(p)
            if ready:
                self._ring(ready, now)
        if self._tick_reminders(now):
            changed = True
        if self.timer_rings and self.ring is None and not self.queue:
            self.timer_rings.clear()  # nothing can be extended any more
        if self.ring:  # a reminder's sound plays once
            self.fx.sound_tick()
        if changed or (self.strip_items() and now - self._published >= REMINDER_POLL):
            self.publish()

    def next_wakeup(self) -> float:
        """Seconds the daemon may sleep before the next thing needs attention."""
        now = self.clock()
        t = now + MAX_SLEEP
        if self.ring:
            t = min(t, self.ring.deadline, now + SOUND_POLL)
        if self.nudge:
            t = min(t, self.nudge.deadline)
        for a in self.store.alarms:
            nxt = self.next_of(a)
            if nxt is not None:
                t = min(t, nxt)
        for until, _ in self.snoozed.values():
            t = min(t, until)
        end = self.clocks.next_end()
        if end is not None:
            t = min(t, end)
        items = self.strip_items()
        if items:
            t = min(t, now + REMINDER_POLL)
            if self.ring is None and self.screen.last is not None and self.screen.away_since is None:
                if self.held and self._looked is not None:  # due already: only the full-screen window is in the way
                    t = min(t, max(now + SOUND_POLL, self._looked + HOLD_POLL))
                else:
                    timing = self._timing()
                    for a in items:
                        if in_window(a, now):
                            t = min(t, max(now + SOUND_POLL, self.screen.last + self.screen.opens_in(a, timing)))
        return max(0.0, t - now)

    def _collect_due(self, now: float) -> bool:
        changed = False
        due_list: list[tuple[int, float]] = []
        for a in self.store.alarms:
            due = self.next_of(a)
            if due is None or due > now:
                continue
            while True:  # several occurrences passed (PC was off): only the latest matters
                nxt = next_fire(a, due)
                if nxt is not None and nxt <= now:
                    due = nxt
                else:
                    break
            due_list.append((a.id, due))
        for alarm_id, due in due_list:
            self._fire(alarm_id, due, now)
            changed = True
        for alarm_id, (until, snap) in list(self.snoozed.items()):
            if until <= now:
                del self.snoozed[alarm_id]
                self.queue.append(Pending(snap, "snooze"))
                changed = True
        return changed

    def _fire(self, alarm_id: int, due: float, now: float) -> None:
        with self.store.transaction():
            a = self.store.get(alarm_id)
            if a is None:
                return
            a.last_fired = due
            if a.repeat in ("once", "dates") and next_fire(a, due) is None:
                a.enabled = False  # finished: stays in the list, switched off
            snap = replace(a)
        late = now - due
        if snap.gentle:
            self._note(snap, due, late)
        elif snap.skip_if_away and late > PRESENCE_GRACE:
            # It came due while the PC slept (or the service was stopped): nobody was there, so say nothing.
            self._skipped(snap, f"it was due {fmt.delta(late)} ago")
        elif late > float(self.settings["grace_minutes"]) * 60:
            self.fx.log(f"alarm {snap.id} '{snap.title()}' missed by {fmt.delta(late)}")
            self._missed(snap, due)
        else:
            self.fx.log(f"alarm {snap.id} '{snap.title()}' due")
            self.queue.append(Pending(snap, "alarm"))

    def _note(self, a: Alarm, due: float, late: float) -> None:
        """A gentle reminder at a clock time: never the alarm screen. It waits a while for you to be there."""
        keep = float(self.settings["gentle_keep_minutes"]) * 60
        if late > keep:
            self.fx.log(f"reminder {a.id} '{a.title()}' skipped: it was due {fmt.delta(late)} ago")
        else:
            self.fx.log(f"reminder {a.id} '{a.title()}' due")
            self.screen.notes[a.id] = due + keep

    def _skipped(self, a: Alarm, why: str) -> None:
        """Dropped on purpose and without a word: nobody was looking."""
        self.fx.log(f"alarm {a.id} '{a.title()}' skipped: {why}")
        if a.timer:
            self._drop_timer(a)

    def _missed(self, a: Alarm, due: float) -> None:
        if self.settings["notifications_enabled"]:
            self.fx.notify_missed("Missed alarm", f"{a.title()} at {a.time[:5]}")
        if a.timer:
            self._drop_timer(a)

    def _drop_timer(self, a: Alarm) -> None:
        with self.store.transaction():
            self.store.remove(a.id)

    # -- the alarm screen ---------------------------------------------------
    def _ring(self, new: list[Pending], now: float) -> None:
        """Put alarms on the one alarm screen: open it, or add to the one already up."""
        if self.nudge and self.nudge.popup:  # you had no chance to answer the reminder: it comes back afterwards
            self.screen.come_back_in(self.nudge.group, self._reminder_wait())
        self._end_nudge("an alarm is due")  # an alarm never waits behind a reminder
        s = self.settings
        before = self.ring
        ids = {p.alarm.id for p in new}
        entries = [e for e in (before.entries if before else []) if e.alarm.id not in ids] + new
        alarms = [e.alarm for e in entries]
        frontend = self.fx.frontend_alive()
        popup = frontend and any(a.popup for a in alarms)
        loud = next((a for a in alarms if a.sound), None) if s["sound_enabled"] else None
        # A popup that no front end can draw falls back to a notification with Stop / Snooze buttons.
        notify = bool(s["notifications_enabled"] and any(a.notify or (a.popup and not frontend) for a in alarms))
        seconds = int(s["ring_seconds"])
        self.ring = Ring(entries, before.started if before else now, now + seconds, popup,
                         popup and any(a.dim for a in alarms), loud is not None,
                         len(entries) > 1 or bool(before and before.many))
        for p in new:
            self.fx.log(f"ringing alarm {p.alarm.id} '{p.alarm.title()}' ({p.cause}) popup={popup} "
                        f"sound={loud is not None} notify={notify}")
        if s["wake_screen"] and any(not p.alarm.skip_if_away for p in new):  # "only if I'm here" never wakes it
            self.fx.wake_screen()
        if loud and not (before and before.sound):
            self.fx.sound_start(loud.sound_file or s["sound_file"], float(s["volume"]))
        if notify:
            first = entries[0]
            if len(entries) == 1 and clk.is_timer_ring(first.alarm.id):
                title, body = first.alarm.title(), "Timer finished"
                snooze = f"+{self._snooze_minutes(first.alarm)} min"
            elif len(entries) == 1:
                title = first.alarm.title() if first.cause != "snooze" else f"{first.alarm.title()} (snoozed)"
                body, snooze = first.alarm.time[:5], f"Snooze {self._snooze_minutes(first.alarm)} min"
            else:
                title = f"{len(entries)} alarms"
                body = ", ".join(f"{a.title()} {a.time[:5]}" for a in alarms)
                snooze = "Snooze all"
            self.fx.notify(title, body, actions=not popup, snooze_label=snooze, seconds=seconds)

    def _leave_ring(self, ids: set[int] | None, reason: str) -> list[Pending]:
        """Take these alarms (None = all) off the screen. It closes when none are left."""
        ring = self.ring
        if ring is None:
            return []
        gone = [e for e in ring.entries if ids is None or e.alarm.id in ids]
        if not gone:
            return []
        ring.entries = [e for e in ring.entries if ids is not None and e.alarm.id not in ids]
        for e in gone:
            self.fx.log(f"alarm {e.alarm.id} ended: {reason}")
            if e.alarm.timer and reason != "snooze":
                self._drop_timer(e.alarm)
        if not ring.entries:
            self.ring = None
            self.fx.sound_stop()
            self.fx.notify_close()
        elif ring.sound and not any(e.alarm.sound for e in ring.entries):
            ring.sound = False
            self.fx.sound_stop()
        return gone

    def _snooze_entry(self, a: Alarm, minutes: int | None, now: float) -> None:
        if clk.is_timer_ring(a.id):  # "+ N min" on a timer: it runs again, in the Timers tab and on the bar
            self._extend_timer(a.id, (minutes or self._extra_minutes()) * 60, now)
            return
        self.snoozed[a.id] = (now + (minutes or self._snooze_minutes(a)) * 60, a)

    def _timeout(self, now: float) -> None:
        """Nobody answered the alarm screen."""
        again: set[int] = set()
        missed: list[Alarm] = []
        for e in self.ring.entries:  # type: ignore[union-attr]
            a = e.alarm
            unanswered = self.auto_snoozes.pop(a.id, 0)
            if self.settings["on_timeout"] == "snooze" and unanswered < MAX_AUTO_SNOOZES:
                self.auto_snoozes[a.id] = unanswered + 1
                self._snooze_entry(a, None, now)
                again.add(a.id)
            else:
                missed.append(a)
        self._leave_ring(again, "snooze")
        self._leave_ring(None, "timeout")
        if missed and self.settings["notifications_enabled"]:
            timers = [a for a in missed if clk.is_timer_ring(a.id)]
            alarms = [a for a in missed if not clk.is_timer_ring(a.id)]
            if alarms:
                self.fx.notify_missed("Missed alarm" if len(alarms) == 1 else "Missed alarms",
                                      ", ".join(f"{a.title()} at {a.time[:5]}" for a in alarms))
            if timers:
                self.fx.notify_missed("Timer finished" if len(timers) == 1 else "Timers finished",
                                      ", ".join(f"{a.title()} at {a.time[:5]}" for a in timers))

    # -- reminders: screen time, not clock time -----------------------------
    def reminders(self) -> list[Alarm]:
        return [a for a in self.store.alarms if a.repeat == "every" and a.enabled]

    def strip_items(self) -> list[Alarm]:
        """Everything that can come up on the strip: the reminders, and gentle clock times that are waiting."""
        items = self.reminders()
        known = {a.id for a in items}
        for rid in sorted(self.screen.waiting_ids() - known):
            a = self.store.get(rid)
            if a is not None and a.gentle and a.repeat != "every":
                items.append(a)
            else:  # deleted or switched off meanwhile
                self.screen.forget(rid)
        return items

    def _timing(self) -> Timing:
        return Timing(calm=int(self.settings["calm_minutes"]) * 60,
                      patience=int(self.settings["gentle_wait_minutes"]) * 60)

    def _policy(self, a: Alarm) -> tuple[int, int]:
        """If nobody answers: after how many seconds to ask again, and how many times."""
        if a.gentle:
            return int(self.settings["gentle_repeat_minutes"]) * 60, int(self.settings["gentle_repeats"])
        return self._reminder_wait(), int(self.settings["reminder_repeats"])

    def _count(self, now: float) -> float | None:
        """Bring the screen-time counts up to now. Returns since when you are away (None: you are here)."""
        reminders = self.reminders()
        # Nothing to count and nothing in the air: forget it all, and do not look whether you are here.
        since = self.screen.since
        if not (reminders or self.screen.waiting_ids() or self.nudge) and \
                (since is None or since >= self._timing().calm):
            self.screen = ScreenTime()
            return None
        away = self.fx.away_since(now)
        self.screen.advance(now, away, reminders, int(self.settings["break_minutes"]) * 60,
                            int(self.settings["long_break_minutes"]) * 60)
        for rid, until in list(self.screen.notes.items()):
            if now > until:
                del self.screen.notes[rid]
                self.fx.log(f"reminder {rid} skipped: you were not here in time")
        return away

    def _tick_reminders(self, now: float) -> bool:
        was_away = self.screen.away_since is not None
        away = self._count(now)
        items = self.strip_items()
        changed = bool(items) and was_away != (self.screen.away_since is not None)
        if self.nudge and now >= self.nudge.deadline:  # after counting, so "again in 1 min" is a full minute
            self._unanswered()
            changed = True
            items = self.strip_items()
        held = False
        if items and away is None and self.ring is None and not self.queue:
            held = self._waits_for_full_screen(items, now)
            if not held:
                group = self.screen.take_due(items, now, self._timing())
                if group:
                    self._nudge(group, now, "reminder")
                    changed = True
        if held != self.held:
            self.held = held
            self.fx.log("reminder held: a window is full screen" if held else "reminder no longer held")
            changed = True
        return changed

    def _waits_for_full_screen(self, reminders: list[Alarm], now: float) -> bool:
        """Something is due, but a film, a talk or a game is full screen: it comes the moment that ends, or
        after `hold_fullscreen` minutes at most (someone who browses full screen all day still gets reminded).
        The screen is only looked at while something is waiting, and not more often than every HOLD_POLL."""
        limit = int(self.settings["hold_fullscreen"]) * 60
        if not limit or not self.screen.due(reminders, now, self._timing()):
            self._looked = self._held_since = None  # look again as soon as something is due
            return False
        if self._looked is None or now - self._looked >= HOLD_POLL:
            self._looked = now
            self._full = self.fx.fullscreen()
        if not self._full:
            self._held_since = None
            return False
        if self._held_since is None:
            self._held_since = now
        return now - self._held_since < limit

    def _reminder_wait(self, minutes: int | None = None) -> int:
        return (minutes or int(self.settings["reminder_snooze_minutes"])) * 60

    def _may_return(self, group: list[Alarm]) -> list[Alarm]:
        """A sitting reminder comes back only if you have sat that long: a test can show one early, and the
        repeat would then claim hours you have not spent."""
        return [a for a in group if not a.sitting or self.screen.session >= a.every_minutes * 60]

    def _unanswered(self) -> None:
        """The countdown ran out and nothing was pressed: ask again a little later, a few times, then let go."""
        n = self.nudge
        assert n is not None
        on = {a.id for a in self.reminders()}
        group = [a for a in n.group if a.id in on or (a.repeat != "every" and self.store.get(a.id))]
        # Without the strip there is no Done to press, so asking again could not be stopped.
        again = n.popup and self.screen.ask_again(self._may_return(group), self._policy)
        self._end_nudge("no answer, asking again" if again else "no answer")

    def _nudge(self, group: list[Alarm], now: float, cause: str) -> None:
        """One strip for everything that is due. Never wakes the screen, never counts as missed."""
        s = self.settings
        before = self.nudge
        if before:  # something else fell due while the strip is up: add it, do not show a second one
            ids = {a.id for a in group}
            group = group + [a for a in before.group if a.id not in ids]
        group = in_order(group)
        frontend = self.fx.frontend_alive()
        wants_popup = any(a.popup for a in group)
        popup = wants_popup and frontend
        sound = bool(s["sound_enabled"] and any(a.sound for a in group))
        notify = bool(s["notifications_enabled"] and (any(a.notify for a in group) or (wants_popup and not frontend)))
        seconds = int(s["reminder_seconds"])
        words = dict(before.words) if before else {}  # what is on the strip already keeps its sentence
        for a in group:
            if a.id not in words:
                words[a.id] = self._say(a)
        self.nudge = Nudge(group, before.started if before else now, now + seconds, cause, popup,
                           popup and any(a.dim for a in group), sound, int(self.screen.session // 60), words)
        names = ", ".join(a.title() for a in group)
        self.fx.log(f"reminder ({cause}): {names} popup={popup} sound={sound} notify={notify}")
        if sound and not (before and before.sound):
            own = next((a.sound_file for a in group if a.sound and a.sound_file), "")
            self.fx.sound_start(own or s["sound_file"], float(s["volume"]))
        if notify:
            single = len(group) == 1
            heading = "A gentle reminder" if all(a.gentle for a in group) else "Time for a break"
            self.fx.notify(words[group[0].id] if single else heading,
                           _time.strftime("%H:%M", _time.localtime(now)) if single else
                           ", ".join(words[a.id] for a in group),
                           actions=False, snooze_label="", seconds=seconds)

    def _say(self, a: Alarm) -> str:
        """The words for this showing: a fresh sentence for HenCall's own reminders, else your label."""
        name = phrases.set_of(a.label) if self.settings["vary_words"] else None
        if name is None:
            return a.title()
        turn = self.said.get(name, 0)
        self.said[name] = turn + 1
        return phrases.say(name, turn, max(self.screen.session / 60, a.every_minutes))

    def _end_nudge(self, reason: str) -> None:
        if self.nudge is None:
            return
        if self.nudge.cause != "test":
            self.screen.closed()
        self.nudge = None
        self.fx.sound_stop()
        self.fx.notify_close()
        self.fx.log(f"reminder ended: {reason}")

    def _give_time(self, now: float) -> None:
        """One alarm of several was answered: the rest get the full ring time again."""
        if self.ring:
            self.ring.deadline = now + int(self.settings["ring_seconds"])

    # -- commands (from the CLI, the popup or a notification button) --------
    def _on_strip(self, alarm_id: int | None) -> bool:
        return self.nudge is not None and (alarm_id is None or any(a.id == alarm_id for a in self.nudge.group))

    def stop(self, alarm_id: int | None = None) -> bool:
        """Stop one ringing alarm, or all of them. With no alarm ringing: "Done" on the reminder strip."""
        if self.ring:
            gone = self._leave_ring(None if alarm_id is None else {alarm_id}, "stop")
            for e in gone:
                self.auto_snoozes.pop(e.alarm.id, None)
            done = bool(gone)
            if done:
                self._give_time(self.clock())
        else:
            done = self._on_strip(alarm_id)
            if done:
                self.screen.answered(self.nudge.group)  # type: ignore[union-attr]
                self._end_nudge("done")
        if done:
            self.publish()
        return done

    def snooze(self, minutes: int | None = None, alarm_id: int | None = None) -> bool:
        """Snooze one ringing alarm, or all of them. With no alarm ringing: the reminders on the strip come
        back after a little more time at the screen, and nothing else is shown until then."""
        now = self.clock()
        if self.ring:
            gone = self._leave_ring(None if alarm_id is None else {alarm_id}, "snooze")
            for e in gone:
                self.auto_snoozes.pop(e.alarm.id, None)
                self._snooze_entry(e.alarm, minutes, now)
            done = bool(gone)
            if done:
                self._give_time(now)
        else:
            done = self._on_strip(alarm_id)
            if done:
                self._count(now)
                self.screen.answered(self.nudge.group)  # type: ignore[union-attr]
                back = self._may_return(self.nudge.group)  # type: ignore[union-attr]
                self.screen.come_back_in(back, self._reminder_wait(minutes))
                self._end_nudge("snooze")
        if done:
            self.publish()
        return done

    def test(self, *ids: int) -> None:
        """Show it now. With ids: those alarms' own settings, together. Alarm schedules are not touched.
        Reminder ids show the reminder strip, which behaves like a real one: unanswered, it asks again."""
        now = self.clock()
        found = [self.store.get(i) for i in ids]
        missing = [i for i, a in zip(ids, found) if a is None]
        if missing:
            raise ValueError(f"No alarm with id {missing[0]}.")
        reminders = [a for a in found if a.is_reminder()]
        self._leave_ring(None, "replaced")
        self._end_nudge("replaced")
        if reminders:
            self._nudge(reminders, now, "test")
        else:
            if not found:
                d = self.settings["defaults"]
                from datetime import datetime
                found = [Alarm(id=0, time=datetime.fromtimestamp(now).strftime("%H:%M"), label="Test alarm",
                               dates=[datetime.fromtimestamp(now).date().isoformat()],
                               sound=d["sound"], notify=d["notify"], popup=d["popup"], dim=d["dim"])]
            self._ring([Pending(replace(a, timer=False), "test") for a in found], now)
        self.publish()

    def action(self, name: str) -> None:
        """A button on the notification was pressed."""
        if name == "stop":
            self.stop()
        elif name == "snooze":
            self.snooze()

    def cancel_snooze(self, alarm_ids) -> list[int]:
        """The user switched these alarms off, or deleted them, while they were snoozed.
        Returns the ids that really had a snooze pending."""
        for i in alarm_ids:
            a = self.store.get(int(i))
            if a is None or a.repeat != "every":  # a gentle clock time that was waiting to be shown
                self.screen.notes.pop(int(i), None)
                self.screen.retry.pop(int(i), None)
        return [int(i) for i in alarm_ids if self.snoozed.pop(int(i), None) is not None]

    def reload(self) -> None:
        self.store.reload()
        self.screen.sync(self.reminders())
        ids = {a.id for a in self.store.alarms}
        for rid in self.screen.waiting_ids() - ids:
            self.screen.forget(rid)
        for alarm_id in [i for i in self.snoozed if i not in ids and not self.snoozed[i][1].timer]:
            del self.snoozed[alarm_id]
        self.publish()

    # -- timers --------------------------------------------------------------
    def _extra_minutes(self) -> int:
        return int(self.settings["timer_extra_minutes"])

    def _save_clocks(self) -> None:
        self.clock_store.save(self.clocks)

    def _clocks_changed(self) -> None:
        self._save_clocks()
        self.publish()

    def _collect_timers(self, now: float) -> bool:
        """Timers that reached their end: ring (like an alarm), or, if the PC slept through it, say so."""
        due = self.clocks.due(now)
        if not due:
            return False
        grace = float(self.settings["grace_minutes"]) * 60
        for t in due:
            late = now - t.ends_at
            snap, final = self.clocks.finish(t, now)
            if late > grace:
                self.fx.log(f"timer {snap.id} '{snap.title()}' ended {fmt.delta(late)} ago: not rung")
                if self.settings["notifications_enabled"]:
                    self.fx.notify_missed("Timer finished", f"{snap.title()}, {fmt.delta(late)} ago")
                continue
            self.fx.log(f"timer {snap.id} '{snap.title()}' ended (run {snap.run}"
                        f"{'' if snap.cycles == 1 else ' of ' + (str(snap.cycles) if snap.cycles else 'many')})")
            ring_id = clk.TIMER_RING_BASE + snap.id
            self.timer_rings[ring_id] = (snap, final)
            self.queue.append(Pending(self._timer_alarm(snap, ring_id), "timer"))
        self._save_clocks()
        return True

    def _timer_alarm(self, snap: clk.Timer, ring_id: int) -> Alarm:
        """What the alarm screen needs to show a finished timer. Never stored, never validated."""
        from datetime import datetime
        when = datetime.fromtimestamp(snap.ends_at)
        return Alarm(id=ring_id, time=when.strftime("%H:%M:%S"), label=snap.title(), repeat="once",
                     dates=[when.date().isoformat()], sound=snap.sound, notify=snap.notify, popup=snap.popup,
                     dim=snap.dim, snooze_minutes=self._extra_minutes())

    def _extend_timer(self, ring_id: int, seconds: int, now: float) -> None:
        info = self.timer_rings.get(ring_id)
        if info is None:
            return
        snap, final = info
        if final:  # it was removed when it ended: it runs again, for just this long
            self.clocks.revive(snap, seconds, now)
        elif self.clocks.get(snap.id) is not None:  # a repeating timer is still running: give the current run more
            self.clocks.add_time(snap.id, seconds, now)
        self.fx.log(f"timer {snap.id} '{snap.title()}': {fmt.span(seconds)} more")
        self._save_clocks()

    def timer_start(self, seconds: int, label: str = "", cycles: int = 1, **flags) -> dict:
        """Start a timer now. `flags` (sound, notify, popup, dim) left out or None come from the settings."""
        now = self.clock()
        d = self.settings["defaults"]
        use = {k: (d[k] if flags.get(k) is None else bool(flags[k])) for k in ("sound", "notify", "popup", "dim")}
        t = self.clocks.start(int(seconds), now, label=label, cycles=int(cycles), **use)
        self.fx.log(f"timer {t.id} '{t.title()}' started")
        self._clocks_changed()
        return next(v for v in self.clocks.timer_views(now) if v["id"] == t.id)

    def timer_act(self, op: str, ids: list[int] | None = None, seconds: int = 0, label: str = "") -> list[int]:
        """pause | resume | restart | add | rename | rm on these timers (None = every timer it applies to).
        Returns the ids that really changed. An unknown id is an error and changes nothing."""
        now = self.clock()
        known = {t.id for t in self.clocks.timers}
        if ids is None:
            if op in ("add", "rename"):
                raise clk.ClockError("Say which timer.")
            pick = [t.id for t in self.clocks.timers if op in ("restart", "rm")
                    or (op == "pause" and t.state == "running") or (op == "resume" and t.state == "paused")]
        else:
            missing = [i for i in ids if i not in known]
            if missing:
                raise clk.ClockError(f"There is no timer {missing[0]}. See: hencall timer list")
            pick = list(dict.fromkeys(ids))
        changed: list[int] = []
        for i in pick:
            if op == "pause":
                did = self.clocks.pause(i, now)
            elif op == "resume":
                did = self.clocks.resume(i, now)
            elif op == "restart":
                self.clocks.restart(i, now)
                did = True
            elif op == "add":
                self.clocks.add_time(i, int(seconds), now)
                did = True
            elif op == "rename":
                self.clocks.rename(i, label)
                did = True
            elif op == "rm":
                self.clocks.remove(i)
                did = True
            else:
                raise clk.ClockError(f"Unknown timer action '{op}'.")
            if did:
                changed.append(i)
        if changed:
            self.fx.log(f"timer {op}: {', '.join(map(str, changed))}")
            self._clocks_changed()
        return changed

    def preset_add(self, seconds: int, label: str = "", cycles: int = 1) -> dict:
        p = self.clocks.add_preset(int(seconds), label, int(cycles))
        self._clocks_changed()
        return p

    def preset_remove(self, number: int) -> dict:
        p = self.clocks.remove_preset(int(number))
        self._clocks_changed()
        return p

    # -- the stopwatch --------------------------------------------------------
    def _moment(self, at) -> float:
        """The time a front end pressed a button: its own timestamp if it is a believable one (a few seconds old at
        most, never in the future), so the ~100 ms it takes to start the `hencall` command does not count."""
        now = self.clock()
        try:
            at = float(at)
        except (TypeError, ValueError):
            return now
        return at if now - 5.0 <= at <= now else now

    def stopwatch_act(self, op: str, at=None) -> dict:
        """start | pause | resume | toggle | lap | reset | clear_history. Returns {"changed": bool, "lap": row | None}."""
        now = self._moment(at)
        sw = self.clocks.stopwatch
        lap = None
        if op == "toggle":
            op = "pause" if sw.state == "running" else "start"
        if op in ("start", "resume"):
            if op == "resume" and sw.state != "paused":
                raise clk.ClockError("The stopwatch is not paused.")
            changed = self.clocks.sw_start(now)
        elif op == "pause":
            changed = self.clocks.sw_pause(now)
        elif op == "lap":
            lap = self.clocks.sw_lap(now)
            changed = True
        elif op == "reset":
            changed = self.clocks.sw_reset(now)
        elif op == "clear_history":
            changed = self.clocks.clear_history() > 0
        else:
            raise clk.ClockError(f"Unknown stopwatch action '{op}'.")
        if changed:
            self.fx.log(f"stopwatch {op}")
            self._clocks_changed()
        return {"changed": changed, "lap": lap, "stopwatch": self.clocks.stopwatch_view(self.clock())}

    # -- the picture of the world the front ends read -----------------------
    def snapshot(self) -> dict:
        now = self.clock()
        alarms = []
        counting = bool(self.strip_items())
        timing = self._timing()
        present = counting and self.screen.away_since is None
        for a in self.store.alarms:
            d = a.to_dict()
            nxt = self.next_of(a)
            snooze = self.snoozed.get(a.id)
            if a.repeat == "every":
                total = a.every_minutes * 60.0
                left = total
                passed = waiting = False
                active = a.enabled and in_window(a, now)
                if a.enabled:
                    if a.sitting:
                        total = self.screen.marks.get(a.id, total)
                    left = self.screen.wait(a, timing)
                    passed = left >= NEVER
                    if passed:
                        total, left = a.every_minutes * 60.0, 0.0
                    waiting = a.gentle and not a.sitting and self.screen.left(a) <= 0
                if present and active:  # `next` is when a strip will really come for it (the bar counts down to it)
                    opens = self.screen.opens_in(a, timing)
                    nxt = (self.screen.last or now) + opens if opens < NEVER else None
                d.update(left=left, total=total, passed=passed, waiting=waiting, active=active)
            if a.is_reminder():
                d["icon"] = reminder_icon(a)
            d["next"] = nxt
            d["snoozed_until"] = snooze[0] if snooze else None
            d["summary"] = describe(a)
            alarms.append(d)
        for alarm_id, (until, snap) in self.snoozed.items():  # snoozed timers that left the list
            if self.store.get(alarm_id) is None:
                d = snap.to_dict()
                d.update(next=None, snoozed_until=until, summary=describe(snap))
                alarms.append(d)
        upcoming = [(x["snoozed_until"] or x["next"], x) for x in alarms
                    if (x["snoozed_until"] or x["next"]) is not None]
        for t in self.clocks.timers:
            if t.state == "running":
                upcoming.append((t.ends_at, {"id": clk.TIMER_RING_BASE + t.id, "label": t.title(), "repeat": "timer"}))
        nearest = min(upcoming, key=lambda p: p[0]) if upcoming else None
        return {
            "version": 2,
            "updated": now,
            "settings": self.settings,
            "alarms": alarms,
            "timers": self.clocks.timer_views(now),
            "stopwatch": self.clocks.stopwatch_view(now),
            "stopwatch_history": self.clocks.history_views(),
            "presets": self.clocks.presets,
            "ringing": self._ring_state(),
            "nudge": self._nudge_state(),
            "screen": {"counting": counting, "present": present, "since_break": self.screen.session,
                       "idle_detection": self.fx.idle_detection(), "held": self.held},
            "next": self._next_state(nearest),
        }

    @staticmethod
    def _next_state(nearest) -> dict | None:
        if nearest is None:
            return None
        at, d = nearest
        timer = d["repeat"] == "timer"
        reminder = d["repeat"] == "every" or d.get("gentle")
        kind = "timer" if timer else "reminder" if reminder else "alarm"
        return {"id": d["id"], "at": at, "kind": kind, "title": d["label"] or ("Reminder" if reminder else "Alarm")}

    def _ring_state(self) -> dict | None:
        r = self.ring
        if r is None:
            return None
        items = [self._ring_item(e) for e in r.entries]
        return {
            **items[0],  # the first one, for anything that shows a single line
            "items": items, "many": r.many, "started": r.started, "deadline": r.deadline,
            "ring_seconds": self.settings["ring_seconds"], "popup": r.popup, "dim": r.dim,
            "dim_level": self.settings["dim_level"], "sound": r.sound,
        }

    def _ring_item(self, e: Pending) -> dict:
        a = e.alarm
        item = {"id": a.id, "label": a.label, "title": a.title(), "time": a.time[:5], "cause": e.cause,
                "snooze_minutes": self._snooze_minutes(a), "kind": "alarm"}
        if clk.is_timer_ring(a.id):
            info = self.timer_rings.get(a.id)
            item["kind"] = "timer"
            item["duration"] = info[0].duration if info else 0
        return item

    def _nudge_state(self) -> dict | None:
        n = self.nudge
        if n is None:
            return None
        worst = max(n.group, key=lambda a: self.screen.ignored.get(a.id, 0))
        return {
            "items": [{"id": a.id, "label": n.words[a.id], "icon": reminder_icon(a)} for a in n.group],
            "started": n.started, "deadline": n.deadline, "seconds": self.settings["reminder_seconds"],
            "popup": n.popup, "dim": n.dim, "dim_level": self.settings["reminder_dim_level"],
            "minutes": n.minutes, "snooze_minutes": self.settings["reminder_snooze_minutes"], "cause": n.cause,
            "again": self.screen.ignored.get(worst.id, 0),
            "repeats": self._policy(worst)[1],
        }

    def memory(self) -> dict:
        """What must outlive the service: the screen-time counts and how far through the sentences we are."""
        return {**self.screen.dump(), "said": self.said}

    def publish(self) -> None:
        self._published = self.clock()
        self.fx.save_screen_time(self.memory())
        self.fx.publish(self.snapshot())
