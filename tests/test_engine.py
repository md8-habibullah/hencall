import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from hencall.engine import MAX_AUTO_SNOOZES, Engine
from hencall.model import Alarm
from hencall.reminders import ScreenTime
from hencall.store import Store


def ts(d, h=0, mi=0, s=0):
    return datetime(2026, 12, d, h, mi, s).timestamp()


class FakeFx:
    def __init__(self):
        self.calls: list[tuple] = []
        self.frontend = True
        self.away = False
        self.published: dict = {}
        self.left_at: float | None = None  # reminders: None = at the screen, else when you left
        self.full_screen = False  # a window is full screen (a film)
        self.looks = 0  # how often the engine asked
        self.stored: dict = {}

    def _rec(self, name, *a, **kw):
        self.calls.append((name, a, kw))

    def names(self):
        return [c[0] for c in self.calls]

    def count(self, name):
        return self.names().count(name)

    def last(self, name):
        return [c for c in self.calls if c[0] == name][-1]

    def publish(self, snapshot): self.published = snapshot
    def frontend_alive(self): return self.frontend
    def user_away(self): return self.away
    def away_since(self, now): return self.left_at
    def idle_detection(self): return True
    def fullscreen(self):
        self.looks += 1
        return self.full_screen
    def load_screen_time(self): return self.stored
    def save_screen_time(self, data): self.stored = data
    def wake_screen(self): self._rec("wake_screen")
    def sound_start(self, path, volume): self._rec("sound_start", path, volume)
    def sound_tick(self): self._rec("sound_tick")
    def sound_stop(self): self._rec("sound_stop")
    def notify(self, title, body, *, actions, snooze_label, seconds): self._rec("notify", title, body, actions=actions, snooze_label=snooze_label, seconds=seconds)
    def notify_close(self): self._rec("notify_close")
    def notify_missed(self, title, body): self._rec("notify_missed", title, body)
    def log(self, message): pass


class EngineCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.store = Store(base / "alarms.json", base / "settings.json", base / ".lock")
        self.fx = FakeFx()
        self.now = ts(7, 6, 0)  # Monday 2026-12-07 06:00
        self.engine = Engine(self.store, self.fx, clock=lambda: self.now)
        self.addCleanup(self.tmp.cleanup)

    def add(self, **kw):
        kw.setdefault("time", "06:30")
        kw.setdefault("repeat", "daily")
        a = Alarm(id=0, armed_from=self.now, **kw)
        with self.store.transaction():
            self.store.add(a)
        return a.id

    def at(self, d, h, mi=0, s=0):
        self.now = ts(d, h, mi, s)
        self.engine.tick()


class RingingTests(EngineCase):
    def test_nothing_rings_before_the_time(self):
        self.add()
        self.at(7, 6, 29)
        self.assertIsNone(self.engine.ring)

    def test_rings_at_the_time_with_everything_on(self):
        self.add(label="Wake up")
        self.at(7, 6, 30, 1)
        self.assertIsNotNone(self.engine.ring)
        self.assertEqual(self.fx.count("sound_start"), 1)
        self.assertEqual(self.fx.count("wake_screen"), 1)
        title, body = self.fx.last("notify")[1]
        self.assertEqual((title, body), ("Wake up", "06:30"))
        ring = self.fx.published["ringing"]
        self.assertTrue(ring["popup"] and ring["dim"])
        self.assertEqual(ring["ring_seconds"], 20)

    def test_rings_only_for_twenty_seconds(self):
        self.add()
        self.at(7, 6, 30, 0)
        self.at(7, 6, 30, 19)
        self.assertIsNotNone(self.engine.ring)
        self.at(7, 6, 30, 20)
        self.assertIsNone(self.engine.ring)
        self.assertEqual(self.fx.count("sound_stop"), 1)
        self.assertEqual(self.fx.count("notify_missed"), 1)
        self.assertIsNone(self.fx.published["ringing"])

    def test_stop_ends_it_without_a_missed_notice(self):
        self.add()
        self.at(7, 6, 30)
        self.assertTrue(self.engine.stop())
        self.assertIsNone(self.engine.ring)
        self.assertEqual(self.fx.count("notify_missed"), 0)
        self.assertFalse(self.engine.stop())

    def test_same_alarm_does_not_ring_twice_for_one_occurrence(self):
        self.add()
        self.at(7, 6, 30)
        self.engine.stop()
        self.at(7, 6, 30, 5)
        self.at(7, 6, 31)
        self.assertEqual(self.fx.count("sound_start"), 1)

    def test_daily_rings_again_next_day(self):
        self.add()
        self.at(7, 6, 30)
        self.engine.stop()
        self.at(8, 6, 30)
        self.assertIsNotNone(self.engine.ring)
        self.assertEqual(self.fx.count("sound_start"), 2)


