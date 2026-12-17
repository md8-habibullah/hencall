"""watch.py: the helper that pushes the daemon's state to the Noctalia plugin."""

import json
import os
import select
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

HELPER = str(Path(__file__).resolve().parent.parent / "integrations" / "noctalia" / "hencall" / "watch.py")


class Helper:
    def __init__(self, runtime, **env):
        self.runtime = runtime
        self.proc = subprocess.Popen(
            [sys.executable, "-I", HELPER], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            env={**os.environ, "XDG_RUNTIME_DIR": runtime, "HENCALL_WATCH_CHECK": "0.2", "HENCALL_WATCH_BEAT": "30", **env})
        self.buf = b""

    def line(self, timeout=2.0):
        """The next line the helper printed, parsed; None if nothing came within `timeout`."""
        end = time.monotonic() + timeout
        while b"\n" not in self.buf:
            left = end - time.monotonic()
            if left <= 0 or not select.select([self.proc.stdout], [], [], left)[0]:
                return None
            chunk = os.read(self.proc.stdout.fileno(), 65536)
            if not chunk:
                return None
            self.buf += chunk
        raw, self.buf = self.buf.split(b"\n", 1)
        return json.loads(raw)

    def stop(self):
        self.proc.kill()
        self.proc.wait()
        self.proc.stdout.close()
        self.proc.stderr.close()


def running(pid):
    """Is the process there and not a zombie? A process that exits between two looks is simply gone."""
    try:
        return Path(f"/proc/{pid}/stat").read_text().split(")")[1].split()[0] != "Z"
    except (OSError, IndexError):
        return False


def publish(runtime, **fields):
    """What the daemon does: a temporary file, renamed over state.json."""
    directory = Path(runtime) / "hencall"
    directory.mkdir(parents=True, exist_ok=True)
    tmp = directory / "state.tmp123"
    tmp.write_text(json.dumps({"pid": os.getpid(), "updated": time.time(), **fields}))
    os.replace(tmp, directory / "state.json")


class WatchTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.helpers = []
        self.addCleanup(lambda: [h.stop() for h in self.helpers])

    def start(self, **env):
        helper = Helper(self.tmp, **env)
        self.helpers.append(helper)
        return helper

    def test_says_so_when_there_is_no_daemon(self):
        self.assertEqual(self.start().line(), {"alive": False})

    def test_sends_what_is_there_at_once_and_every_real_change(self):
        publish(self.tmp, alarms=[], count=1)
        h = self.start()
        first = h.line()
        self.assertTrue(first["alive"])
        self.assertEqual(first["state"]["count"], 1)
        t0 = time.monotonic()
        publish(self.tmp, alarms=[], count=2)
        second = h.line()
        self.assertEqual(second["state"]["count"], 2)
        self.assertLess(time.monotonic() - t0, 1.0)  # pushed, not polled (it looks every 2 s otherwise; measured: under 1 ms)

    def test_a_new_time_stamp_alone_is_not_news(self):
        publish(self.tmp, count=1)
        h = self.start()
        h.line()
        publish(self.tmp, count=1)
        publish(self.tmp, count=1)
        self.assertIsNone(h.line(timeout=0.6))
        publish(self.tmp, count=3)
        self.assertEqual(h.line()["state"]["count"], 3)

    def test_other_files_in_the_directory_are_ignored(self):
        publish(self.tmp, count=1)
        h = self.start()
        h.line()
        (Path(self.tmp) / "hencall" / "frontend").write_text("123")
        (Path(self.tmp) / "hencall" / "screen.json").write_text("{}")
        self.assertIsNone(h.line(timeout=0.5))

    def test_a_daemon_that_died_is_reported_even_though_its_file_stays(self):
        gone = subprocess.Popen([sys.executable, "-c", "pass"])
        gone.wait()
        publish(self.tmp, count=1)
        directory = Path(self.tmp) / "hencall"
        data = json.loads((directory / "state.json").read_text())
        data["pid"] = gone.pid
        (directory / "state.json").write_text(json.dumps(data))
        h = self.start()
        self.assertFalse(h.line()["alive"])
        publish(self.tmp, count=2)  # a new daemon
        again = h.line()
        self.assertTrue(again["alive"])
        self.assertEqual(again["state"]["count"], 2)

    def test_a_broken_file_is_survived(self):
        publish(self.tmp, count=1)
        h = self.start()
        h.line()
        (Path(self.tmp) / "hencall" / "state.json").write_text("{ nope")
        self.assertEqual(h.line(), {"alive": False})
        publish(self.tmp, count=5)
        self.assertEqual(h.line()["state"]["count"], 5)

    def test_the_directory_can_be_removed_and_come_back(self):
        publish(self.tmp, count=1)
        h = self.start()
        h.line()
        shutil.rmtree(Path(self.tmp) / "hencall")
        self.assertEqual(h.line(), {"alive": False})
        time.sleep(0.3)
        publish(self.tmp, count=7)
        self.assertEqual(h.line()["state"]["count"], 7)

    def test_a_beat_now_and_then(self):
        h = self.start(HENCALL_WATCH_BEAT="0.4")
        h.line()
        self.assertEqual(h.line(timeout=1.5), {"hb": 1})

    def test_it_stops_when_its_parent_is_gone(self):
        publish(self.tmp, count=1)
        code = ("import subprocess, sys; p = subprocess.Popen([sys.executable, '-I', %r], stdout=subprocess.PIPE, "
                "stderr=subprocess.DEVNULL); p.stdout.readline(); print(p.pid, flush=True)" % HELPER)  # it is up and running
        parent = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=10,
                                env={**os.environ, "XDG_RUNTIME_DIR": self.tmp, "HENCALL_WATCH_CHECK": "0.2"})
        pid = int(parent.stdout.split()[0])
        end = time.monotonic() + 5
        while time.monotonic() < end and running(pid):
            time.sleep(0.1)
        alive = running(pid)
        if alive:
            os.kill(pid, 9)
        self.assertFalse(alive, "the helper kept running after its parent exited")

    def test_it_stops_when_nobody_reads_any_more(self):
        publish(self.tmp, count=1)
        h = self.start()
        h.line()
        h.proc.stdout.close()
        publish(self.tmp, count=2)
        h.proc.wait(timeout=3)
        self.assertEqual(h.proc.returncode, 0)

    def test_costs_nothing_while_idle(self):
        publish(self.tmp, count=1)
        h = self.start()
        h.line()
        stat = lambda: (lambda t: int(t[11]) + int(t[12]))(Path(f"/proc/{h.proc.pid}/stat").read_text().rsplit(")", 1)[1].split())
        before = stat()
        time.sleep(1.5)
        self.assertLessEqual(stat() - before, 5)  # at most 5 clock ticks (50 ms, 3 %) in 1.5 s: it sleeps, it does not loop


if __name__ == "__main__":
    unittest.main()
