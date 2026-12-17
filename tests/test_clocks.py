"""Timers and the stopwatch: the bookkeeping (clocks.py) and how the engine rings and publishes them."""

import json
import tempfile
import unittest
from pathlib import Path

from hencall import clocks as clk
from hencall.clocks import ClockError, Clocks, Stopwatch, Timer, lap_table
from hencall.engine import Engine
from hencall.store import ClockStore

from .test_engine import EngineCase, FakeFx, ts


class TimerModelTests(unittest.TestCase):
    def setUp(self):
        self.c = Clocks()

    def test_a_timer_counts_down_to_its_end(self):
        t = self.c.start(300, 1000.0, "Tea")
        self.assertEqual((t.id, t.state, t.ends_at, t.total), (1, "running", 1300.0, 300.0))
        self.assertEqual(t.seconds_left(1100.0), 200.0)
        self.assertEqual(t.seconds_left(2000.0), 0.0)

    def test_ids_are_never_reused(self):
        a = self.c.start(60, 0.0)
        self.c.remove(a.id)
        self.assertEqual(self.c.start(60, 0.0).id, 2)

    def test_pause_freezes_and_resume_carries_on(self):
        t = self.c.start(300, 1000.0)
        self.assertTrue(self.c.pause(t.id, 1100.0))
        self.assertEqual(t.seconds_left(5000.0), 200.0)  # nothing ran while paused
        self.assertFalse(self.c.pause(t.id, 1200.0))  # already paused
        self.assertTrue(self.c.resume(t.id, 5000.0))
        self.assertEqual(t.ends_at, 5200.0)
        self.assertFalse(self.c.resume(t.id, 5001.0))  # already running

    def test_add_and_take_time(self):
        t = self.c.start(300, 1000.0)
        self.c.add_time(t.id, 60, 1100.0)
        self.assertEqual((t.ends_at, t.total), (1360.0, 360.0))
        self.c.add_time(t.id, -100, 1100.0)
        self.assertEqual(t.ends_at, 1260.0)
        self.c.add_time(t.id, -10_000, 1100.0)  # never below one second: delete a timer to stop it
        self.assertEqual(t.seconds_left(1100.0), 1.0)

    def test_add_time_while_paused(self):
        t = self.c.start(300, 0.0)
        self.c.pause(t.id, 100.0)
        self.c.add_time(t.id, 30, 999.0)
        self.assertEqual(t.left, 230.0)
        self.assertEqual(t.state, "paused")

    def test_too_much_time_is_refused_and_changes_nothing(self):
        t = self.c.start(clk.MAX_SPAN - 5, 0.0)
        with self.assertRaises(ClockError):
            self.c.add_time(t.id, 600, 0.0)
        self.assertEqual(t.ends_at, clk.MAX_SPAN - 5)

    def test_restart_gives_a_full_run_again(self):
        t = self.c.start(300, 0.0, cycles=3)
        self.c.pause(t.id, 100.0)
        t.run = 2
        self.c.restart(t.id, 500.0)
        self.assertEqual((t.state, t.run, t.ends_at, t.total), ("running", 1, 800.0, 300.0))

    def test_rename_and_unknown_ids(self):
        t = self.c.start(60, 0.0)
        self.c.rename(t.id, "  Pasta  ")
        self.assertEqual(t.label, "Pasta")
        with self.assertRaisesRegex(ClockError, "no timer 9"):
            self.c.pause(9, 0.0)
        with self.assertRaises(ClockError):
            self.c.remove(9)

    def test_limits(self):
        with self.assertRaises(ClockError):
            self.c.start(0, 0.0)
        with self.assertRaises(ClockError):
            self.c.start(clk.MAX_SPAN + 1, 0.0)
        with self.assertRaises(ClockError):
            self.c.start(60, 0.0, cycles=100)
        for _ in range(clk.MAX_TIMERS):
            self.c.start(60, 0.0)
        with self.assertRaisesRegex(ClockError, "30 timers"):
            self.c.start(60, 0.0)

    def test_due_lists_only_running_timers_that_ended(self):
        a, b, c = self.c.start(60, 0.0), self.c.start(30, 0.0), self.c.start(10, 0.0)
        self.c.pause(c.id, 1.0)
        self.assertEqual([t.id for t in self.c.due(60.0)], [b.id, a.id])  # earliest end first
        self.assertEqual(self.c.next_end(), 30.0)
        self.assertEqual([t.id for t in self.c.due(20.0)], [])

    def test_title_falls_back_to_the_length(self):
        self.assertEqual(self.c.start(1500, 0.0).title(), "Timer 25 min")
        self.assertEqual(self.c.start(90, 0.0, "Eggs").title(), "Eggs")

    def test_finishing_the_last_run_removes_the_timer(self):
        t = self.c.start(60, 0.0)
        snap, final = self.c.finish(t, 60.0)
        self.assertTrue(final)
        self.assertEqual(snap.id, t.id)
        self.assertEqual(self.c.timers, [])

    def test_cycles_carry_straight_on_without_drifting(self):
        t = self.c.start(60, 0.0, cycles=3)
        snap, final = self.c.finish(t, 61.5)  # a little late
        self.assertFalse(final)
        self.assertEqual((snap.run, t.run, t.ends_at), (1, 2, 120.0))  # counted from where run 1 ended
        _, final = self.c.finish(t, 120.0)
        self.assertFalse(final)
        _, final = self.c.finish(t, 180.0)
        self.assertTrue(final)
        self.assertEqual(self.c.timers, [])

    def test_a_cycle_that_slept_through_whole_runs_restarts_from_now(self):
        t = self.c.start(60, 0.0, cycles=0)
        self.c.finish(t, 1000.0)
        self.assertEqual(t.ends_at, 1060.0)

    def test_no_end_cycles_never_finish(self):
        t = self.c.start(60, 0.0, cycles=0)
        for n in range(1, 6):
            _, final = self.c.finish(t, 60.0 * n)
            self.assertFalse(final)
        self.assertEqual(t.run, 6)

    def test_revive_brings_an_ended_timer_back_for_a_while(self):
        t = self.c.start(60, 0.0, "Tea")
        snap, _ = self.c.finish(t, 60.0)
        back = self.c.revive(snap, 120, 70.0)
        self.assertEqual((back.id, back.label, back.state, back.ends_at, back.total), (t.id, "Tea", "running", 190.0, 120.0))
        self.assertEqual(self.c.start(5, 0.0).id, t.id + 1)  # its id is still its own

    def test_views_carry_what_a_front_end_needs(self):
        t = self.c.start(200, 0.0, "Tea")
        v = self.c.timer_views(50.0)[0]
        self.assertEqual((v["left"], v["progress"], v["title"], v["ring_id"]), (150.0, 0.25, "Tea", clk.TIMER_RING_BASE + t.id))
        self.c.pause(t.id, 50.0)
        self.assertEqual(self.c.timer_views(9999.0)[0]["left"], 150.0)

    def test_views_come_soonest_first(self):
        a, b = self.c.start(600, 0.0), self.c.start(60, 0.0)
        self.assertEqual([v["id"] for v in self.c.timer_views(0.0)], [b.id, a.id])

    def test_survives_saving_and_loading(self):
        self.c.start(60, 5.0, "A", cycles=2, sound=False)
        t = self.c.start(90, 5.0, "B")
        self.c.pause(t.id, 8.0)
        self.c.sw_start(10.0)
        self.c.sw_lap(12.0)
        again = Clocks.from_dict(json.loads(json.dumps(self.c.to_dict())))
        self.assertEqual(again.to_dict(), self.c.to_dict())

    def test_a_broken_record_is_skipped_not_fatal(self):
        data = self.c.to_dict()
        data["timers"] = [{"id": 1, "duration": 60, "ends_at": 5}, {"id": 2, "duration": "x"}, "junk",
                          {"id": 3, "duration": 60, "state": "flying"}]
        data["next_id"] = 1
        again = Clocks.from_dict(data)
        self.assertEqual([t.id for t in again.timers], [1])
        self.assertEqual(again.next_id, 2)

    def test_empty_or_odd_files_load(self):
        self.assertEqual(Clocks.from_dict(None).timers, [])
        self.assertEqual(Clocks.from_dict({"timers": "x", "stopwatch": 5, "history": 3, "presets": "q"}).timers, [])


