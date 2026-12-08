"""Gentle reminders, sitting reminders, the calm gap, and a whole simulated day."""

import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from hencall import effects, paths, phrases
from hencall.care import care_set
from hencall.model import Alarm, describe, reminder_icon
from hencall.reminders import NEVER, ScreenTime, next_mark

from tests.test_engine import ReminderCase, ts
from tests.test_store_cli import CliCase

LIPS, SKIN, REST3, REST4, REST6, BED = (item["label"] for item in care_set())


class CareCase(ReminderCase):
    def setting(self, **kw):
        with self.store.transaction():
            self.store.settings.update(kw)

    def gentle(self, minutes=120, label="Lips", **kw):
        return self.reminder(minutes, label, gentle=True, **kw)

    def sitting(self, minutes=180, label="Rest", **kw):
        return self.reminder(minutes, label, sitting=True, gentle=True, **kw)

    def note(self, at="06:30", label="Bedtime", **kw):
        kw.setdefault("sound", False)
        return self.add(time=at, label=label, gentle=True, **kw)


class CalmGapTests(CareCase):
    def test_two_different_strips_are_ten_minutes_apart(self):
        self.reminder(30, "Eyes")
        self.reminder(12, "Neck")  # comes at 12, 24, then would be due 6 minutes after the eyes
        starts = [minute for minute, _ in self.use(70)]
        self.assertTrue(all(b - a >= 10 for a, b in zip(starts, starts[1:])), starts)

    def test_a_short_interval_of_your_own_is_never_stretched(self):
        self.reminder(5, "Neck")
        self.assertEqual([minute for minute, _ in self.use(20)], [5, 10, 15, 20])

    def test_the_gap_is_a_setting(self):
        self.setting(calm_minutes=0)
        self.reminder(30, "Eyes")
        self.reminder(45, "Water")
        self.use(30)
        self.engine.screen.used[2] = 45 * 60 - 60
        self.assertEqual(self.use(2), [(1, ["Water"])])

    def test_your_own_snooze_is_not_held_back(self):
        self.reminder(30, "Eyes")
        self.use(30, answer=False)
        self.engine.snooze()
        self.assertEqual(self.use(2), [(1, ["Eyes"])])

    def test_a_break_ends_the_gap(self):
        self.reminder(30, "Eyes")
        self.use(30)
        self.leave(6)
        self.assertIsNone(self.engine.screen.since)