class SnoozeTests(EngineCase):
    def test_snooze_rings_again_after_the_default_five_minutes(self):
        self.add()
        self.at(7, 6, 30)
        self.assertTrue(self.engine.snooze())
        self.assertIsNone(self.engine.ring)
        self.at(7, 6, 34, 59)
        self.assertIsNone(self.engine.ring)
        self.at(7, 6, 35, 0)
        self.assertIsNotNone(self.engine.ring)
        self.assertIn("snoozed", self.fx.last("notify")[1][0])

    def test_alarm_own_snooze_length_and_explicit_minutes(self):
        self.add(snooze_minutes=10)
        self.at(7, 6, 30)
        self.engine.snooze()
        self.at(7, 6, 39)
        self.assertIsNone(self.engine.ring)
        self.at(7, 6, 40)
        self.assertIsNotNone(self.engine.ring)
        self.engine.snooze(1)
        self.at(7, 6, 41)
        self.assertIsNotNone(self.engine.ring)

    def test_timeout_can_snooze_instead_of_dismiss(self):
        with self.store.transaction():
            self.store.settings["on_timeout"] = "snooze"
        self.add()
        self.at(7, 6, 30)
        self.at(7, 6, 30, 20)
        self.assertIsNone(self.engine.ring)
        self.assertEqual(self.fx.count("notify_missed"), 0)
        self.at(7, 6, 35, 20)
        self.assertIsNotNone(self.engine.ring)

    def test_deleting_the_alarm_cancels_its_snooze(self):
        aid = self.add()
        self.at(7, 6, 30)
        self.engine.snooze()
        with self.store.transaction():
            self.store.remove(aid)
        self.engine.reload()
        self.at(7, 6, 36)
        self.assertIsNone(self.engine.ring)

    def test_snoozed_alarm_shows_in_snapshot(self):
        self.add()
        self.at(7, 6, 30)
        self.engine.snooze()
        snap = self.fx.published
        self.assertEqual(snap["alarms"][0]["snoozed_until"], ts(7, 6, 35))
        self.assertEqual(snap["next"]["at"], ts(7, 6, 35))


class OneShotTests(EngineCase):
    def test_once_alarm_switches_itself_off_after_ringing(self):
        aid = self.add(repeat="once", dates=["2026-12-07"])
        self.at(7, 6, 30)
        self.assertFalse(self.store.get(aid).enabled)
        self.engine.stop()
        self.at(8, 6, 30)
        self.assertIsNone(self.engine.ring)

    def test_timer_is_removed_after_it_rings(self):
        aid = self.add(repeat="once", dates=["2026-12-07"], time="06:10:30", timer=True, label="Tea")
        self.at(7, 6, 10, 30)
        self.assertEqual(self.engine.ring.labels()[0], "Tea")
        self.assertIsNotNone(self.store.get(aid))  # still listed while it rings
        self.engine.stop()
        self.assertIsNone(self.store.get(aid))

    def test_timer_survives_snooze_then_goes(self):
        aid = self.add(repeat="once", dates=["2026-12-07"], time="06:10:00", timer=True)
        self.at(7, 6, 10)
        self.engine.snooze(2)
        self.assertIsNotNone(self.store.get(aid))
        self.at(7, 6, 12)
        self.assertIsNotNone(self.engine.ring)
        self.engine.stop()
        self.assertIsNone(self.store.get(aid))


