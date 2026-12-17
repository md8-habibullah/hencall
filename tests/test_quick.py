"""`hencall --quick`: the panel's button presses reach the service without loading the whole command line."""

import io
import os
import subprocess
import sys
import threading
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from unittest import mock

from hencall import quick

SRC = str(Path(__file__).resolve().parent.parent / "src")


class TranslateTests(unittest.TestCase):
    def test_stopwatch_buttons(self):
        for op in ("start", "pause", "resume", "toggle", "lap", "reset"):
            self.assertEqual(quick.translate(["stopwatch", op, "--at", "12.5"]), {"cmd": "stopwatch", "op": op, "at": 12.5})
            self.assertEqual(quick.translate(["sw", op]), {"cmd": "stopwatch", "op": op})
        self.assertEqual(quick.translate(["stopwatch", "clear-history"]), {"cmd": "stopwatch", "op": "clear_history"})

    def test_timer_buttons(self):
        self.assertEqual(quick.translate(["timer", "pause", "3"]), {"cmd": "timer", "op": "pause", "ids": [3]})
        self.assertEqual(quick.translate(["timer", "resume", "3", "4"]), {"cmd": "timer", "op": "resume", "ids": [3, 4]})
        self.assertEqual(quick.translate(["timers", "restart", "1"]), {"cmd": "timer", "op": "restart", "ids": [1]})
        self.assertEqual(quick.translate(["timer", "rm", "7"]), {"cmd": "timer", "op": "rm", "ids": [7]})
        self.assertEqual(quick.translate(["timer", "add", "2", "1m"]), {"cmd": "timer", "op": "add", "ids": [2], "seconds": 60})
        self.assertEqual(quick.translate(["timer", "sub", "2", "30s"]), {"cmd": "timer", "op": "add", "ids": [2], "seconds": -30})
        self.assertEqual(quick.translate(["timer", "add", "2", "2h"]), {"cmd": "timer", "op": "add", "ids": [2], "seconds": 7200})

    def test_stop_and_snooze(self):
        self.assertEqual(quick.translate(["stop"]), {"cmd": "stop"})
        self.assertEqual(quick.translate(["stop", "12"]), {"cmd": "stop", "id": 12})
        self.assertEqual(quick.translate(["snooze"]), {"cmd": "snooze"})
        self.assertEqual(quick.translate(["snooze", "5"]), {"cmd": "snooze", "minutes": 5})
        self.assertEqual(quick.translate(["snooze", "5", "--id", "3"]), {"cmd": "snooze", "minutes": 5, "id": 3})
        self.assertEqual(quick.translate(["snooze", "--id", "3"]), {"cmd": "snooze", "id": 3})

    def test_everything_else_goes_the_normal_way(self):
        for argv in ([], ["list"], ["timer"], ["timer", "start", "5m"], ["timer", "pause"], ["timer", "pause", "x"],
                     ["timer", "add", "1", "5"], ["timer", "add", "1", "1h30m"], ["timer", "add", "1"],
                     ["timer", "rm"], ["sw", "laps", "--copy"], ["sw", "lap", "--at"], ["sw", "lap", "--at", "soon"],
                     ["sw", "lap", "extra"], ["sw", "history"], ["stop", "-1"], ["stop", "1", "2"],
                     ["snooze", "x"], ["snooze", "5", "6"], ["snooze", "5", "--id", "x"], ["settings", "a", "b"],
                     ["timer", "add", "١", "1m"], ["timer", "pause", "99999999999"]):
            self.assertIsNone(quick.translate(argv), argv)


class FakeService:
    """A socket that answers like the daemon, in a thread."""

    def __init__(self, directory, reply):
        import socket as socketlib
        self.path = os.path.join(directory, "hencall", "daemon.sock")
        os.makedirs(os.path.dirname(self.path))
        self.server = socketlib.socket(socketlib.AF_UNIX, socketlib.SOCK_STREAM)
        self.server.bind(self.path)
        self.server.listen(4)
        self.reply, self.seen = reply, []
        threading.Thread(target=self.serve, daemon=True).start()

    def serve(self):
        import json
        while True:
            try:
                conn, _ = self.server.accept()
            except OSError:
                return
            with conn:
                self.seen.append(json.loads(conn.recv(4096).decode()))
                conn.sendall((json.dumps(self.reply) + "\n").encode())

    def close(self):
        self.server.close()


class RunTests(unittest.TestCase):
    def setUp(self):
        import tempfile
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        env = mock.patch.dict(os.environ, {"XDG_RUNTIME_DIR": self.tmp.name})
        env.start()
        self.addCleanup(env.stop)

    def run_quick(self, *argv):
        err = io.StringIO()
        with mock.patch.object(sys, "argv", ["hencall", *argv]), redirect_stderr(err):
            code = quick.run(list(argv))
        return code, err.getvalue()

    def test_a_button_press_reaches_the_service(self):
        service = FakeService(self.tmp.name, {"ok": True})
        self.addCleanup(service.close)
        self.assertEqual(self.run_quick("--quick", "stopwatch", "lap", "--at", "5"), (0, ""))
        self.assertEqual(service.seen, [{"cmd": "stopwatch", "op": "lap", "at": 5.0}])

    def test_a_refusal_is_reported_like_the_normal_command_does(self):
        service = FakeService(self.tmp.name, {"ok": False, "error": "There is no timer 9. See: hencall timer list"})
        self.addCleanup(service.close)
        self.assertEqual(self.run_quick("--quick", "timer", "pause", "9"),
                         (2, "hencall: There is no timer 9. See: hencall timer list\n"))

    def test_no_service_is_reported(self):
        code, err = self.run_quick("--quick", "stop")
        self.assertEqual(code, 2)
        self.assertIn("The background service is not running", err)

    def test_something_unknown_is_handed_on_and_loses_the_flag(self):
        argv = ["hencall", "--quick", "list", "--json"]
        with mock.patch.object(sys, "argv", argv):
            self.assertIsNone(quick.run(argv[1:]))
            self.assertEqual(sys.argv, ["hencall", "list", "--json"])

    def test_without_the_flag_it_does_nothing(self):
        self.assertIsNone(quick.run(["stop"]))


class LauncherTests(unittest.TestCase):
    def test_the_launcher_is_quick_and_still_runs_everything_else(self):
        launcher = str(Path(SRC).parent / "bin" / "hencall")
        out = subprocess.run([sys.executable, launcher, "--quick", "version"], capture_output=True, text=True)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertTrue(out.stdout.startswith("hencall "), out.stdout)  # not understood by quick: the normal path ran it
        out = subprocess.run([sys.executable, launcher, "version"], capture_output=True, text=True)
        self.assertTrue(out.stdout.startswith("hencall "))

    def test_quick_does_not_import_the_heavy_modules(self):
        code = ("import sys; sys.path.insert(0, %r); from hencall import quick; "
                "bad = [m for m in ('argparse', 'hencall.cli', 'hencall.engine', 'hencall.daemon', 'subprocess', 'datetime', 'pathlib', 'dataclasses') "
                "if m in sys.modules]; print(bad)") % SRC
        out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
        self.assertEqual(out.stdout.strip(), "[]", out.stdout + out.stderr)


if __name__ == "__main__":
    unittest.main()