class GentleTests(CareCase):
    def test_it_waits_and_joins_the_next_strip(self):
        self.reminder(30, "Eyes")
        self.gentle(20, "Lips")
        self.assertEqual(self.use(31), [(30, ["Eyes", "Lips"])])

    def test_alone_it_comes_by_itself_after_a_while(self):
        self.gentle(20, "Lips")
        self.assertEqual(self.use(51), [(50, ["Lips"])])

    def test_the_wait_is_a_setting(self):
        self.setting(gentle_wait_minutes=0)
        self.gentle(20, "Lips")
        self.assertEqual(self.use(21), [(20, ["Lips"])])

    def test_a_tea_break_does_not_put_the_vaseline_on(self):
        lips = self.gentle(120)
        eyes = self.reminder(150, "Eyes")
        self.use(60)
        self.leave(10)
        self.assertAlmostEqual(self.engine.screen.used[lips], 60 * 60, delta=30)
        self.assertEqual(self.engine.screen.used[eyes], 0)

    def test_a_night_away_starts_it_over(self):
        lips = self.gentle(120)
        self.use(60)
        self.leave(241)
        self.assertEqual(self.engine.screen.used[lips], 0)

    def test_an_ignored_one_is_asked_once_more_ten_minutes_later(self):
        self.setting(gentle_wait_minutes=0)
        self.gentle(30, "Lips")
        self.use(30, answer=False)
        self.assertEqual([minute for minute, _ in self.use(25, answer=False)], [10])
        self.assertIsNone(self.engine.nudge)
        self.assertEqual((self.engine.screen.retry, self.engine.screen.ignored), ({}, {}))

    def test_in_a_mixed_group_each_keeps_its_own_way(self):
        self.setting(gentle_wait_minutes=0)
        self.reminder(30, "Eyes")
        self.gentle(30, "Lips")
        self.use(30, answer=False)
        cards = [labels for _, labels in self.use(25, answer=False)]
        self.assertEqual(sum("Eyes" in c for c in cards), 5)  # every minute or so, five times
        self.assertEqual(sum("Lips" in c for c in cards), 1)  # once

    def test_its_follow_up_does_not_arrive_right_behind_your_quick_repeats(self):
        self.setting(gentle_wait_minutes=0)
        self.reminder(30, "Eyes")
        self.gentle(30, "Lips")
        self.use(30, answer=False)
        cards = self.use(25, answer=False)
        last_eyes = max(minute for minute, labels in cards if "Eyes" in labels)
        lips = next(minute for minute, labels in cards if "Lips" in labels)
        self.assertGreaterEqual(lips - last_eyes, 10)

    def test_your_snooze_of_a_gentle_one_is_exact(self):
        self.setting(gentle_wait_minutes=0)
        self.gentle(30, "Lips")
        self.use(30, answer=False)
        self.engine.snooze(2)
        self.assertEqual(self.use(3), [(2, ["Lips"])])

    def test_the_strip_says_how_often_it_will_ask(self):
        self.setting(gentle_wait_minutes=0)
        self.gentle(30, "Lips")
        self.use(30, answer=False)
        self.assertEqual((self.fx.published["nudge"]["again"], self.fx.published["nudge"]["repeats"]), (0, 1))

    def test_the_panel_is_told_that_it_waits_to_join(self):
        self.gentle(20, "Lips")
        self.use(25)
        row = self.fx.published["alarms"][0]
        self.assertTrue(row["waiting"])
        self.assertEqual(row["left"], 0)
        self.assertAlmostEqual(self.fx.published["next"]["at"], self.now + 25 * 60, delta=60)


class SittingTests(CareCase):
    def test_it_comes_once_at_its_mark(self):
        self.sitting(60, "Rest")
        self.assertEqual(self.use(200), [(60, ["Rest"])])
        row = self.fx.published["alarms"][0]
        self.assertTrue(row["passed"])
        self.assertIsNone(row["next"])

    def test_and_then_again_if_asked_to(self):
        self.sitting(60, "Stop", then_minutes=30)
        self.assertEqual([m for m, _ in self.use(151)], [60, 90, 120, 150])

    def test_a_real_break_starts_the_sitting_over(self):
        self.sitting(60, "Rest")
        self.use(61)
        self.leave(6)
        self.assertEqual(self.use(61), [(60, ["Rest"])])

    def test_a_short_absence_does_not(self):
        self.sitting(60, "Rest")
        self.use(40)
        self.leave(3)
        self.assertEqual(self.use(25), [(20, ["Rest"])])

    def test_it_leads_the_strip(self):
        self.reminder(60, "Eyes")
        self.sitting(60, "Rest")
        self.assertEqual(self.use(61), [(60, ["Rest", "Eyes"])])

    def test_only_the_longest_is_shown_when_several_are_due(self):
        self.sitting(60, "One hour")
        self.sitting(70, "Longer")
        self.fx.full_screen = True  # a film: both fall due while it runs
        self.setting(hold_fullscreen=90)
        self.assertEqual(self.use(75), [])
        self.fx.full_screen = False
        self.assertEqual([labels for _, labels in self.use(30)], [["Longer"]])

    def test_one_added_late_does_not_jump_in(self):
        self.reminder(240, "Eyes")
        self.use(90)
        self.sitting(60, "Rest")
        self.assertEqual(self.use(30), [])

    def test_its_marks(self):
        a = Alarm(id=1, time="00:00", repeat="every", every_minutes=360, then_minutes=60, sitting=True)
        self.assertEqual(next_mark(a, 0), 360 * 60)
        self.assertEqual(next_mark(a, 360 * 60), 420 * 60)
        self.assertEqual(next_mark(a, 400 * 60), 420 * 60)
        a.then_minutes = 0
        self.assertEqual(next_mark(a, 360 * 60), NEVER)