class TogetherTests(EngineCase):
    """Alarms due at the same time share one screen; each can be answered alone."""

    def three(self, **kw):
        return [self.add(label=name, **kw) for name in ("Wake up", "Medicine", "Gym")]

    def labels(self):
        return self.engine.ring.labels() if self.engine.ring else []

    def test_one_screen_one_sound_one_notification(self):
        self.three()
        self.at(7, 6, 30)
        self.assertEqual(self.labels(), ["Wake up", "Medicine", "Gym"])
        self.assertEqual((self.fx.count("sound_start"), self.fx.count("notify"), self.fx.count("wake_screen")), (1, 1, 1))
        self.assertEqual(self.fx.last("notify")[1], ("3 alarms", "Wake up 06:30, Medicine 06:30, Gym 06:30"))
        ring = self.fx.published["ringing"]
        self.assertTrue(ring["many"])
        self.assertEqual([i["title"] for i in ring["items"]], ["Wake up", "Medicine", "Gym"])

    def test_any_number_fits_on_it(self):
        for n in range(8):
            self.add(label=f"A{n}")
        self.at(7, 6, 30)
        self.assertEqual(len(self.fx.published["ringing"]["items"]), 8)

    def test_stop_one_and_the_others_keep_ringing(self):
        a, b, c = self.three()
        self.at(7, 6, 30)
        self.assertTrue(self.engine.stop(b))
        self.assertEqual(self.labels(), ["Wake up", "Gym"])
        self.assertEqual(self.fx.count("sound_stop"), 0)
        self.assertTrue(self.fx.published["ringing"]["many"])  # still shown as a list
        self.assertFalse(self.engine.stop(b))
        self.assertTrue(self.engine.stop())
        self.assertIsNone(self.engine.ring)
        self.assertEqual(self.fx.count("sound_stop"), 1)

    def test_snooze_one_alone(self):
        a, b, c = self.three()
        self.at(7, 6, 30)
        self.assertTrue(self.engine.snooze(2, a))
        self.assertEqual(self.labels(), ["Medicine", "Gym"])
        self.engine.stop()
        self.at(7, 6, 32)
        self.assertEqual(self.labels(), ["Wake up"])

    def test_snooze_all_brings_them_back_together(self):
        self.three()
        self.at(7, 6, 30)
        self.engine.snooze()
        self.assertIsNone(self.engine.ring)
        self.at(7, 6, 35)
        self.assertEqual(self.labels(), ["Wake up", "Medicine", "Gym"])

    def test_answering_one_gives_the_others_their_full_time(self):
        a, b, c = self.three()
        self.at(7, 6, 30)
        self.at(7, 6, 30, 15)
        self.engine.stop(a)
        self.assertEqual(self.engine.ring.deadline, self.now + 20)
        self.at(7, 6, 30, 30)
        self.engine.snooze(2, b)
        self.assertEqual(self.engine.ring.deadline, self.now + 20)

    def test_a_button_for_one_alarm_never_hits_something_else(self):
        a, b, c = self.three()
        self.at(7, 6, 30)
        self.assertFalse(self.engine.stop(999))  # e.g. "Done" on a strip an alarm has just replaced
        self.assertFalse(self.engine.snooze(None, 999))
        self.assertEqual(len(self.labels()), 3)

    def test_one_that_falls_due_during_the_ring_joins_the_screen(self):
        self.add(label="First")
        self.add(label="Second", time="06:30:10")
        self.at(7, 6, 30)
        self.at(7, 6, 30, 10)
        self.assertEqual(self.labels(), ["First", "Second"])
        self.assertEqual(self.engine.ring.deadline, self.now + 20)  # the newcomer gets its full time
        self.assertEqual(self.fx.count("sound_start"), 1)

    def test_the_sound_ends_when_the_only_loud_one_is_stopped(self):
        loud = self.add(label="Loud")
        self.add(label="Quiet", sound=False)
        self.at(7, 6, 30)
        self.engine.stop(loud)
        self.assertEqual(self.fx.count("sound_stop"), 1)
        self.assertEqual(self.labels(), ["Quiet"])

    def test_ignored_together_gives_one_missed_notice(self):
        self.three()
        self.at(7, 6, 30)
        self.at(7, 6, 30, 20)
        self.assertIsNone(self.engine.ring)
        self.assertEqual(self.fx.count("notify_missed"), 1)
        self.assertEqual(self.fx.last("notify_missed")[1][0], "Missed alarms")

    def test_stopped_timers_leave_the_list_one_by_one(self):
        kw = dict(repeat="once", dates=["2026-12-07"], time="06:10:00", timer=True)
        a, b = self.add(label="Tea", **kw), self.add(label="Eggs", **kw)
        self.at(7, 6, 10)
        self.engine.stop(a)
        self.assertIsNone(self.store.get(a))
        self.assertIsNotNone(self.store.get(b))

    def test_showing_several_by_hand(self):
        a, b, c = self.three()
        self.engine.test(a, c)
        self.assertEqual(self.labels(), ["Wake up", "Gym"])


class TogglesTests(EngineCase):
    def test_sound_off(self):
        self.add(sound=False)
        self.at(7, 6, 30)
        self.assertEqual(self.fx.count("sound_start"), 0)
        self.assertFalse(self.fx.published["ringing"]["sound"])

    def test_master_sound_switch(self):
        with self.store.transaction():
            self.store.settings["sound_enabled"] = False
        self.add()
        self.at(7, 6, 30)
        self.assertEqual(self.fx.count("sound_start"), 0)

    def test_notification_off_but_popup_on_with_front_end(self):
        self.add(notify=False)
        self.at(7, 6, 30)
        self.assertEqual(self.fx.count("notify"), 0)
        self.assertTrue(self.fx.published["ringing"]["popup"])

    def test_dim_off_keeps_popup(self):
        self.add(dim=False)
        self.at(7, 6, 30)
        ring = self.fx.published["ringing"]
        self.assertTrue(ring["popup"])
        self.assertFalse(ring["dim"])

    def test_popup_off_gives_notification_with_buttons(self):
        self.add(popup=False)
        self.at(7, 6, 30)
        self.assertFalse(self.fx.published["ringing"]["popup"])
        self.assertFalse(self.fx.published["ringing"]["dim"])  # nothing to dim behind
        self.assertTrue(self.fx.last("notify")[2]["actions"])

    def test_no_front_end_falls_back_to_notification_buttons(self):
        self.fx.frontend = False
        self.add(notify=False)  # popup wanted but cannot be drawn
        self.at(7, 6, 30)
        self.assertFalse(self.fx.published["ringing"]["popup"])
        self.assertTrue(self.fx.last("notify")[2]["actions"])

    def test_popup_with_front_end_uses_plain_notification(self):
        self.add()
        self.at(7, 6, 30)
        self.assertFalse(self.fx.last("notify")[2]["actions"])

    def test_wake_screen_setting(self):
        with self.store.transaction():
            self.store.settings["wake_screen"] = False
        self.add()
        self.at(7, 6, 30)
        self.assertEqual(self.fx.count("wake_screen"), 0)

    def test_notification_button_actions(self):
        self.add()
        self.at(7, 6, 30)
        self.engine.action("snooze")
        self.assertIsNone(self.engine.ring)
        self.at(7, 6, 35)
        self.engine.action("stop")
        self.assertIsNone(self.engine.ring)

    def test_custom_ring_length(self):
        with self.store.transaction():
            self.store.settings["ring_seconds"] = 5
        self.add()
        self.at(7, 6, 30)
        self.at(7, 6, 30, 5)
        self.assertIsNone(self.engine.ring)