class StopwatchModelTests(unittest.TestCase):
    def setUp(self):
        self.c = Clocks()

    def test_runs_pauses_and_resumes(self):
        self.assertTrue(self.c.sw_start(100.0))
        self.assertFalse(self.c.sw_start(101.0))  # already running
        self.assertEqual(self.c.stopwatch.elapsed(112.5), 12.5)
        self.assertTrue(self.c.sw_pause(110.0))
        self.assertEqual(self.c.stopwatch.elapsed(999.0), 10.0)
        self.assertFalse(self.c.sw_pause(111.0))
        self.assertTrue(self.c.sw_start(200.0))  # resume
        self.assertEqual(self.c.stopwatch.elapsed(205.0), 15.0)

    def test_laps_have_a_split_and_a_total(self):
        self.c.sw_start(0.0)
        self.c.sw_lap(10.0)
        self.c.sw_lap(25.0)
        row = self.c.sw_lap(30.0)
        self.assertEqual((row["n"], row["split"], row["total"]), (3, 5.0, 30.0))
        self.assertEqual([r["split"] for r in lap_table(self.c.stopwatch.laps)], [10.0, 15.0, 5.0])

    def test_laps_across_a_pause_do_not_count_the_pause(self):
        self.c.sw_start(0.0)
        self.c.sw_lap(10.0)
        self.c.sw_pause(20.0)
        self.c.sw_start(1000.0)
        row = self.c.sw_lap(1005.0)
        self.assertEqual((row["split"], row["total"]), (15.0, 25.0))

    def test_best_and_worst_are_marked_from_two_laps_on(self):
        self.assertFalse(any(r["best"] or r["worst"] for r in lap_table([10.0])))
        rows = lap_table([10.0, 25.0, 30.0])
        self.assertEqual([(r["best"], r["worst"]) for r in rows], [(False, False), (False, True), (True, False)])
        same = lap_table([10.0, 20.0, 30.0])
        self.assertFalse(any(r["best"] or r["worst"] for r in same))  # all equal: no winner

    def test_lap_needs_a_running_stopwatch(self):
        with self.assertRaisesRegex(ClockError, "not running"):
            self.c.sw_lap(0.0)
        self.c.sw_start(0.0)
        self.c.sw_pause(5.0)
        with self.assertRaises(ClockError):
            self.c.sw_lap(6.0)

    def test_two_presses_in_the_same_instant_keep_laps_in_order(self):
        self.c.sw_start(0.0)
        self.c.sw_lap(10.0)
        row = self.c.sw_lap(9.0)  # a client stamp that is a hair early
        self.assertEqual((row["split"], row["total"]), (0.0, 10.0))

    def test_lap_limit(self):
        self.c.sw_start(0.0)
        for i in range(clk.MAX_LAPS):
            self.c.sw_lap(float(i))
        with self.assertRaisesRegex(ClockError, "999 laps"):
            self.c.sw_lap(5000.0)

    def test_reset_keeps_a_history_of_what_ran(self):
        self.c.sw_start(100.0)
        self.c.sw_lap(110.0)
        self.assertTrue(self.c.sw_reset(130.0))
        self.assertEqual(self.c.stopwatch.state, "idle")
        h = self.c.history_views()
        self.assertEqual((h[0]["elapsed"], len(h[0]["laps"]), h[0]["began"], h[0]["ended"]), (30.0, 1, 100.0, 130.0))
        self.assertFalse(self.c.sw_reset(131.0))  # nothing left to clear

    def test_reset_of_a_paused_stopwatch_and_of_a_blip(self):
        self.c.sw_start(0.0)
        self.c.sw_pause(20.0)
        self.c.sw_reset(500.0)
        self.assertEqual(self.c.history[0]["elapsed"], 20.0)
        self.c.sw_start(600.0)
        self.c.sw_reset(600.4)  # under a second: not worth keeping
        self.assertEqual(len(self.c.history), 1)

    def test_start_after_reset_begins_at_zero(self):
        self.c.sw_start(0.0)
        self.c.sw_lap(5.0)
        self.c.sw_reset(9.0)
        self.c.sw_start(50.0)
        view = self.c.stopwatch_view(52.0)
        self.assertEqual((view["elapsed"], view["laps"], view["began"]), (2.0, [], 50.0))

    def test_history_keeps_the_latest_ten(self):
        for i in range(12):
            self.c.sw_start(i * 100.0)
            self.c.sw_reset(i * 100.0 + 5 + i)
        self.assertEqual(len(self.c.history), clk.MAX_HISTORY)
        self.assertEqual(self.c.history[0]["elapsed"], 16.0)  # newest first
        self.assertEqual(self.c.clear_history(), 10)
        self.assertEqual(self.c.history, [])

    def test_view_for_the_panel(self):
        self.c.sw_start(0.0)
        self.c.sw_lap(10.0)
        self.c.sw_lap(30.0)
        v = self.c.stopwatch_view(35.0)
        self.assertEqual((v["state"], v["elapsed"], v["lap_start"], v["average"]), ("running", 35.0, 30.0, 15.0))
        idle = Clocks().stopwatch_view(1.0)
        self.assertEqual((idle["state"], idle["elapsed"], idle["average"], idle["laps"]), ("idle", 0.0, None, []))

    def test_a_loaded_idle_stopwatch_is_clean_and_laps_stay_ordered(self):
        sw = Stopwatch.from_dict({"state": "idle", "base": 50, "laps": [1, 2]})
        self.assertEqual((sw.base, sw.laps), (0.0, []))
        sw = Stopwatch.from_dict({"state": "paused", "base": 50, "laps": [5, "x", 3, 9]})
        self.assertEqual(sw.laps, [5.0, 9.0])
        self.assertEqual(Stopwatch.from_dict({"state": "bogus"}).state, "idle")