class ClockNoteTests(CareCase):
    def test_it_comes_as_a_strip_never_as_the_alarm_screen(self):
        self.note()
        self.at(7, 6, 30, 1)
        self.assertIsNone(self.engine.ring)
        self.assertEqual([a.label for a in self.engine.nudge.group], ["Bedtime"])
        self.assertEqual(self.fx.count("wake_screen"), 0)
        self.assertEqual(self.fx.published["nudge"]["items"][0]["icon"], "moon-stars")

    def test_done_ends_it_until_tomorrow(self):
        self.note()
        self.at(7, 6, 30, 1)
        self.assertTrue(self.engine.stop())
        self.assertEqual(self.use(30), [])
        self.at(8, 6, 30, 1)
        self.assertIsNotNone(self.engine.nudge)

    def test_it_waits_for_you(self):
        self.note()
        self.fx.left_at = self.now
        self.use(60)
        self.assertIsNone(self.engine.nudge)
        self.fx.left_at = None
        self.assertEqual(len(self.use(2)), 1)

    def test_but_not_for_ever(self):
        self.note()
        self.fx.left_at = self.now
        self.use(30 + 121)
        self.fx.left_at = None
        self.assertEqual(self.use(10), [])

    def test_missed_while_the_pc_was_off(self):
        self.note()
        self.at(7, 9, 0)
        self.assertIsNone(self.engine.nudge)
        self.assertEqual(self.fx.count("notify_missed"), 0)

    def test_ignored_it_comes_once_more(self):
        self.note()
        self.at(7, 6, 30, 1)
        self.assertEqual(len(self.use(40, answer=False)), 1)
        self.assertIsNone(self.engine.nudge)
        self.assertEqual(self.engine.screen.waiting_ids(), set())

    def test_snooze_brings_it_back(self):
        self.note()
        self.at(7, 6, 30, 1)
        self.assertTrue(self.engine.snooze(5))
        self.assertEqual(self.use(6), [(5, ["Bedtime"])])

    def test_a_one_time_note_still_works_after_it_switched_itself_off(self):
        self.note(repeat="once", dates=["2026-12-07"])
        self.at(7, 6, 30, 1)
        self.assertFalse(self.store.alarms[0].enabled)
        self.assertEqual(len(self.use(40, answer=False)), 1)  # asked once more all the same

    def test_deleting_it_forgets_it(self):
        rid = self.note()
        self.fx.left_at = self.now
        self.use(31)
        with self.store.transaction():
            self.store.remove(rid)
        self.engine.cancel_snooze([rid])
        self.engine.reload()
        self.fx.left_at = None
        self.assertEqual(self.use(5), [])

    def test_two_close_together_are_still_ten_minutes_apart(self):
        self.note(at="06:30", label="First")
        self.note(at="06:33", label="Second")
        self.at(7, 6, 29)
        cards = self.use(20)
        self.assertEqual([labels for _, labels in cards], [["First"], ["Second"]])
        self.assertGreaterEqual(cards[1][0] - cards[0][0], 10)

    def test_shown_by_hand(self):
        rid = self.note(at="23:00")
        self.engine.test(rid)
        self.assertIsNone(self.engine.ring)
        self.assertEqual([a.label for a in self.engine.nudge.group], ["Bedtime"])

    def test_it_is_a_reminder_to_the_bar(self):
        self.note()
        self.engine.publish()
        self.assertEqual(self.fx.published["next"]["kind"], "reminder")