class MissedTests(EngineCase):
    def test_slightly_late_still_rings(self):
        self.add()
        self.at(7, 6, 38)  # PC woke 8 minutes late, grace is 10
        self.assertIsNotNone(self.engine.ring)

    def test_much_too_late_is_reported_not_rung(self):
        self.add(label="Gym")
        self.at(7, 8, 0)
        self.assertIsNone(self.engine.ring)
        self.assertEqual(self.fx.count("sound_start"), 0)
        self.assertEqual(self.fx.last("notify_missed")[1], ("Missed alarm", "Gym at 06:30"))

    def test_several_missed_days_give_one_report(self):
        self.add()
        self.at(10, 8, 0)  # three days later
        self.assertEqual(self.fx.count("notify_missed"), 1)
        self.assertIsNone(self.engine.ring)
        self.at(11, 6, 30)
        self.assertIsNotNone(self.engine.ring)  # and it keeps working after that

    def test_alarm_created_after_its_time_waits_for_tomorrow(self):
        self.now = ts(7, 7, 0)
        self.add()
        self.engine.tick()
        self.assertIsNone(self.engine.ring)
        self.at(8, 6, 30)
        self.assertIsNotNone(self.engine.ring)


class TestRingAndSleepTests(EngineCase):
    def test_test_ring_leaves_the_schedule_alone(self):
        aid = self.add()
        self.engine.test(aid)
        self.assertEqual(self.engine.ring.entries[0].cause, "test")
        self.assertEqual(self.store.get(aid).last_fired, 0.0)
        self.engine.stop()
        self.at(7, 6, 30)
        self.assertIsNotNone(self.engine.ring)  # the real one still rings

    def test_test_without_id(self):
        self.engine.test()
        self.assertEqual(self.engine.ring.labels()[0], "Test alarm")

    def test_test_with_unknown_id(self):
        with self.assertRaises(ValueError):
            self.engine.test(99)

    def test_next_wakeup(self):
        self.assertEqual(self.engine.next_wakeup(), 20.0)  # nothing scheduled: heartbeat only
        self.add(time="06:00:10")
        self.assertAlmostEqual(self.engine.next_wakeup(), 10.0)
        self.at(7, 6, 0, 10)
        self.assertAlmostEqual(self.engine.next_wakeup(), 0.5)  # ringing: keep the sound alive


class ReminderCase(EngineCase):
    def reminder(self, minutes=30, label="Look away", **kw):
        kw.setdefault("sound", False)
        kw.setdefault("dim", False)
        return self.add(repeat="every", every_minutes=minutes, label=label, time="00:00", **kw)

    def basics(self):
        return (self.reminder(30, "Look away"), self.reminder(60, "Drink water"), self.reminder(120, "Walk"))

    def use(self, minutes, answer=True):
        """Sit at the PC, ticking as the service does. Returns [(minute since the start, [labels])] of new cards."""
        begin, cards = self.now, []
        seen = self.engine.nudge.started if self.engine.nudge else None  # one that is already up is not new
        self.engine.tick()
        for _ in range(int(minutes * 6)):
            self.now += 10
            self.engine.tick()
            strip = self.engine.nudge
            if strip and strip.started != seen:
                seen = strip.started
                cards.append((round((self.now - begin) / 60), [a.label for a in strip.group]))
                if answer:
                    self.engine.stop()
        return cards

    def leave(self, minutes):
        """Walk away (no input) for this long, then come back."""
        self.fx.left_at = self.now
        for _ in range(int(minutes * 6)):
            self.now += 10
            self.engine.tick()
        self.fx.left_at = None
        self.engine.tick()


