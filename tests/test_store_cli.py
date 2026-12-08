import contextlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from hencall import cli
from hencall.model import Alarm
from hencall.store import DEFAULT_SETTINGS, Store, normalize_settings


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        base = Path(self.tmp.name)
        self.args = (base / "alarms.json", base / "settings.json", base / ".lock")

    def test_roundtrip_and_ids_never_reused(self):
        s = Store(*self.args)
        with s.transaction():
            a = s.add(Alarm(id=0, time="06:30", label="One", repeat="daily"))
            b = s.add(Alarm(id=0, time="07:00", label="Two", repeat="daily"))
        self.assertEqual((a.id, b.id), (1, 2))
        with s.transaction():
            s.remove(2)
        again = Store(*self.args)
        self.assertEqual([x.label for x in again.alarms], ["One"])
        with again.transaction():
            c = again.add(Alarm(id=0, time="08:00", repeat="daily"))
        self.assertEqual(c.id, 3)

    def test_failed_transaction_saves_nothing(self):
        s = Store(*self.args)
        with self.assertRaises(RuntimeError):
            with s.transaction():
                s.add(Alarm(id=0, time="06:30", repeat="daily"))
                raise RuntimeError("boom")
        self.assertEqual(Store(*self.args).alarms, [])

    def test_a_broken_record_does_not_hide_the_others(self):
        path = self.args[0]
        path.write_text(json.dumps({"alarms": [
            {"id": 1, "time": "06:30", "repeat": "daily"},
            {"id": 2, "time": "nonsense"},
            {"id": 3, "time": "07:00", "repeat": "daily", "unknown_key": 1},
        ]}))
        self.assertEqual([a.id for a in Store(*self.args).alarms], [1, 3])

    def test_invalid_json_is_reported(self):
        self.args[0].write_text("{not json")
        with self.assertRaises(ValueError):
            Store(*self.args)

    def test_files_are_private(self):
        s = Store(*self.args)
        with s.transaction():
            s.add(Alarm(id=0, time="06:30", repeat="daily"))
        self.assertEqual(self.args[0].stat().st_mode & 0o777, 0o600)

    def test_change_detection(self):
        s = Store(*self.args)
        self.assertFalse(s.changed_on_disk())
        with s.transaction():
            s.add(Alarm(id=0, time="06:30", repeat="daily"))
        self.assertFalse(s.changed_on_disk())  # our own write
        other = Store(*self.args)
        with other.transaction():
            other.add(Alarm(id=0, time="07:30", repeat="daily"))
        self.assertTrue(s.changed_on_disk())

    def test_settings_are_clamped_and_cleaned(self):
        out = normalize_settings({"ring_seconds": 99999, "dim_level": 5, "volume": -1,
                                  "on_timeout": "explode", "sound_enabled": 0, "junk": 1,
                                  "defaults": {"dim": False, "nope": True}, "snooze_minutes": "abc"})
        self.assertEqual(out["ring_seconds"], 600)
        self.assertEqual(out["dim_level"], 0.95)
        self.assertEqual(out["volume"], 0.0)
        self.assertEqual(out["on_timeout"], "dismiss")
        self.assertIs(out["sound_enabled"], False)
        self.assertEqual(out["snooze_minutes"], DEFAULT_SETTINGS["snooze_minutes"])
        self.assertNotIn("junk", out)
        self.assertIs(out["countdown"], True)  # on unless someone turns it off
        self.assertIs(normalize_settings({"countdown": 0})["countdown"], False)
        self.assertEqual(out["hold_fullscreen"], 30)  # reminders wait for a full-screen window, up to half an hour
        self.assertEqual(normalize_settings({"hold_fullscreen": 9999})["hold_fullscreen"], 180)
        self.assertEqual(out["glass"], "clear")
        self.assertEqual(normalize_settings({"glass": "solid"})["glass"], "solid")
        self.assertEqual(normalize_settings({"glass": "frosty"})["glass"], "clear")
        self.assertEqual(out["defaults"], {"sound": True, "notify": True, "popup": True, "dim": False})