class WholeDayTests(CareCase):
    """The three basics plus the care set, through a working day: calm, complete, and never crowded."""

    def day(self, answer):
        self.now = ts(7, 14, 0)
        self.reminder(30, "Look away from the screen")
        self.reminder(60, "Drink some water")
        self.reminder(120, "Stand up and walk around")
        for item in care_set():
            self.add(**{"time": "00:00", "sound": False, **item})
        shown = self.use(7 * 60, answer=answer)  # 14:00 to 21:00 without leaving
        self.leave(40)  # dinner
        later = self.use(2 * 60, answer=answer)  # 21:40 to 23:40
        return shown, later

    def test_strips_never_crowd_each_other_and_everything_gets_its_turn(self):
        shown, later = self.day(answer=True)
        for cards in (shown, later):
            starts = [minute for minute, _ in cards]
            self.assertTrue(all(b - a >= 10 for a, b in zip(starts, starts[1:])), starts)
        said = [label for _, labels in shown for label in labels]
        self.assertEqual((said.count(REST3), said.count(REST4), said.count(REST6)), (1, 1, 2))
        self.assertEqual((said.count(LIPS), said.count(SKIN)), (3, 2))
        self.assertEqual(sum(BED in labels for _, labels in later), 1)
        # gentle ones never made a strip of their own while others were around
        for _, labels in shown:
            self.assertTrue(set(labels) - {LIPS, SKIN}, labels)

    def test_a_day_of_ignoring_everything_still_ends_every_chase(self):
        shown, _ = self.day(answer=False)
        said = [label for _, labels in shown for label in labels]
        self.assertEqual(said.count(REST3), 2)  # once, and once more
        self.assertLessEqual(said.count(LIPS), 8)


class FreshWordsTests(CareCase):
    def shown(self, rid):
        self.engine.test(rid)
        return self.fx.published["nudge"]["items"][0]["label"]

    def test_it_says_it_differently_each_time(self):
        lips = self.gentle(120, LIPS)
        said = [self.shown(lips) for _ in range(len(phrases.SENTENCES["lips"]))]
        self.assertEqual(sorted(said), sorted(phrases.SENTENCES["lips"]))  # each one once

    def test_never_the_same_twice_in_a_row(self):
        for name, pool in phrases.SENTENCES.items():
            said = [phrases.say(name, turn, 180) for turn in range(len(pool) * 5)]
            self.assertTrue(all(a != b for a, b in zip(said, said[1:])), name)

    def test_your_own_words_are_left_alone(self):
        rid = self.gentle(120, "Eye drops, left eye")
        self.assertEqual([self.shown(rid), self.shown(rid)], ["Eye drops, left eye"] * 2)

    def test_it_can_be_switched_off(self):
        self.setting(vary_words=False)
        lips = self.gentle(120, LIPS)
        self.assertEqual([self.shown(lips), self.shown(lips)], [LIPS, LIPS])

    def test_the_list_keeps_the_name(self):
        lips = self.gentle(120, LIPS)
        self.shown(lips)
        self.shown(lips)
        self.assertEqual(self.fx.published["alarms"][0]["label"], LIPS)

    def test_a_sitting_one_says_how_long(self):
        rest = self.sitting(180, REST3)
        self.assertIn("3 hours", self.shown(rest))
        self.engine.screen.session = 7 * 3600 + 60
        self.assertIn("7 hours", self.shown(rest))

    def test_a_restart_carries_on_where_it_was(self):
        lips = self.gentle(120, LIPS)
        first = self.shown(lips)
        again = type(self.engine)(self.store, self.fx, clock=lambda: self.now)
        self.assertEqual(again.said, {"lips": 1})
        again.test(lips)
        self.assertNotEqual(self.fx.published["nudge"]["items"][0]["label"], first)

    def test_every_ready_made_reminder_has_sentences_that_fit_one_line(self):
        for label in [item["label"] for item in care_set()] + ["Drink some water", "Look away from the screen",
                                                              "Stand up and walk around"]:
            self.assertIn(phrases.set_of(label), phrases.SENTENCES, label)
        for name, pool in phrases.SENTENCES.items():
            self.assertGreaterEqual(len(pool), 8, name)
            self.assertEqual(len(set(pool)), len(pool), name)
            for text in pool:
                self.assertLessEqual(len(text.replace("{time}", "10 hours")), 46, text)