class ScreenTimeTests(ReminderCase):
    """Reminders count time at the screen, not time on the clock."""

    def test_switching_the_pc_on_does_not_remind_straight_away(self):
        self.reminder()
        self.now = ts(7, 11, 14)  # whatever the clock says when you sit down
        self.assertEqual(self.use(29), [])
        self.assertEqual(self.use(2), [(1, ["Look away"])])

    def test_the_three_basics_share_a_card_instead_of_piling_up(self):
        self.basics()
        self.assertEqual(self.use(121), [
            (30, ["Look away"]),
            (60, ["Look away", "Drink water"]),
            (90, ["Look away"]),
            (120, ["Look away", "Drink water", "Walk"]),
        ])

    def test_one_that_is_nearly_due_joins_the_card(self):
        self.reminder(30, "Eyes")
        self.reminder(33, "Water")
        self.assertEqual(self.use(35), [(30, ["Eyes", "Water"])])

    def test_one_that_is_not_near_waits_for_its_own_turn(self):
        self.reminder(30, "Eyes")
        self.reminder(45, "Water")
        self.assertEqual(self.use(61), [(30, ["Eyes"]), (45, ["Water"]), (60, ["Eyes"])])

    def test_a_short_absence_pauses_the_count(self):
        self.reminder()
        self.assertEqual(self.use(20), [])
        self.leave(3)
        self.assertEqual(self.use(9), [])
        self.assertEqual(self.use(2), [(1, ["Look away"])])

    def test_a_real_break_starts_over(self):
        self.reminder()
        self.use(25)
        self.leave(6)
        self.assertEqual(self.engine.screen.session, 0)
        self.assertEqual(self.use(29), [])
        self.assertEqual(len(self.use(2)), 1)

    def test_the_break_length_is_a_setting(self):
        with self.store.transaction():
            self.store.settings["break_minutes"] = 15
        rid = self.reminder()
        self.use(25)
        self.leave(6)
        self.assertEqual(self.engine.screen.used[rid], 25 * 60)

    def test_idle_time_noticed_late_is_taken_back(self):
        rid = self.reminder()
        self.use(20)
        self.fx.left_at = self.now - 120  # the compositor tells us after two minutes without input
        self.now += 10
        self.engine.tick()
        self.assertEqual(self.engine.screen.used[rid], 18 * 60)

    def test_sleep_counts_as_a_break(self):
        rid = self.reminder()
        self.use(25)
        self.now += 3600  # lid closed
        self.engine.tick()
        self.assertEqual(self.engine.screen.used[rid], 0)
        self.assertIsNone(self.engine.ring)

    def test_a_short_sleep_only_pauses(self):
        rid = self.reminder()
        self.use(25)
        self.now += 120
        self.engine.tick()
        self.assertEqual(self.engine.screen.used[rid], 25 * 60)

    def test_nothing_is_shown_to_an_empty_chair(self):
        self.reminder(1)
        self.fx.left_at = self.now
        self.assertEqual(self.use(10), [])
        self.assertEqual(self.fx.count("notify"), 0)

    def test_outside_its_days_and_hours_it_neither_counts_nor_shows(self):
        self.add(repeat="every", every_minutes=30, time="09:00", until="18:00", label="Office")
        self.add(repeat="every", every_minutes=30, time="00:00", days=[5, 6], label="Weekend")
        self.assertEqual(self.use(60), [])  # Monday 06:00 to 07:00
        self.now = ts(7, 9, 0)
        self.engine.screen.last = self.now
        self.assertEqual(self.use(31), [(30, ["Office"])])

    def test_switching_one_on_starts_it_from_zero(self):
        rid = self.reminder()
        self.use(20)
        with self.store.transaction():
            self.store.get(rid).armed_from = self.now
        self.engine.reload()
        self.assertEqual(self.engine.screen.used[rid], 0)

    def test_the_count_survives_a_restart_of_the_service(self):
        self.reminder()
        self.use(20)
        self.engine = Engine(self.store, self.fx, clock=lambda: self.now)
        self.assertEqual(self.use(11), [(10, ["Look away"])])

    def test_the_service_wakes_often_enough_to_follow_you(self):
        self.reminder()
        self.engine.tick()
        self.assertLessEqual(self.engine.next_wakeup(), 10.0)


