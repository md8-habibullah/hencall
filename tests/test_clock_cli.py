"""`hencall timer` and `hencall stopwatch`, end to end through the daemon's own request handler and the engine
(only the socket is left out): what is typed, what is sent, what is saved and what is printed."""

import contextlib
import io
import json
import time
from unittest import mock

from hencall import cli
from hencall.daemon import Daemon
from hencall.engine import Engine
from hencall.store import Store

from .test_engine import FakeFx
from .test_store_cli import CliCase


class ClockCliCase(CliCase):
    def setUp(self):
        super().setUp()
        self.fx = FakeFx()
        self.now = time.time()  # the clock of the service, and of the command line too
        self.engine = Engine(Store(), self.fx, clock=lambda: self.now)
        self.daemon = object.__new__(Daemon)  # the request handler, without the socket
        self.daemon.engine = self.engine
        clock = mock.Mock(wraps=time)
        clock.time = lambda: self.now
        for patch in (mock.patch.object(cli.daemon, "request", self.request), mock.patch.object(cli, "time", clock)):
            patch.start()
            self.addCleanup(patch.stop)

    def request(self, cmd, timeout=3.0, **args):
        """What the socket does: JSON in, JSON out, a refused request becomes {"ok": false}."""
        wire = json.loads(json.dumps({"cmd": cmd, **args}))
        try:
            reply = self.daemon._handle(wire)
        except (OSError, ValueError, KeyError, TypeError) as err:
            reply = {"ok": False, "error": str(err)}
        return json.loads(json.dumps(reply))

    def ok(self, *argv, entry=cli.main):
        code, out, err = self.run_cli(*argv, entry=entry)
        self.assertEqual(code, 0, f"{argv}: {err}")
        return out

    def fails(self, *argv, text=""):
        code, out, err = self.run_cli(*argv)
        self.assertEqual(code, 2, f"{argv}: {out}")
        self.assertIn(text, err)
        return err