class CliCase(unittest.TestCase):
    """Runs the command against throwaway folders, with no service."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.saved = {k: os.environ.get(k) for k in ("XDG_CONFIG_HOME", "XDG_RUNTIME_DIR")}
        os.environ["XDG_CONFIG_HOME"] = str(Path(self.tmp.name) / "config")
        os.environ["XDG_RUNTIME_DIR"] = str(Path(self.tmp.name) / "run")  # no daemon here
        self.addCleanup(self._restore)

    def _restore(self):
        for k, v in self.saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    def run_cli(self, *argv, entry=cli.main):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = entry(list(argv))
        return code, out.getvalue(), err.getvalue()

    def alarms(self):
        return Store().alarms


class CliTests(CliCase):
    def test_add_once_repeat_kinds(self):
        self.assertEqual(self.run_cli("add", "06:30", "Wake", "up")[0], 0)
        self.run_cli("add", "07:00", "--daily")
        self.run_cli("add", "07:30", "--weekdays")
        self.run_cli("add", "08:00", "--days", "mon,wed")
        self.run_cli("add", "09:00", "--monthly", "15")
        self.run_cli("add", "10:00", "--date", "2099-01-01,2099-02-01")
        a = self.alarms()
        self.assertEqual([x.repeat for x in a], ["once", "daily", "weekly", "weekly", "monthly", "dates"])
        self.assertEqual(a[0].label, "Wake up")
        self.assertEqual(a[2].days, [0, 1, 2, 3, 4])
        self.assertEqual(a[3].days, [0, 2])
        self.assertEqual(a[4].month_day, 15)
        self.assertEqual(a[5].dates, ["2099-01-01", "2099-02-01"])

    def test_timer(self):
        code, out, _ = self.run_cli("add", "25m", "Tea")
        self.assertEqual(code, 0)
        a = self.alarms()[0]
        self.assertTrue(a.timer)
        self.assertEqual(a.label, "Tea")
        self.assertIn("Timer 1 set", out)
        self.run_cli("add", "90s")
        self.assertEqual(self.alarms()[1].label, "Timer 1m30s")

    def test_timer_cannot_repeat(self):
        code, _, err = self.run_cli("add", "25m", "--daily")
        self.assertEqual(code, 2)
        self.assertIn("rings once", err)

    def test_alarm_shortcut(self):
        self.assertEqual(self.run_cli("6:30", "Gym", "--weekdays", entry=cli.alarm_main)[0], 0)
        self.assertEqual(self.alarms()[0].label, "Gym")
        code, out, _ = self.run_cli("list", entry=cli.alarm_main)
        self.assertIn("Gym", out)
        self.assertIn("Weekdays", out)

    def test_new_alarms_use_the_default_toggles(self):
        self.run_cli("settings", "defaults.dim", "off")
        self.run_cli("add", "06:30", "--daily")
        self.assertFalse(self.alarms()[0].dim)
        self.assertTrue(self.alarms()[0].sound)

    def test_toggles_and_snooze_flags(self):
        self.run_cli("add", "06:30", "--daily", "--no-sound", "--no-notify", "--no-popup", "--no-dim",
                     "--snooze", "9", "--sound-file", "/tmp/x.wav")
        a = self.alarms()[0]
        self.assertEqual((a.sound, a.notify, a.popup, a.dim), (False, False, False, False))
        self.assertEqual((a.snooze_minutes, a.sound_file), (9, "/tmp/x.wav"))

    def test_edit_changes_only_what_is_named(self):
        self.run_cli("add", "06:30", "Wake", "--days", "mon,tue")
        self.run_cli("edit", "1", "--time", "7am", "--no-sound")
        a = self.alarms()[0]
        self.assertEqual((a.time, a.label, a.days, a.sound), ("07:00", "Wake", [0, 1], False))
        self.run_cli("edit", "1", "--daily", "--label", "Rise")
        a = self.alarms()[0]
        self.assertEqual((a.repeat, a.label, a.days), ("daily", "Rise", []))

    def test_on_off_rm(self):
        self.run_cli("add", "06:30", "--daily")
        self.run_cli("off", "1")
        self.assertFalse(self.alarms()[0].enabled)
        self.run_cli("on", "1")
        self.assertTrue(self.alarms()[0].enabled)
        self.assertEqual(self.run_cli("rm", "1")[0], 0)
        self.assertEqual(self.alarms(), [])
        code, _, err = self.run_cli("rm", "1")
        self.assertEqual(code, 2)
        self.assertIn("no alarm 1", err)

    def test_friendly_errors(self):
        for argv, text in ((("add", "banana"), "not a time"),
                           (("add", "06:30", "--daily", "--days", "mon"), "one way to repeat"),
                           (("add", "06:30", "--date", "2020-01-01"), "already passed"),
                           (("add", "06:30", "--days", "xyz"), "not a day"),
                           (("edit", "9"), "no alarm 9"),
                           (("settings", "nope"), "no setting")):
            code, _, err = self.run_cli(*argv)
            self.assertEqual(code, 2, argv)
            self.assertIn(text, err, argv)

    def test_stop_without_daemon_explains(self):
        code, _, err = self.run_cli("stop")
        self.assertEqual(code, 2)
        self.assertIn("systemctl --user start hencall", err)

    def test_settings_show_set_reset(self):
        self.run_cli("settings", "ring_seconds", "30")
        self.assertEqual(self.run_cli("settings", "ring_seconds")[1].strip(), "30")
        self.run_cli("settings", "dim_level", "0.4")
        self.assertEqual(Store().settings["dim_level"], 0.4)
        self.run_cli("settings", "ring_seconds", "9999")
        self.assertEqual(Store().settings["ring_seconds"], 600)
        self.run_cli("settings", "countdown", "off")
        self.assertIs(Store().settings["countdown"], False)
        self.run_cli("settings", "glass", "balanced")
        self.assertEqual(Store().settings["glass"], "balanced")
        self.run_cli("settings", "hold_fullscreen", "0")
        self.assertEqual(Store().settings["hold_fullscreen"], 0)
        self.run_cli("settings", "--reset")
        self.assertEqual(Store().settings["ring_seconds"], 20)
        self.assertIs(Store().settings["countdown"], True)
        self.assertEqual(self.run_cli("settings", "sound_enabled", "maybe")[0], 2)

    def test_rm_asks_the_daemon_to_cancel_snoozes(self):
        self.run_cli("add", "06:30", "--daily")
        keep = self.alarms()[0].id
        reply = {"ok": True, "cancelled": [keep, 40]}
        with mock.patch.object(cli.daemon, "request", return_value=reply) as request:
            code, out, err = self.run_cli("rm", str(keep), "40")
        self.assertEqual(code, 0, err)  # 40 is a snoozed timer that already left the list: still deleted
        self.assertIn("Deleted alarm 40", out)
        self.assertEqual(request.call_args.kwargs["cancel"], [keep, 40])
        self.assertEqual(self.alarms(), [])

    def test_rm_unknown_id_is_an_error(self):
        with mock.patch.object(cli.daemon, "request", return_value={"ok": True, "cancelled": []}):
            code, _, err = self.run_cli("rm", "41")
        self.assertEqual(code, 2)
        self.assertIn("There is no alarm 41", err)

    # -- interval reminders ('every 30m') -----------------------------------
    def test_every_shortcut_starts_now_all_day_and_is_quiet(self):
        code, out, _ = self.run_cli("every", "30m", "Look", "away", entry=cli.alarm_main)
        self.assertEqual(code, 0)
        a = self.alarms()[0]
        self.assertEqual((a.repeat, a.every_minutes, a.until, a.days, a.label), ("every", 30, "", [], "Look away"))
        self.assertEqual((a.sound, a.dim, a.notify, a.popup), (False, True, True, True))
        self.assertIn("every 30 min", out)

    def test_every_with_a_window_and_days(self):
        self.run_cli("add", "9:00", "Drink water", "--every", "1h", "--until", "18:00", "--weekdays")
        a = self.alarms()[0]
        self.assertEqual((a.time, a.repeat, a.every_minutes, a.until, a.days), ("09:00", "every", 60, "18:00", [0, 1, 2, 3, 4]))

    def test_every_from_a_clock_time_defaults_to_the_end_of_the_day(self):
        self.run_cli("add", "9:00", "Stretch", "--every", "2h")
        self.assertEqual(self.alarms()[0].until, "23:59")

    def test_every_reminder_can_be_made_loud_on_request(self):
        self.run_cli("add", "every", "2h", "Walk", "--sound", "--dim")
        a = self.alarms()[0]
        self.assertEqual((a.sound, a.dim), (True, True))

    def test_every_mistakes_are_plain_errors(self):
        cases = [
            (("add", "every"), "Say how often"),
            (("add", "every", "10s", "x"), "is not an interval"),
            (("add", "every", "30m", "--every", "1h"), "Give the gap once"),
            (("add", "25m", "Tea", "--every", "30m"), "A timer rings once"),
            (("add", "9:00", "x", "--every", "30m", "--daily"), "cannot be combined"),
            (("add", "9:00", "x", "--until", "18:00"), "--until goes with --every"),
            (("add", "9:00", "x", "--every", "30m", "--until", "8:00"), "must not be earlier"),
        ]
        for argv, text in cases:
            code, _, err = self.run_cli(*argv)
            self.assertEqual(code, 2, argv)
            self.assertIn(text, err, argv)
        self.assertEqual(self.alarms(), [])

    def test_edit_an_interval_keeps_what_you_did_not_touch(self):
        self.run_cli("add", "9:00", "Water", "--every", "1h", "--until", "18:00", "--weekdays")
        aid = self.alarms()[0].id
        self.run_cli("edit", str(aid), "--every", "45m")
        a = self.alarms()[0]
        self.assertEqual((a.every_minutes, a.until, a.days), (45, "18:00", [0, 1, 2, 3, 4]))
        self.run_cli("edit", str(aid), "--until", "off")
        self.assertEqual(self.alarms()[0].until, "")
        self.run_cli("edit", str(aid), "--weekends")  # on an interval alarm this limits the days, it does not change the kind
        a = self.alarms()[0]
        self.assertEqual((a.repeat, a.days, a.every_minutes), ("every", [5, 6], 45))

    def test_edit_an_ordinary_alarm_into_a_reminder_and_back(self):
        self.run_cli("add", "07:00", "--daily")
        aid = self.alarms()[0].id
        self.run_cli("edit", str(aid), "--every", "1h")
        a = self.alarms()[0]
        self.assertEqual((a.repeat, a.every_minutes, a.until), ("every", 60, "23:59"))
        self.run_cli("edit", str(aid), "--daily")
        a = self.alarms()[0]
        self.assertEqual((a.repeat, a.every_minutes, a.until), ("daily", 0, ""))

    def test_the_away_switch_belongs_to_alarms(self):
        self.run_cli("add", "15:00", "Water", "--daily", "--skip-if-away")
        self.assertTrue(self.alarms()[0].skip_if_away)
        self.run_cli("edit", str(self.alarms()[0].id), "--no-skip-if-away")
        self.assertFalse(self.alarms()[0].skip_if_away)

    def test_reminders_are_listed_apart_from_alarms(self):
        self.run_cli("add", "06:30", "Wake", "--daily")
        code, out, _ = self.run_cli("add", "every", "1h", "Drink water")
        self.assertIn("Reminder 2 set", out)
        out = self.run_cli("list")[1]
        self.assertLess(out.index("Alarms"), out.index("Wake"))
        self.assertLess(out.index("Wake"), out.index("Reminders"))
        self.assertLess(out.index("Reminders"), out.index("Drink water"))
        self.assertIn("Reminder 2 is off", self.run_cli("off", "2")[1])
        self.assertIn("Deleted reminder 2", self.run_cli("rm", "2")[1])

    def test_presence_command(self):
        with mock.patch.object(cli.effects, "away_reason", return_value=None):
            code, out, _ = self.run_cli("presence")
        self.assertEqual((code, "at the PC" in out), (0, True))
        with mock.patch.object(cli.effects, "away_reason", return_value="the screen is locked"):
            code, out, _ = self.run_cli("presence")
        self.assertEqual(code, 1)
        self.assertIn("Away: the screen is locked", out)

    def test_list_shows_intervals(self):
        self.run_cli("add", "every", "30m", "Look away")
        code, out, _ = self.run_cli("list")
        self.assertEqual(code, 0)
        self.assertIn("30 min", out)

    def test_list_json_and_empty(self):
        self.assertIn("Nothing yet", self.run_cli("list")[1])
        self.run_cli("add", "06:30", "--daily")
        data = json.loads(self.run_cli("list", "--json")[1])
        self.assertEqual(data[0]["summary"], "Every day")
        self.assertIsNotNone(data[0]["next"])

    def test_next(self):
        self.assertEqual(self.run_cli("next")[1], "")
        self.run_cli("add", "06:30", "Wake", "--daily")
        self.assertIn("Wake", self.run_cli("next")[1])


if __name__ == "__main__":
    unittest.main()