class PresetTests(unittest.TestCase):
    def test_the_old_quick_timers_are_the_first_presets(self):
        self.assertEqual([p["seconds"] for p in Clocks().presets], [300, 600, 1500, 3600])

    def test_add_and_remove(self):
        c = Clocks()
        p = c.add_preset(240, "Tea")
        self.assertEqual(p, {"label": "Tea", "seconds": 240, "cycles": 1})
        with self.assertRaisesRegex(ClockError, "already"):
            c.add_preset(240, "Tea")
        self.assertEqual(c.remove_preset(5)["label"], "Tea")  # numbered from 1, in the order listed
        with self.assertRaises(ClockError):
            c.remove_preset(0)
        with self.assertRaises(ClockError):
            c.remove_preset(99)

    def test_limits(self):
        c = Clocks()
        with self.assertRaises(ClockError):
            c.add_preset(0)
        with self.assertRaises(ClockError):
            c.add_preset(60, cycles=500)
        for n in range(clk.MAX_PRESETS - len(c.presets)):
            c.add_preset(7 + n)
        with self.assertRaisesRegex(ClockError, "12 presets"):
            c.add_preset(9999)


class EngineTimerTests(EngineCase):
    def start(self, seconds=60, label="Tea", **kw):
        return self.engine.timer_start(seconds, label, **kw)

    def test_a_timer_rings_at_its_end_like_an_alarm(self):
        t = self.start(60)
        self.at(7, 6, 0, 59)
        self.assertIsNone(self.engine.ring)
        self.at(7, 6, 1, 0)
        self.assertIsNotNone(self.engine.ring)
        self.assertEqual(self.fx.count("sound_start"), 1)
        self.assertEqual(self.fx.count("wake_screen"), 1)
        title, body = self.fx.last("notify")[1]
        self.assertEqual((title, body), ("Tea", "Timer finished"))
        item = self.fx.published["ringing"]["items"][0]
        self.assertEqual((item["kind"], item["id"], item["duration"], item["snooze_minutes"]),
                         ("timer", clk.TIMER_RING_BASE + t["id"], 60, 1))
        self.assertEqual(self.fx.published["timers"], [])  # it has ended: gone from the list

    def test_the_ring_can_be_stopped_and_nothing_is_left_behind(self):
        self.start(60)
        self.at(7, 6, 1, 0)
        self.assertTrue(self.engine.stop())
        self.assertIsNone(self.engine.ring)
        self.assertEqual(self.engine.clocks.timers, [])
        self.at(7, 6, 5, 0)
        self.assertEqual(self.fx.count("sound_start"), 1)

    def test_an_unanswered_timer_is_reported_as_finished_not_as_a_missed_alarm(self):
        self.start(60)
        self.at(7, 6, 1, 0)
        self.at(7, 6, 1, 20)
        self.assertIsNone(self.engine.ring)
        self.assertEqual(self.fx.last("notify_missed")[1][0], "Timer finished")

    def test_pause_stops_the_clock_and_resume_moves_the_end(self):
        t = self.start(60)
        self.at(7, 6, 0, 30)
        self.engine.timer_act("pause", [t["id"]])
        self.at(7, 6, 5, 0)  # long after the original end
        self.assertIsNone(self.engine.ring)
        self.engine.timer_act("resume", [t["id"]])
        self.at(7, 6, 5, 29)
        self.assertIsNone(self.engine.ring)
        self.at(7, 6, 5, 30)
        self.assertIsNotNone(self.engine.ring)

    def test_snooze_on_a_finished_timer_runs_it_again_in_the_timers_list(self):
        t = self.start(60)
        self.at(7, 6, 1, 0)
        self.assertTrue(self.engine.snooze())
        self.assertIsNone(self.engine.ring)
        shown = self.fx.published["timers"]
        self.assertEqual([(v["id"], v["state"], v["left"], v["label"]) for v in shown], [(t["id"], "running", 60.0, "Tea")])
        self.assertEqual(self.fx.published["next"]["kind"], "timer")
        self.at(7, 6, 1, 59)
        self.assertIsNone(self.engine.ring)
        self.at(7, 6, 2, 0)
        self.assertIsNotNone(self.engine.ring)

    def test_the_extra_time_follows_the_setting_or_the_press(self):
        with self.store.transaction():
            self.store.settings["timer_extra_minutes"] = 3
        self.engine.reload()
        self.start(60)
        self.at(7, 6, 1, 0)
        self.assertEqual(self.fx.published["ringing"]["items"][0]["snooze_minutes"], 3)
        self.assertEqual(self.fx.last("notify")[2]["snooze_label"], "+3 min")
        self.engine.snooze(10)
        self.assertEqual(self.fx.published["timers"][0]["left"], 600.0)

    def test_on_timeout_snooze_also_gives_a_timer_more_time(self):
        with self.store.transaction():
            self.store.settings["on_timeout"] = "snooze"
        self.engine.reload()
        self.start(60)
        self.at(7, 6, 1, 0)
        self.at(7, 6, 1, 20)
        self.assertIsNone(self.engine.ring)
        self.assertEqual(len(self.engine.clocks.timers), 1)
        self.assertEqual(self.fx.count("notify_missed"), 0)

    def test_cycles_ring_each_time_and_the_timer_keeps_going_until_the_last(self):
        t = self.start(60, cycles=2)
        self.at(7, 6, 1, 0)
        self.assertEqual(self.fx.count("sound_start"), 1)
        self.assertEqual([(v["run"], v["state"]) for v in self.fx.published["timers"]], [(2, "running")])
        self.engine.stop()
        self.assertEqual(len(self.engine.clocks.timers), 1)  # stopping the ring does not end the series
        self.at(7, 6, 2, 0)
        self.assertEqual(self.fx.count("sound_start"), 2)
        self.assertEqual(self.engine.clocks.timers, [])
        self.assertEqual(self.fx.published["ringing"]["items"][0]["id"], clk.TIMER_RING_BASE + t["id"])

    def test_snooze_on_a_cycle_ring_adds_time_to_the_run_in_progress(self):
        self.start(60, cycles=0)
        self.at(7, 6, 1, 0)
        self.engine.snooze(2)
        self.assertEqual(self.fx.published["timers"][0]["left"], 180.0)  # the next run (60 s) plus 2 minutes

    def test_deleting_a_repeating_timer_while_its_ring_is_up_is_not_undone_by_snooze(self):
        t = self.start(60, cycles=0)
        self.at(7, 6, 1, 0)
        self.engine.timer_act("rm", [t["id"]])
        self.engine.snooze()
        self.assertEqual(self.engine.clocks.timers, [])

    def test_a_timer_that_ended_while_the_pc_slept_does_not_ring(self):
        self.start(60)
        self.now = ts(7, 8, 0)  # two hours later; grace is 10 minutes
        self.engine.tick()
        self.assertIsNone(self.engine.ring)
        self.assertEqual(self.fx.count("sound_start"), 0)
        title, body = self.fx.last("notify_missed")[1]
        self.assertEqual(title, "Timer finished")
        self.assertIn("ago", body)
        self.assertEqual(self.engine.clocks.timers, [])

    def test_a_timer_a_little_late_still_rings(self):
        self.start(60)
        self.now = ts(7, 6, 5, 0)  # four minutes late: within the grace time
        self.engine.tick()
        self.assertIsNotNone(self.engine.ring)

    def test_timers_survive_a_restart_of_the_service(self):
        self.start(600, "Roast")
        paused = self.start(900, "Rice")
        self.at(7, 6, 1, 0)
        self.engine.timer_act("pause", [paused["id"]])
        again = Engine(self.store, FakeFx(), clock=lambda: self.now)
        shown = {t.label: (t.state, round(t.seconds_left(self.now))) for t in again.clocks.timers}
        self.assertEqual(shown, {"Roast": ("running", 540), "Rice": ("paused", 840)})

    def test_a_timer_that_ended_during_a_restart_rings_when_the_service_is_back(self):
        self.start(60, "Tea")
        self.now = ts(7, 6, 3, 0)
        fx = FakeFx()
        again = Engine(self.store, fx, clock=lambda: self.now)
        again.tick()
        self.assertIsNotNone(again.ring)
        self.assertEqual(fx.count("sound_start"), 1)

    def test_a_broken_clocks_file_is_set_aside_and_the_service_starts(self):
        path = self.store.alarms_path.with_name("clocks.json")
        path.write_text("{ nope")
        fx = FakeFx()
        engine = Engine(self.store, fx, clock=lambda: self.now)
        self.assertEqual(engine.clocks.timers, [])
        self.assertTrue(path.with_name("clocks.json.broken").exists())
        engine.timer_start(60, "x")  # and a new one can be saved
        self.assertTrue(json.loads(path.read_text())["timers"])

    def test_timers_and_alarms_ring_together_on_one_screen(self):
        self.add(time="06:01")
        self.start(60, "Tea")
        self.at(7, 6, 1, 0)
        kinds = sorted(i["kind"] for i in self.fx.published["ringing"]["items"])
        self.assertEqual(kinds, ["alarm", "timer"])
        self.assertTrue(self.fx.published["ringing"]["many"])

    def test_a_timer_without_a_popup_still_rings_by_sound_and_notification(self):
        self.start(60, popup=False, dim=False)
        self.at(7, 6, 1, 0)
        ring = self.fx.published["ringing"]
        self.assertFalse(ring["popup"] or ring["dim"])
        self.assertEqual(self.fx.count("sound_start"), 1)
        self.assertTrue(self.fx.last("notify")[2]["actions"])  # Stop / +N min on the notification

    def test_new_timers_take_the_defaults_from_the_settings(self):
        with self.store.transaction():
            self.store.settings["defaults"]["sound"] = False
        self.engine.reload()
        quiet = self.start(60)
        loud = self.start(60, sound=True)
        shown = {v["id"]: v["sound"] for v in self.fx.published["timers"]}
        self.assertEqual((shown[quiet["id"]], shown[loud["id"]]), (False, True))

    def test_the_bar_hears_about_the_soonest_running_timer(self):
        self.start(600, "Long")
        self.start(120, "Short")
        nxt = self.fx.published["next"]
        self.assertEqual((nxt["kind"], nxt["title"], nxt["at"]), ("timer", "Short", self.now + 120))
        self.assertLessEqual(self.engine.next_wakeup(), 120.0)

    def test_a_paused_timer_is_not_next_and_does_not_wake_the_service(self):
        t = self.start(60)
        self.engine.timer_act("pause", [t["id"]])
        self.assertIsNone(self.fx.published["next"])
        self.assertEqual(self.engine.next_wakeup(), 20.0)

    def test_the_service_sleeps_no_longer_than_the_end_of_a_timer(self):
        self.start(7)
        self.assertAlmostEqual(self.engine.next_wakeup(), 7.0, places=3)

    def test_an_alarm_that_is_sooner_than_a_timer_stays_the_next_thing(self):
        self.add(time="06:00:30", repeat="once", dates=["2026-12-07"])
        self.start(600)
        self.assertEqual(self.fx.published["next"]["kind"], "alarm")

    def test_acting_on_all_timers(self):
        a, b = self.start(60), self.start(90)
        self.assertEqual(self.engine.timer_act("pause"), [a["id"], b["id"]])
        self.assertEqual(self.engine.timer_act("pause"), [])  # none left that run
        self.assertEqual(self.engine.timer_act("resume", [a["id"]]), [a["id"]])
        self.assertEqual(self.engine.timer_act("rm"), [a["id"], b["id"]])
        self.assertEqual(self.engine.clocks.timers, [])

    def test_unknown_ids_and_missing_arguments_are_errors_that_change_nothing(self):
        a = self.start(60)
        with self.assertRaisesRegex(clk.ClockError, "no timer 9"):
            self.engine.timer_act("pause", [a["id"], 9])
        self.assertEqual(self.engine.clocks.timers[0].state, "running")
        with self.assertRaisesRegex(clk.ClockError, "Say which"):
            self.engine.timer_act("add")
        with self.assertRaises(clk.ClockError):
            self.engine.timer_act("explode", [a["id"]])

    def test_every_change_is_saved_at_once(self):
        path = self.store.alarms_path.with_name("clocks.json")
        t = self.start(60, "Tea")
        self.assertEqual(json.loads(path.read_text())["timers"][0]["label"], "Tea")
        self.engine.timer_act("rename", [t["id"]], label="Pasta")
        self.assertEqual(json.loads(path.read_text())["timers"][0]["label"], "Pasta")
        self.engine.timer_act("rm", [t["id"]])
        self.assertEqual(json.loads(path.read_text())["timers"], [])

    def test_add_time_through_the_engine(self):
        t = self.start(60)
        self.engine.timer_act("add", [t["id"]], seconds=300)
        self.assertEqual(self.fx.published["timers"][0]["left"], 360.0)
        self.engine.timer_act("add", [t["id"]], seconds=-60)
        self.assertEqual(self.fx.published["timers"][0]["left"], 300.0)

    def test_published_timers_are_complete(self):
        t = self.start(120, "Tea")
        self.now += 30
        v = self.engine.snapshot()["timers"][0]  # a front end works the same out from `ends_at`; the file is only rewritten on change
        self.assertEqual((v["left"], v["progress"], v["state"], v["duration"], v["cycles"]), (90.0, 0.25, "running", 120, 1))
        self.assertEqual(v["ends_at"], self.now + 90)
        self.assertEqual(v["ring_id"], clk.TIMER_RING_BASE + t["id"])

    def test_the_alarm_files_stay_untouched_by_timers(self):
        before = self.store.alarms_path.exists()
        self.start(60)
        self.assertEqual(self.store.alarms_path.exists(), before)
        self.assertEqual(self.store.alarms, [])