class TimerCliTests(ClockCliCase):
    def test_alarm_25m_starts_a_real_timer(self):
        out = self.ok("25m", "Tea", entry=cli.alarm_main)
        self.assertIn("Timer 1 set: Tea, ends", out)
        self.assertIn("(in 25m)", out)
        (t,) = self.engine.clocks.timers
        self.assertEqual((t.label, t.duration, t.state), ("Tea", 1500, "running"))
        self.assertEqual(self.alarms(), [])  # not an alarm record any more

    def test_a_timer_without_a_label_is_named_by_its_length(self):
        out = self.ok("add", "90s")
        self.assertIn("Timer 1 set: Timer 1 min 30 s", out)

    def test_every_way_of_writing_the_length(self):
        for text, seconds in (("5:00", 300), ("1h30m", 5400), ("10", 600)):
            self.ok("timer", "start", text)
            self.assertEqual(self.engine.clocks.timers[-1].duration, seconds)

    def test_timer_start_with_cycles_and_switches(self):
        out = self.ok("timer", "start", "25m", "Focus", "--cycles", "4", "--no-sound", "--no-dim")
        self.assertIn("4 times", out)
        t = self.engine.clocks.timers[0]
        self.assertEqual((t.cycles, t.sound, t.dim, t.popup), (4, False, False, True))
        self.ok("timer", "start", "5m", "--cycles", "forever")
        self.assertEqual(self.engine.clocks.timers[1].cycles, 0)
        self.fails("timer", "start", "5m", "--cycles", "many", text="Cycles are 1 to 99")
        self.fails("timer", "start", "5m", "--cycles", "100", text="Cycles are 1 to 99")

    def test_label_option_is_safe_for_odd_text(self):
        self.ok("timer", "start", "5m", "--label=--no-sound")
        self.assertEqual(self.engine.clocks.timers[0].label, "--no-sound")

    def test_bad_lengths_are_plain_errors(self):
        self.fails("timer", "start", "soon", text="is not a length of time")
        self.fails("timer", "start", "0", text="is not a length of time")
        self.fails("timer", "start", "100:00:00", text="99 hours")
        self.assertEqual(self.engine.clocks.timers, [])

    def test_a_timer_has_no_repeat_or_alarm_only_options(self):
        self.fails("add", "25m", "--daily", text="A timer rings once")
        self.fails("add", "25m", "--gentle", text="A timer rings")
        self.fails("add", "25m", "--snooze", "3", text="is for alarms")
        self.assertEqual(self.engine.clocks.timers, [])

    def test_the_list(self):
        self.assertIn("No timers", self.ok("timer"))
        self.ok("timer", "start", "25m", "Tea")
        self.ok("timer", "start", "5m", "Eggs", "--cycles", "3")
        self.ok("timer", "pause", "1")
        for argv in (("timer",), ("timer", "list"), ("timers", "ls")):
            out = self.ok(*argv)
            self.assertIn("Eggs", out)
            self.assertIn("1 of 3", out)
        self.assertRegex(self.ok("timer", "list"), r"1\s+(24|25):\d\d\s+25 min\s+Tea\s+paused")

    def test_the_list_as_json_and_when_the_service_is_down(self):
        self.ok("timer", "start", "25m", "Tea")
        with mock.patch.object(cli.daemon, "request", side_effect=ConnectionError("down")):
            data = json.loads(self.ok("timer", "list", "--json"))
            self.assertEqual((data[0]["label"], data[0]["duration"]), ("Tea", 1500))
            self.assertIn("Tea", self.ok("timer", "list"))  # reading the saved file needs no service

    def test_pause_resume_restart_by_id_and_all(self):
        self.ok("timer", "start", "25m", "A")
        self.ok("timer", "start", "5m", "B")
        self.assertIn("Paused timers 1, 2", self.ok("timer", "pause"))
        self.assertIn("No timer was running", self.ok("timer", "pause"))
        self.assertIn("already paused", self.ok("timer", "pause", "1"))
        self.assertIn("Resumed timer 2", self.ok("timer", "resume", "2"))
        self.assertIn("already running", self.ok("timer", "resume", "2"))
        self.assertIn("Resumed timer 1", self.ok("timer", "resume"))
        self.assertIn("No timer was paused", self.ok("timer", "resume"))
        self.assertIn("Restarted timers 1, 2", self.ok("timer", "restart"))

    def test_add_and_take_time(self):
        self.ok("timer", "start", "10m", "A")
        self.assertRegex(self.ok("timer", "add", "1", "5m"), r"added 5 min, 1[45]:\d\d left")
        self.assertRegex(self.ok("timer", "sub", "1", "90s"), r"took off 1 min 30 s, 13:\d\d left")
        self.fails("timer", "add", "1", "lots", text="not a length")
        self.fails("timer", "add", "9", "5m", text="no timer 9")

    def test_rename_and_delete(self):
        self.ok("timer", "start", "10m")
        self.assertIn("now called Pasta water", self.ok("timer", "rename", "1", "Pasta", "water"))
        self.assertEqual(self.engine.clocks.timers[0].label, "Pasta water")
        self.assertIn("Deleted timer 1", self.ok("timer", "rm", "1"))
        self.assertEqual(self.engine.clocks.timers, [])
        self.fails("timer", "rm", "1", text="no timer 1")
        self.fails("timer", "pause", "7", text="no timer 7")

    def test_a_missing_service_is_explained(self):
        with mock.patch.object(cli.daemon, "request", side_effect=ConnectionError("down")):
            self.fails("timer", "start", "5m", text="not running")
            self.fails("timer", "pause", text="not running")
            self.fails("sw", "start", text="not running")

    def test_a_broken_file_is_reported_and_left_alone(self):
        path = self.engine.clock_store.path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("{ nope")
        self.fails("timer", "list", text="not valid JSON")
        self.assertTrue(path.exists())  # reading must not move it

    def test_presets(self):
        out = self.ok("timer", "preset")
        self.assertIn("1  5 min", out)
        self.assertIn("4  1 h", out)
        self.assertIn("Saved preset: Tea: 4 min", self.ok("timer", "preset", "add", "4m", "Tea"))
        self.assertIn("Saved preset: Focus: 25 min, 4 times", self.ok("timer", "preset", "add", "25m", "Focus", "--cycles", "4"))
        self.assertIn("5  Tea: 4 min", self.ok("timer", "presets", "list"))
        self.fails("timer", "preset", "add", "4m", "Tea", text="already")
        self.assertIn("Deleted preset 5: Tea: 4 min", self.ok("timer", "preset", "rm", "5"))
        self.fails("timer", "preset", "rm", "50", text="no preset 50")
        self.assertEqual(len(Store().alarms), 0)