class EarlyTestTests(CareCase):
    """`hencall test` may show a sitting reminder long before its time: that must not make it come true."""

    def check(self, answer):
        four = self.sitting(240, "Four hours now. Stretch and drink some water.")
        self.engine.test(four)
        answer()
        self.assertNotIn(four, self.engine.screen.retry)

    def test_unanswered(self):
        def wait_it_out():
            self.now += 31
            self.engine.tick()
            self.assertIsNone(self.fx.published["nudge"])

        self.check(wait_it_out)

    def test_snoozed(self):
        self.check(lambda: self.engine.snooze(5))

    def test_a_real_one_still_comes_back(self):
        three = self.sitting(180, REST3)
        self.engine.screen.sync(self.engine.reminders())
        self.engine.screen.session = 3 * 3600 + 5
        self.engine.test(three)
        self.engine.snooze(5)
        self.assertEqual(self.engine.screen.retry, {three: 300.0})


class ModelTests(unittest.TestCase):
    def make(self, **kw):
        a = Alarm(id=1, time="23:00", **kw)
        a.validate()
        return a

    def test_words(self):
        self.assertEqual(describe(self.make(repeat="every", every_minutes=120, gentle=True)), "Every 2 h, gentle")
        self.assertEqual(describe(self.make(repeat="every", every_minutes=180, sitting=True, gentle=True)),
                         "After 3 h without a break")
        self.assertEqual(describe(self.make(repeat="every", every_minutes=360, then_minutes=60, sitting=True)),
                         "After 6 h without a break, then every hour")
        self.assertEqual(describe(self.make(repeat="daily", gentle=True)), "Every day, gentle")

    def test_icons(self):
        def of(label, sitting=False):
            return reminder_icon(Alarm(id=1, time="00:00", label=label, sitting=sitting))

        self.assertEqual([of(item["label"], item.get("sitting", False)) for item in care_set()],
                         ["droplet-heart", "hand-sanitizer", "coffee", "shoe", "soup", "moon-stars"])
        self.assertEqual([of("Look away from the screen"), of("Drink some water"), of("Stand up and walk around")],
                         ["eye", "bottle", "shoe"])
        self.assertEqual(of("Boil the eggs"), "bell")

    def test_what_does_not_make_sense_is_refused(self):
        for bad in ({"repeat": "daily", "sitting": True},
                    {"repeat": "every", "every_minutes": 60, "then_minutes": 30},
                    {"repeat": "once", "dates": ["2026-12-07"], "timer": True, "gentle": True}):
            with self.assertRaises(ValueError):
                self.make(**bad)

    def test_the_set_is_valid(self):
        for item in care_set():
            self.make(**{k: v for k, v in item.items() if k != "time"})
        self.assertEqual(len(care_set(None)), len(care_set()) - 1)