class EngineStopwatchTests(EngineCase):
    def test_start_lap_pause_reset(self):
        e = self.engine
        self.assertTrue(e.stopwatch_act("start")["changed"])
        self.now += 10
        lap = e.stopwatch_act("lap")["lap"]
        self.assertEqual((lap["n"], lap["split"]), (1, 10.0))
        self.now += 5
        self.assertTrue(e.stopwatch_act("pause")["changed"])
        view = self.fx.published["stopwatch"]
        self.assertEqual((view["state"], view["elapsed"]), ("paused", 15.0))
        self.now += 100
        e.stopwatch_act("resume")
        self.now += 5
        self.assertEqual(e.stopwatch_act("reset")["changed"], True)
        self.assertEqual(self.fx.published["stopwatch"]["state"], "idle")
        self.assertEqual(self.fx.published["stopwatch_history"][0]["elapsed"], 20.0)

    def test_toggle_starts_then_pauses_then_resumes(self):
        e = self.engine
        e.stopwatch_act("toggle")
        self.assertEqual(self.fx.published["stopwatch"]["state"], "running")
        self.now += 3
        e.stopwatch_act("toggle")
        self.assertEqual(self.fx.published["stopwatch"]["state"], "paused")
        e.stopwatch_act("toggle")
        self.assertEqual(self.fx.published["stopwatch"]["state"], "running")

    def test_pressing_start_twice_or_resume_when_not_paused(self):
        e = self.engine
        e.stopwatch_act("start")
        self.assertFalse(e.stopwatch_act("start")["changed"])
        with self.assertRaisesRegex(clk.ClockError, "not paused"):
            e.stopwatch_act("resume")

    def test_a_lap_is_stamped_with_the_moment_of_the_press_not_of_the_command(self):
        e = self.engine
        e.stopwatch_act("start")
        self.now += 10.0
        lap = e.stopwatch_act("lap", at=self.now - 0.08)["lap"]  # the button was pressed 80 ms before we heard of it
        self.assertAlmostEqual(lap["total"], 9.92, places=3)

    def test_a_press_time_that_cannot_be_right_is_ignored(self):
        e = self.engine
        e.stopwatch_act("start")
        self.now += 10.0
        for bad in (self.now + 60, self.now - 3600, "soon", None):
            fresh = Engine(self.store, FakeFx(), clock=lambda: self.now)
            self.assertEqual(fresh._moment(bad), self.now, bad)

    def test_unknown_action_and_lap_when_stopped(self):
        with self.assertRaises(clk.ClockError):
            self.engine.stopwatch_act("lap")
        with self.assertRaises(clk.ClockError):
            self.engine.stopwatch_act("dance")

    def test_it_keeps_running_across_a_restart_of_the_service(self):
        e = self.engine
        e.stopwatch_act("start")
        self.now += 30
        e.stopwatch_act("lap")
        self.now += 3600  # the service is down for an hour; the stopwatch still counts
        again = Engine(self.store, FakeFx(), clock=lambda: self.now)
        view = again.clocks.stopwatch_view(self.now)
        self.assertEqual((view["state"], view["elapsed"], len(view["laps"])), ("running", 3630.0, 1))

    def test_clearing_the_history(self):
        e = self.engine
        e.stopwatch_act("start")
        self.now += 5
        e.stopwatch_act("reset")
        self.assertTrue(e.stopwatch_act("clear_history")["changed"])
        self.assertFalse(e.stopwatch_act("clear_history")["changed"])
        self.assertEqual(self.fx.published["stopwatch_history"], [])

    def test_a_running_stopwatch_does_not_wake_the_service(self):
        self.engine.stopwatch_act("start")
        self.assertEqual(self.engine.next_wakeup(), 20.0)
        self.assertIsNone(self.fx.published["next"])


class EnginePresetTests(EngineCase):
    def test_presets_are_published_and_saved(self):
        self.engine.preset_add(240, "Tea")
        self.assertEqual(self.fx.published["presets"][-1], {"label": "Tea", "seconds": 240, "cycles": 1})
        again = Engine(self.store, FakeFx(), clock=lambda: self.now)
        self.assertEqual(again.clocks.presets[-1]["label"], "Tea")
        self.engine.preset_remove(5)
        self.assertEqual(len(self.fx.published["presets"]), 4)


class ClockStoreTests(unittest.TestCase):
    def test_round_trip_and_missing_file(self):
        with tempfile.TemporaryDirectory() as d:
            s = ClockStore(Path(d) / "sub" / "clocks.json")
            self.assertEqual(s.load().timers, [])
            c = Clocks()
            c.start(60, 5.0, "x")
            s.save(c)
            self.assertEqual(s.load().to_dict(), c.to_dict())
            self.assertEqual(oct((Path(d) / "sub" / "clocks.json").stat().st_mode & 0o777), "0o600")


if __name__ == "__main__":
    unittest.main()
