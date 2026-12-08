"""The built-in popup's decisions and wording (no display needed)."""

import os
import unittest
from unittest import mock

from tests import test_engine  # noqa: F401  (puts src on the path)
from hencall import popups


class WordingTests(unittest.TestCase):
    def test_snooze_buttons(self):
        self.assertEqual(popups.snooze_choices(1), [1, 5, 10])
        self.assertEqual(popups.snooze_choices(5), [5, 10, 15])
        self.assertEqual(popups.snooze_choices(20), [20, 30])
        self.assertEqual(popups.snooze_choices(45), [45])

    def test_the_line_under_the_reminders(self):
        self.assertEqual(popups.strip_note({"minutes": 30}), "30 min at the screen")
        self.assertEqual(popups.strip_note({"minutes": 65, "again": 2, "repeats": 5}),
                         "1 h 5 min at the screen, repeat 2 of 5")
        self.assertEqual(popups.strip_note({"minutes": 0}), "closes in")

    def test_countdown(self):
        self.assertEqual(popups.time_left(130.0, 30, 100.0), (30, 1.0))
        self.assertEqual(popups.time_left(130.0, 30, 114.6), (16, (130.0 - 114.6) / 30))
        self.assertEqual(popups.time_left(130.0, 30, 200.0), (0, 0.0))
        self.assertEqual(popups.ring_hint({"sound": True}, 1), "The sound stops in 1 second")
        self.assertEqual(popups.ring_hint({}, 20), "This closes in 20 seconds")

    def test_only_what_wants_a_window_is_shown(self):
        ring, nudge = {"popup": True}, {"popup": False}
        self.assertEqual(popups.to_show({"ringing": ring, "nudge": nudge}), (ring, None))
        self.assertEqual(popups.to_show({}), (None, None))

    def test_windows_are_rebuilt_only_when_something_changed(self):
        ring = {"started": 1.0, "items": [{"id": 1, "time": "06:30"}], "many": False, "dim": True,
                "dim_level": 0.7, "deadline": 21.0}
        key = popups.layout_key(ring, None, "clear")
        self.assertEqual(popups.layout_key(dict(ring, deadline=41.0), None, "clear"), key)
        self.assertNotEqual(popups.layout_key(dict(ring, many=True), None, "clear"), key)
        self.assertNotEqual(popups.layout_key(ring, None, "solid"), key)


class Proc:
    def __init__(self, code=None):
        self.code = code

    def poll(self):
        return self.code


class ProcessTests(unittest.TestCase):
    def setUp(self):
        self.now = 1000.0
        self.logged: list[str] = []
        self.popups = popups.Popups(self.logged.append, clock=lambda: self.now)
        patches = (mock.patch.dict(os.environ, {"WAYLAND_DISPLAY": "wayland-1"}),
                   mock.patch.object(popups, "pythons", return_value=["/usr/bin/python3"]),
                   mock.patch.object(popups.subprocess, "run", return_value=mock.Mock(returncode=0)),
                   mock.patch.object(popups.subprocess, "Popen", side_effect=lambda *a, **k: Proc()))
        self.env, _, self.run, self.popen = [p.start() for p in patches]
        for p in patches:
            self.addCleanup(p.stop)

    def test_one_window_process_at_a_time(self):
        self.popups.show()
        self.popups.show()
        self.assertEqual((self.popen.call_count, self.run.call_count), (1, 1))
        self.popups.proc.code = 0  # it finished and quit
        self.popups.show()
        self.assertEqual(self.popen.call_count, 1)  # but not again at once
        self.now += popups.RESTART_GAP
        self.popups.show()
        self.assertEqual(self.popen.call_count, 2)

    def test_it_is_started_from_this_copy_without_the_gpu(self):
        self.popups.show()
        args, kwargs = self.popen.call_args
        self.assertEqual(args[0], ["/usr/bin/python3", "-m", "hencall", "ui"])
        self.assertTrue(os.path.isdir(os.path.join(kwargs["env"]["PYTHONPATH"], "hencall")))
        self.assertEqual(kwargs["env"]["GSK_RENDERER"], os.environ.get("GSK_RENDERER", "cairo"))

    def test_one_that_cannot_start_is_not_promised_again_for_a_while(self):
        self.popups.show()
        self.popups.proc.code = 3
        self.now += 1
        self.popups.show()
        self.assertEqual(self.popen.call_count, 1)
        self.assertFalse(self.popups.available())  # so the next one comes as a notification
        self.assertIn("exit 3", self.logged[0])
        self.now += popups.RETRY_AFTER
        self.assertTrue(self.popups.available())

    def test_not_available_without_gtk_or_a_display(self):
        self.run.return_value = mock.Mock(returncode=3)
        self.assertFalse(self.popups.available())
        self.assertFalse(self.popups.available())
        self.assertEqual(self.run.call_count, 1)  # not asked again at once
        with mock.patch.dict(os.environ, {"WAYLAND_DISPLAY": ""}):
            self.assertFalse(popups.Popups(print).available())


if __name__ == "__main__":
    unittest.main()