class ReminderStripTests(ReminderCase):
    """What the strip does: nudge, wait if asked, never nag."""

    def due(self, minutes=1, **kw):
        rid = self.reminder(minutes, **kw)
        self.use(minutes, answer=False)
        self.assertIsNotNone(self.engine.nudge)
        return rid

    def test_it_counts_down_thirty_seconds_and_closes_quietly(self):
        with self.store.transaction():
            self.store.settings["on_timeout"] = "snooze"
        self.due()
        self.assertEqual(self.engine.nudge.deadline - self.engine.nudge.started, 30)
        self.now += 29
        self.engine.tick()
        self.assertIsNotNone(self.engine.nudge)
        self.now += 1
        self.engine.tick()
        self.assertIsNone(self.engine.nudge)
        self.assertEqual(self.engine.snoozed, {})
        self.assertEqual(self.fx.count("notify_missed"), 0)

    def test_it_is_not_the_alarm_screen(self):
        self.due(sound=True)
        self.now += 5
        self.engine.tick()
        self.assertIsNone(self.engine.ring)
        self.assertIsNone(self.fx.published["ringing"])
        self.assertEqual((self.fx.count("sound_start"), self.fx.count("sound_tick")), (1, 0))  # once
        self.assertEqual(self.fx.count("wake_screen"), 0)

    def test_one_notification_for_the_whole_group_without_buttons(self):
        self.reminder(1, "Eyes")
        self.reminder(1, "Water")
        self.use(1, answer=False)
        self.assertEqual(self.fx.count("notify"), 1)
        _, args, kwargs = self.fx.last("notify")
        self.assertEqual(args, ("Time for a break", "Eyes, Water"))
        self.assertFalse(kwargs["actions"])

    def test_any_number_goes_on_one_strip(self):
        for name in ("Eyes", "Water", "Walk", "Posture", "Medicine"):
            self.reminder(1, name)
        self.assertEqual(self.use(1.5), [(1, ["Eyes", "Water", "Walk", "Posture", "Medicine"])])

    def test_snooze_brings_it_back_in_one_minute(self):
        self.due(30)
        self.assertTrue(self.engine.snooze())
        self.assertIsNone(self.engine.nudge)
        self.assertEqual(self.engine.snoozed, {})  # it is screen time, not an alarm snooze
        self.assertEqual(self.use(1.5), [(1, ["Look away"])])

    def test_snooze_length_is_its_own_setting(self):
        with self.store.transaction():
            self.store.settings.update(snooze_minutes=9, reminder_snooze_minutes=3)
        self.due(30)
        self.engine.snooze()
        self.assertEqual(self.use(4), [(3, ["Look away"])])

    def test_snoozing_again_and_again_keeps_working(self):
        self.due(30)
        for _ in range(3):
            self.assertTrue(self.engine.snooze())  # while the strip is still up
            self.assertEqual(len(self.use(1, answer=False)), 1)

    def test_nothing_else_interrupts_during_a_snooze(self):
        self.reminder(30, "Eyes")
        self.reminder(31, "Water")
        self.reminder(60, "Walk")
        with self.store.transaction():
            self.store.settings["reminder_snooze_minutes"] = 5
        self.use(30, answer=False)
        self.engine.snooze()
        self.assertEqual(self.use(4.8), [])  # Water falls due in this time, and waits
        self.assertEqual(self.use(1), [(0, ["Eyes", "Water"])])

    def test_walking_away_during_a_snooze_starts_over(self):
        rid = self.due(30)
        self.engine.snooze()
        self.leave(6)
        self.assertEqual((self.engine.screen.quiet, self.engine.screen.used[rid]), (0, 0))

    def test_done_closes_it(self):
        self.due(30)
        self.assertTrue(self.engine.stop())
        self.assertIsNone(self.engine.nudge)
        self.assertEqual(self.use(29), [])

    def test_a_second_one_joins_the_strip_that_is_up(self):
        self.reminder(10, "Eyes")
        self.reminder(10, "Water")
        self.use(9)
        with self.store.transaction():
            self.store.get(2).every_minutes = 20
        self.engine.screen.used[2] = 20 * 60 - 70  # due ten seconds after the first
        self.use(1, answer=False)
        self.engine.screen.used[2] = 20 * 60
        self.now += 10
        self.engine.tick()
        self.assertEqual([a.label for a in self.engine.nudge.group], ["Eyes", "Water"])

    def test_an_alarm_takes_over(self):
        self.add(time="06:01:05", label="Meeting")
        self.due()
        self.at(7, 6, 1, 5)
        self.assertIsNone(self.engine.nudge)
        self.assertEqual(self.engine.ring.labels(), ["Meeting"])

    def test_the_strip_waits_while_an_alarm_rings(self):
        self.add(time="06:00:50", label="Meeting")
        self.reminder(1)
        self.assertEqual(self.use(1, answer=False), [])
        self.assertEqual(self.engine.ring.labels(), ["Meeting"])
        self.engine.stop()
        self.assertEqual(len(self.use(0.5)), 1)

    def test_what_the_front_ends_are_told(self):
        with self.store.transaction():
            self.store.settings["vary_words"] = False
        rid = self.reminder(30, "Drink some water", dim=True)
        self.use(10)
        snap = self.fx.published
        self.assertEqual((snap["next"]["kind"], snap["next"]["at"]), ("reminder", self.now + 20 * 60))
        self.assertEqual((snap["alarms"][0]["left"], snap["alarms"][0]["icon"]), (20 * 60, "bottle"))
        self.assertEqual(snap["screen"]["since_break"], 10 * 60)
        self.engine.test(rid)
        strip = self.fx.published["nudge"]
        self.assertEqual((strip["minutes"], strip["seconds"], strip["snooze_minutes"]), (10, 30, 1))
        self.assertEqual((strip["dim"], strip["dim_level"]), (True, 0.4))
        self.assertEqual(strip["items"], [{"id": rid, "label": "Drink some water", "icon": "bottle"}])

    def test_paused_reminders_have_no_next_time(self):
        self.reminder()
        self.use(5)
        self.fx.left_at = self.now
        self.now += 10
        self.engine.tick()
        self.assertIsNone(self.fx.published["next"])
        self.assertFalse(self.fx.published["screen"]["present"])

    def test_showing_them_by_hand_leaves_the_counts_alone(self):
        a, b, c = self.basics()
        self.use(10)
        self.engine.test(c, a, b)
        self.assertEqual([x.label for x in self.engine.nudge.group], ["Look away", "Drink water", "Walk"])
        self.assertEqual(self.engine.screen.used[a], 10 * 60)