class StopwatchCliTests(ClockCliCase):
    def test_a_whole_run(self):
        self.assertIn("at zero", self.ok("stopwatch"))
        self.assertIn("Stopwatch running: 00:00", self.ok("sw", "start"))
        self.assertIn("already running", self.ok("sw", "start"))
        self.assertRegex(self.ok("sw", "lap"), r"Lap 1: 00:00\.\d\d  \(total 00:00\.\d\d\)")
        self.ok("sw", "lap")
        self.assertIn("Stopwatch paused", self.ok("sw", "pause"))
        self.assertIn("not running", self.ok("sw", "pause"))
        self.fails("sw", "lap", text="not running")
        self.assertIn("Stopwatch running", self.ok("sw", "resume"))
        status = self.ok("stopwatch", "status")
        self.assertIn("Stopwatch running", status)
        self.assertIn("2 laps", status)
        self.assertIn("Stopwatch at zero", self.ok("sw", "reset"))
        self.assertIn("at zero", self.ok("sw"))
        self.assertIn("already at zero", self.ok("sw", "reset"))

    def test_toggle(self):
        self.assertIn("running", self.ok("sw", "toggle"))
        self.assertIn("paused", self.ok("sw", "toggle"))
        self.assertIn("running", self.ok("sw", "toggle"))
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            cli.main(["sw", "resume", "--at", "x"])  # argparse itself rejects a bad stamp

    def test_resume_when_not_paused_is_an_error(self):
        self.fails("sw", "resume", text="not paused")

    def test_laps_table_csv_and_json(self):
        self.ok("sw", "start")
        for gap in (10, 15, 5):
            self.now += gap
            self.ok("sw", "lap")
        lines = self.ok("sw", "laps").splitlines()
        self.assertEqual(lines[0].split(), ["Lap", "Split", "Total"])
        self.assertEqual(lines[1].split(), ["3", "00:05.00", "00:30.00", "fastest"])  # newest first
        self.assertEqual(lines[2].split(), ["2", "00:15.00", "00:25.00", "slowest"])
        self.assertEqual(lines[3].split(), ["1", "00:10.00", "00:10.00"])
        csv = self.ok("sw", "laps", "--csv").splitlines()
        self.assertEqual(csv, ["lap,split_seconds,total_seconds", "1,10.000,10.000", "2,15.000,25.000", "3,5.000,30.000"])
        rows = json.loads(self.ok("sw", "laps", "--json"))
        self.assertEqual([r["n"] for r in rows], [1, 2, 3])
        status = self.ok("sw")
        self.assertIn("3 laps, fastest 00:05.00 (lap 3), slowest 00:15.00 (lap 2), average 00:10.00", status)

    def test_laps_when_there_are_none(self):
        self.assertIn("at zero", self.ok("sw", "laps"))
        self.ok("sw", "start")
        self.assertIn("No laps yet", self.ok("sw", "laps"))

    def test_history_keeps_what_was_reset(self):
        self.assertIn("No past runs", self.ok("sw", "history"))
        self.ok("sw", "start")
        self.now += 3
        self.ok("sw", "lap")
        self.ok("sw", "reset")
        out = self.ok("sw", "history")
        self.assertRegex(out, r"Ended\s+Time\s+Laps")
        self.assertRegex(out, r"00:03\.00\s+1 lap$")
        data = json.loads(self.ok("sw", "history", "--json"))
        self.assertEqual(len(data[0]["laps"]), 1)
        self.assertIn("Forgot", self.ok("sw", "clear-history"))
        self.assertIn("no past runs", self.ok("sw", "clear-history"))

    def test_the_press_time_a_front_end_sends_is_used(self):
        self.ok("sw", "start", "--at", str(self.now - 4.0))
        self.assertEqual(self.engine.clocks.stopwatch_view(self.now)["elapsed"], 4.0)
        self.ok("sw", "lap", "--at", str(self.now - 1.5))  # the lap button was pressed 1.5 s ago
        self.assertEqual(self.engine.clocks.stopwatch.laps, [2.5])

    def test_the_stopwatch_survives_the_service(self):
        self.ok("sw", "start")
        self.now += 60
        again = Engine(Store(), FakeFx(), clock=lambda: self.now)  # a fresh service reading the saved file
        self.assertEqual(again.clocks.stopwatch_view(self.now)["elapsed"], 60.0)
        with mock.patch.object(cli.daemon, "request", side_effect=ConnectionError("down")):
            self.assertIn("Stopwatch running: 01:00.00", self.ok("sw"))  # and `hencall sw` still reads it