class CareCommandTests(CliCase):
    """`hencall care`, `alarm sitting ...` and --gentle."""

    def labels(self):
        return [a.label for a in self.alarms()]

    def test_it_adds_the_set_once(self):
        code, out, err = self.run_cli("care")
        self.assertEqual(code, 0, err)
        self.assertEqual(len(self.alarms()), 6)
        self.assertIn("added 1", out)
        self.assertIn("already set", self.run_cli("care")[1])
        self.assertEqual(len(self.alarms()), 6)
        bed = next(a for a in self.alarms() if a.label == BED)
        self.assertEqual((bed.time, bed.repeat, bed.gentle, bed.sound, bed.dim), ("23:00", "daily", True, False, False))

    def test_bedtime_can_move_or_stay_away(self):
        self.run_cli("care", "--bedtime", "off")
        self.assertNotIn(BED, self.labels())
        self.run_cli("care", "--bedtime", "11:30pm")
        self.assertIn("now comes at 00:15", self.run_cli("care", "--bedtime", "00:15")[1])
        self.assertEqual([a.time for a in self.alarms() if a.label == BED], ["00:15"])
        self.assertEqual(len(self.alarms()), 6)

    def test_remove_takes_only_its_own(self):
        self.run_cli("add", "every", "30m", "Look away")
        self.run_cli("care")
        self.assertIn("Deleted 6", self.run_cli("care", "--remove")[1])
        self.assertEqual(self.labels(), ["Look away"])

    def test_a_sitting_reminder(self):
        code, _, err = self.run_cli("add", "sitting", "6h", "Stop", "--then", "1h", "--gentle")
        self.assertEqual(code, 0, err)
        a = self.alarms()[0]
        self.assertEqual((a.repeat, a.every_minutes, a.sitting, a.then_minutes, a.gentle), ("every", 360, True, 60, True))
        out = self.run_cli("list")[1]
        self.assertIn("sitting 6 h, +1 h", out)
        self.run_cli("edit", str(a.id), "--then", "off")
        self.assertEqual((self.alarms()[0].then_minutes, self.alarms()[0].sitting), (0, True))
        self.run_cli("edit", str(a.id), "--no-sitting")
        self.assertFalse(self.alarms()[0].sitting)
        self.run_cli("edit", str(a.id), "--daily")
        self.assertEqual((self.alarms()[0].repeat, self.alarms()[0].sitting), ("daily", False))

    def test_a_gentle_clock_time(self):
        code, out, _ = self.run_cli("add", "23:00", "Cream", "--daily", "--gentle")
        self.assertEqual(code, 0)
        self.assertIn("Gentle reminder 1 set", out)
        self.assertIn("Deleted reminder 1", self.run_cli("rm", "1")[1])

    def test_mistakes_get_a_plain_answer(self):
        for argv, words in ((("add", "07:00", "--sitting"), "goes with --every"),
                            (("add", "every", "1h", "x", "--then", "1h"), "for a sitting reminder"),
                            (("add", "25m", "--gentle"), "A timer rings")):
            code, _, err = self.run_cli(*argv)
            self.assertEqual(code, 2, argv)
            self.assertIn(words, err)


class SavedCountsTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        patch = mock.patch.dict(os.environ, {"XDG_RUNTIME_DIR": f"{tmp.name}/run",
                                             "XDG_STATE_HOME": f"{tmp.name}/state"})
        patch.start()
        self.addCleanup(patch.stop)
        self.fx = effects.SystemEffects()

    def disk(self):
        return json.loads(paths.saved_counts_path().read_text())

    def test_a_reboot_keeps_them(self):
        self.fx.save_screen_time({"session": 1.0}, lasting=True)
        paths.screen_time_path().unlink()  # the reboot empties the runtime folder
        self.assertEqual(effects.SystemEffects().load_screen_time(), {"session": 1.0})

    def test_the_disk_is_written_only_now_and_then(self):
        self.fx.save_screen_time({"session": 1.0})
        self.fx.save_screen_time({"session": 2.0})
        self.assertEqual(self.disk(), {"session": 1.0})
        self.assertEqual(self.fx.load_screen_time(), {"session": 2.0})  # memory is current
        with mock.patch.object(effects.time, "time", return_value=time.time() + effects.DISK_EVERY + 1):
            self.fx.save_screen_time({"session": 3.0})
        self.assertEqual(self.disk(), {"session": 3.0})

    def test_a_scheduler_comes_back_whole(self):
        before = ScreenTime()
        before.used, before._armed, before._gentle = {1: 60.0}, {1: 5.0}, {1}
        before.retry, before.marks, before.notes, before.since = {1: 30.0}, {2: NEVER}, {3: 99.0}, 12.0
        after = ScreenTime()
        after.load(json.loads(json.dumps(before.dump())))
        self.assertEqual((after.used, after._gentle, after.retry), ({1: 60.0}, {1}, {1: 30.0}))
        self.assertEqual((after.marks, after.notes, after.since), ({2: NEVER}, {3: 99.0}, 12.0))


if __name__ == "__main__":
    unittest.main()