class UnansweredReminderTests(ReminderCase):
    """Nothing pressed: ask again a minute later, five times, then let go. Done ends it at once."""

    def times(self, cards):
        return len(cards)

    def due(self, minutes=30, label="Look away"):
        rid = self.reminder(minutes, label)
        self.use(minutes, answer=False)
        self.assertIsNotNone(self.engine.nudge)
        return rid

    def run_out(self):
        """Let the countdown of the strip that is up reach zero."""
        self.assertIsNotNone(self.engine.nudge)
        self.use(0.5, answer=False)
        self.assertIsNone(self.engine.nudge)

    def test_it_comes_back_after_a_full_minute(self):
        self.due()
        self.run_out()
        self.use(50 / 60, answer=False)
        self.assertIsNone(self.engine.nudge)
        self.use(10 / 60, answer=False)
        self.assertIsNotNone(self.engine.nudge)
        self.assertEqual((self.fx.published["nudge"]["again"], self.fx.published["nudge"]["repeats"]), (1, 5))

    def test_five_more_times_then_it_stops_until_it_is_next_due(self):
        self.due()  # the first time
        cards = self.use(20, answer=False)
        self.assertEqual(self.times(cards), 5)  # at 1.5 minute steps
        self.assertIsNone(self.engine.nudge)
        # the last repeat came 7.5 minutes after the first, so the next round is 37.5 minutes after it
        self.assertEqual(self.use(17, answer=False), [])
        self.assertEqual(self.engine.screen.ignored, {})  # let go: the next round starts clean
        self.assertEqual(self.times(self.use(1, answer=False)), 1)

    def test_done_stops_it(self):
        self.due()
        self.run_out()
        self.use(1, answer=False)
        self.assertTrue(self.engine.stop())
        self.assertEqual(self.use(25), [])
        self.assertEqual(self.engine.screen.ignored, {})

    def test_the_next_one_counts_a_full_interval_from_done(self):
        self.due()
        self.run_out()
        self.use(1, answer=False)  # it came back
        self.assertIsNotNone(self.engine.nudge)
        self.use(20 / 60, answer=False)  # 20 s later you press Done
        self.assertTrue(self.engine.stop())
        self.assertEqual(self.use(29.75, answer=False), [])  # 29 min 40 s after Done: still quiet
        self.assertEqual(self.times(self.use(1, answer=False)), 1)  # 30 min after Done: here it is

    def test_pressing_snooze_gives_five_fresh_repeats(self):
        self.due()
        for _ in range(3):
            self.run_out()
            self.use(1, answer=False)
        self.assertTrue(self.engine.snooze())
        self.use(1, answer=False)  # the snoozed one
        self.assertEqual(self.times(self.use(20, answer=False)), 5)

    def test_a_whole_group_repeats_together(self):
        for name in ("Eyes", "Water", "Walk", "Posture"):
            self.reminder(30, name)
        self.use(30, answer=False)
        cards = self.use(20, answer=False)
        self.assertEqual([labels for _, labels in cards], [["Eyes", "Water", "Walk", "Posture"]] * 5)

    def test_a_real_break_forgets_the_repeats(self):
        self.due()
        self.run_out()
        self.leave(6)
        self.assertEqual(self.engine.screen.ignored, {})
        self.assertEqual(self.use(25), [])

    def test_a_short_absence_only_postpones_the_repeat(self):
        self.due()
        self.run_out()
        self.leave(3)
        self.assertEqual(self.times(self.use(2, answer=False)), 1)

    def test_it_can_be_switched_off(self):
        with self.store.transaction():
            self.store.settings["reminder_repeats"] = 0
        self.due()
        self.assertEqual(self.use(25, answer=False), [])

    def test_without_the_strip_there_is_nothing_to_press_so_it_does_not_repeat(self):
        self.fx.frontend = False
        self.due()
        self.assertEqual(self.use(25, answer=False), [])

    def test_an_alarm_that_covers_it_does_not_count_and_it_comes_back(self):
        self.add(time="06:30:05", label="Meeting")
        self.due()
        self.use(10 / 60, answer=False)
        self.assertEqual(self.engine.ring.labels(), ["Meeting"])
        self.engine.stop()
        self.assertEqual(self.engine.screen.ignored, {})
        self.assertEqual(self.times(self.use(70 / 60, answer=False)), 1)
        self.assertEqual(self.fx.published["nudge"]["again"], 0)

    def test_a_strip_shown_by_hand_behaves_the_same(self):
        rid = self.reminder(30)
        self.use(5)
        self.engine.test(rid)
        self.assertEqual(self.times(self.use(2, answer=False)), 1)

    def test_the_count_survives_a_restart_of_the_service(self):
        self.due()
        self.run_out()
        again = ScreenTime()
        again.load(self.engine.screen.dump())
        self.assertEqual(again.ignored, self.engine.screen.ignored)
        self.assertEqual(list(again.ignored.values()), [1])