class StatusAndParsingTests(ClockCliCase):
    def test_new_words_are_commands_not_alarm_times(self):
        for word in ("timer", "timers", "stopwatch", "sw"):
            self.assertIn(word, cli.SUBCOMMANDS)
        self.assertEqual(self.run_cli("sw", entry=cli.alarm_main)[0], 0)  # not turned into `add sw`
        self.assertEqual(self.run_cli("timer", entry=cli.alarm_main)[0], 0)


class DoctorTests(ClockCliCase):
    def test_doctor_reports_the_timers_file(self):
        self.ok("timer", "start", "5m")
        with mock.patch.object(cli, "service_sees_display", return_value=True):
            _, out, _ = self.run_cli("doctor")   # its exit status says whether THIS machine has a sound player and so on
        self.assertIn("timers file", out)
        self.assertIn("1 timers, stopwatch idle", out)
        self.assertNotIn("MISSING timers file", out)

    def test_doctor_flags_a_broken_timers_file_without_moving_it(self):
        path = self.engine.clock_store.path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("{ nope")
        with mock.patch.object(cli, "service_sees_display", return_value=True):
            code, out, _ = self.run_cli("doctor")
        self.assertEqual(code, 1)
        self.assertIn("MISSING timers file", out)
        self.assertTrue(path.exists())


class SocketSurvivalTests(ClockCliCase):
    """A request can be anything the JSON syntax allows. The service answers, and never stops."""

    def serve(self, payload: bytes) -> dict:
        import socket as socketlib
        client, server_side = socketlib.socketpair()
        self.addCleanup(client.close)
        self.daemon.fx = self.fx
        self.fx.log = lambda message: self.logged.append(message)
        self.daemon.server = mock.Mock(accept=lambda: (server_side, None))
        client.sendall(payload)
        self.daemon._serve_client()
        return json.loads(client.recv(65536).decode())

    def setUp(self):
        super().setUp()
        self.logged = []

    def test_infinity_and_nan_are_refused_not_fatal(self):
        for payload in (b'{"cmd":"timer","op":"start","seconds":Infinity}\n', b'{"cmd":"timer","op":"start","seconds":NaN}\n',
                        b'{"cmd":"timer","op":"add","ids":[1],"seconds":Infinity}\n', b'{"cmd":"preset","op":"add","seconds":Infinity}\n',
                        b'{"cmd":"snooze","minutes":Infinity}\n', b'{"cmd":"timer","op":"start","seconds":60,"cycles":Infinity}\n'):
            reply = self.serve(payload)
            self.assertFalse(reply["ok"], payload)
        self.assertEqual(self.engine.clocks.timers, [])

    def test_the_stopwatch_ignores_a_silly_press_time(self):
        self.assertTrue(self.serve(b'{"cmd":"stopwatch","op":"start","at":Infinity}\n')["ok"])
        self.assertEqual(self.engine.clocks.stopwatch.started_at, self.now)

    def test_an_unexpected_error_is_logged_and_answered(self):
        with mock.patch.object(self.engine, "stop", side_effect=RuntimeError("boom")):
            reply = self.serve(b'{"cmd":"stop"}\n')
        self.assertFalse(reply["ok"])
        self.assertEqual(self.logged, ["hencall daemon: a request failed: RuntimeError: boom"])


class PluginHelperTests(ClockCliCase):
    def test_the_helper_is_found_by_its_command_line(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "1" / "").mkdir()
            (Path(tmp) / "1" / "cmdline").write_bytes(b"/usr/bin/zsh\0-l\0")
            (Path(tmp) / "self").mkdir()
            self.assertFalse(cli._plugin_helper_running(tmp))
            (Path(tmp) / "2").mkdir()
            (Path(tmp) / "2" / "cmdline").write_bytes(b"python3\0-I\0/home/x/.local/share/noctalia/plugins/hencall/watch.py\0")
            self.assertTrue(cli._plugin_helper_running(tmp))
        self.assertFalse(cli._plugin_helper_running("/no/such/proc"))