class FullScreenHoldTests(ReminderCase):
    """A film or a talk is full screen: the reminder waits for it, and comes the moment it ends."""

    def sit(self, seconds):
        for _ in range(int(seconds // 10)):
            self.now += 10
            self.engine.tick()

    def test_a_reminder_waits_while_a_window_is_full_screen(self):
        self.reminder(1)
        self.fx.full_screen = True
        self.sit(90)
        self.assertIsNone(self.engine.nudge)
        self.assertTrue(self.engine.held)
        self.assertTrue(self.fx.published["screen"]["held"])
        self.fx.full_screen = False
        self.sit(10)
        self.assertIsNotNone(self.engine.nudge)  # right after it ended, not a whole interval later
        self.assertFalse(self.engine.held)

    def test_it_is_only_looked_for_while_something_is_waiting(self):
        self.reminder(10)
        self.fx.full_screen = True
        self.sit(300)  # five minutes of a film, the reminder is not due yet
        self.assertEqual(self.fx.looks, 0)
        self.assertFalse(self.engine.held)

    def test_it_does_not_look_more_than_every_few_seconds(self):
        self.reminder(1)
        self.fx.full_screen = True
        self.sit(60)  # due at the end of the minute
        self.fx.looks = 0
        for _ in range(40):  # ten seconds of 0.25 s ticks
            self.now += 0.25
            self.engine.tick()
        self.assertLessEqual(self.fx.looks, 4)

    def test_a_waiting_reminder_does_not_make_the_service_spin(self):
        self.reminder(1)
        self.fx.full_screen = True
        self.sit(70)
        self.assertTrue(self.engine.held)
        self.assertGreaterEqual(self.engine.next_wakeup(), 1.0)

    def test_the_count_is_not_lost_while_it_waits(self):
        a = self.reminder(1)
        self.fx.full_screen = True
        self.sit(300)
        self.assertEqual(self.engine.screen.left(self.store.get(a)), 0)  # still due, not started over

    def test_the_setting_turns_it_off(self):
        self.reminder(1)
        with self.store.transaction():
            self.store.settings["hold_fullscreen"] = 0
        self.fx.full_screen = True
        self.sit(70)
        self.assertIsNotNone(self.engine.nudge)
        self.assertEqual(self.fx.looks, 0)

    def test_it_gives_up_waiting_after_the_limit(self):
        # someone who browses full screen all day must still be reminded
        self.reminder(1)
        self.fx.full_screen = True
        self.sit(60 + 29 * 60)  # due at one minute, held for 29 of the 30 minutes
        self.assertIsNone(self.engine.nudge)
        self.assertTrue(self.engine.held)
        self.sit(70)
        self.assertIsNotNone(self.engine.nudge)
        self.assertFalse(self.engine.held)

    def test_an_alarm_still_rings_over_a_full_screen_window(self):
        self.fx.full_screen = True
        self.add(time="06:01")
        self.sit(70)
        self.assertIsNotNone(self.engine.ring)

    def test_nothing_waits_when_no_window_is_full_screen(self):
        self.reminder(1)
        self.sit(70)
        self.assertIsNotNone(self.engine.nudge)
        self.assertFalse(self.engine.held)


class AutoSnoozeTests(EngineCase):
    def test_an_alarm_nobody_answers_gives_up_in_the_end(self):
        with self.store.transaction():
            self.store.settings.update(on_timeout="snooze", snooze_minutes=1)
        self.add()
        self.at(7, 6, 30)
        rings = 0
        for _ in range(600):
            self.now += 10
            self.engine.tick()
        rings = self.fx.count("sound_start")
        self.assertEqual(rings, MAX_AUTO_SNOOZES + 1)
        self.assertEqual(self.fx.count("notify_missed"), 1)
        self.assertEqual(self.engine.snoozed, {})


class AwayTests(EngineCase):
    """An alarm with "skip if away" is dropped when nobody is there; ordinary alarms ring regardless."""

    def nudge(self, **kw):
        kw.setdefault("time", "09:30")
        kw.setdefault("skip_if_away", True)
        return self.add(**kw)

    def test_skipped_while_you_are_away_and_rings_the_next_day(self):
        self.nudge()
        self.fx.away = True  # locked, screen off
        self.at(7, 9, 30, 1)
        self.assertIsNone(self.engine.ring)
        self.assertEqual(self.fx.count("notify"), 0)
        self.assertEqual(self.fx.count("wake_screen"), 0)
        self.assertEqual(self.fx.count("notify_missed"), 0)
        self.fx.away = False
        self.at(8, 9, 30, 1)
        self.assertIsNotNone(self.engine.ring)

    def test_it_never_wakes_the_screen(self):
        self.nudge()
        self.at(7, 9, 30, 1)
        self.assertIsNotNone(self.engine.ring)
        self.assertEqual(self.fx.count("wake_screen"), 0)

    def test_an_ordinary_alarm_rings_and_wakes_the_screen_even_when_you_are_away(self):
        self.add(time="06:30")
        self.fx.away = True
        self.at(7, 6, 30, 1)
        self.assertIsNotNone(self.engine.ring)
        self.assertEqual(self.fx.count("wake_screen"), 1)

    def test_due_while_the_pc_slept_is_skipped_even_inside_the_grace_period(self):
        self.nudge()
        self.at(7, 9, 33)
        self.assertIsNone(self.engine.ring)
        self.assertEqual(self.fx.count("notify_missed"), 0)

    def test_only_seconds_late_still_rings(self):
        self.nudge()
        self.at(7, 9, 30, 45)
        self.assertIsNotNone(self.engine.ring)

    def test_a_snooze_that_ends_while_you_are_away_is_dropped(self):
        aid = self.nudge()
        self.at(7, 9, 30, 1)
        self.engine.snooze(5)
        self.fx.away = True
        self.at(7, 9, 36)
        self.assertIsNone(self.engine.ring)
        self.assertEqual(self.engine.snoozed, {})
        self.assertIsNotNone(self.store.get(aid))

    def test_a_queued_one_is_checked_again_when_its_turn_comes(self):
        self.add(time="09:30", label="Meeting")
        self.nudge()
        self.at(7, 9, 30, 1)
        self.assertEqual(self.engine.ring.labels()[0], "Meeting")
        self.fx.away = True
        self.engine.stop()
        self.at(7, 9, 30, 5)
        self.assertIsNone(self.engine.ring)

    def test_a_skipped_timer_is_removed(self):
        aid = self.add(repeat="once", dates=["2026-12-07"], time="06:10:00", timer=True, skip_if_away=True)
        self.fx.away = True
        self.at(7, 6, 10, 1)
        self.assertIsNone(self.engine.ring)
        self.assertIsNone(self.store.get(aid))


if __name__ == "__main__":
    unittest.main()
