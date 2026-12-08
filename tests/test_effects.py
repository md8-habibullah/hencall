import io
import unittest
from unittest import mock

from hencall import effects
from tests.test_engine import EngineCase


class FakeProc:
    def __init__(self, returncode=None, lines=()):
        self.returncode = returncode
        self.stdout = io.StringIO("".join(lines))
        self.terminated = False

    def poll(self):
        return self.returncode

    def terminate(self):
        self.terminated = True
        self.returncode = -15

    def wait(self, timeout=None):
        return self.returncode


class NotifyTests(unittest.TestCase):
    def setUp(self):
        self.popen = mock.patch.object(effects.subprocess, "Popen", return_value=FakeProc())
        self.which = mock.patch.object(effects.shutil, "which", return_value="/usr/bin/x")
        self.threads = mock.patch.object(effects.threading, "Thread")
        self.popen_m, _, _ = self.popen.start(), self.which.start(), self.threads.start()
        for p in (self.popen, self.which, self.threads):
            self.addCleanup(p.stop)

    def test_label_starting_with_a_dash_is_text_not_an_option(self):
        fx = effects.SystemEffects()
        fx.notify("-h evil", "06:30", actions=False, snooze_label="Snooze 5 min", seconds=20)
        cmd = self.popen_m.call_args[0][0]
        self.assertEqual(cmd[-3:], ["--", "-h evil", "06:30"])
        self.assertNotIn("--action=stop=Stop", cmd)

    def test_buttons_add_actions_and_wait(self):
        fx = effects.SystemEffects()
        fx.notify("Wake up", "06:30", actions=True, snooze_label="Snooze 9 min", seconds=20)
        cmd = self.popen_m.call_args[0][0]
        self.assertIn("--action=stop=Stop", cmd)
        self.assertIn("--action=snooze=Snooze 9 min", cmd)
        self.assertIn("--wait", cmd)

    def test_missed_notice_also_ends_options(self):
        effects.SystemEffects().notify_missed("Missed alarm", "-x at 06:30")
        self.assertEqual(self.popen_m.call_args[0][0][-3:], ["--", "Missed alarm", "-x at 06:30"])

    def test_button_press_is_posted(self):
        posted = []
        fx = effects.SystemEffects(post=posted.append)
        proc = FakeProc(lines=["42\n", "snooze\n"])
        fx._notify = proc
        fx._read_notify(proc)
        self.assertEqual(posted, ["snooze"])
        self.assertEqual(fx._notify_id, "42")

    def test_closing_removes_the_notification_over_dbus(self):
        fx = effects.SystemEffects()
        proc = FakeProc()
        fx._notify, fx._notify_id = proc, "42"
        fx.notify_close()
        self.assertTrue(proc.terminated)
        cmd = self.popen_m.call_args[0][0]
        self.assertEqual(cmd[0], "gdbus")
        self.assertEqual(cmd[-1], "42")
        self.assertIn("org.freedesktop.Notifications.CloseNotification", cmd)

    def test_id_arriving_after_close_is_closed_at_once(self):
        fx = effects.SystemEffects()
        proc = FakeProc(lines=["7\n"])
        fx._read_notify(proc)  # fx._notify is not proc: the ring already ended
        self.assertEqual(self.popen_m.call_args[0][0][-1], "7")


class SoundTests(unittest.TestCase):
    def test_player_preference_order(self):
        with mock.patch.object(effects.shutil, "which", side_effect=lambda n: "/x" if n in ("paplay", "mpv") else None):
            self.assertEqual(effects._player_command("/a.wav", 0.5)[0], "paplay")
        with mock.patch.object(effects.shutil, "which", return_value=None):
            self.assertIsNone(effects._player_command("/a.wav", 0.5))

    def test_sound_replays_until_stopped_and_gives_up_after_failures(self):
        fx = effects.SystemEffects()
        procs = []

        def fake_popen(cmd, **kw):
            procs.append(FakeProc(returncode=1))  # a player that always fails at once
            return procs[-1]

        with mock.patch.object(effects.subprocess, "Popen", side_effect=fake_popen), \
                mock.patch.object(effects.shutil, "which", return_value="/x"):
            fx.sound_start("", 1.0)
            for _ in range(20):
                fx.sound_tick()
        self.assertLessEqual(len(procs), effects.MAX_SOUND_FAILURES + 1)

    def test_finished_sound_starts_again_and_stop_ends_it(self):
        fx = effects.SystemEffects()
        procs = []

        def fake_popen(cmd, **kw):
            procs.append(FakeProc(returncode=0 if len(procs) == 0 else None))
            return procs[-1]

        with mock.patch.object(effects.subprocess, "Popen", side_effect=fake_popen), \
                mock.patch.object(effects.shutil, "which", return_value="/x"):
            fx.sound_start("", 1.0)  # first run has already finished
            fx.sound_tick()  # so this starts the second
            self.assertEqual(len(procs), 2)
            fx.sound_stop()
            self.assertTrue(procs[1].terminated)
            fx.sound_tick()
            self.assertEqual(len(procs), 2)  # nothing restarts after stop


class CancelSnoozeTests(EngineCase):
    def test_switching_off_cancels_a_pending_snooze(self):
        aid = self.add()
        self.at(7, 6, 30)
        self.engine.snooze()
        self.assertEqual(self.engine.cancel_snooze([aid, 999]), [aid])  # only real snoozes are reported
        self.at(7, 6, 36)
        self.assertIsNone(self.engine.ring)

    def test_deleting_a_snoozed_timer_cancels_its_snooze(self):
        # A timer leaves the list when its ring ends, so reload() keeps its snooze alive on purpose.
        # Deleting it by hand must still stop it.
        aid = self.add(repeat="once", dates=["2026-12-07"], time="06:30:00", timer=True)
        self.at(7, 6, 30)
        self.engine.snooze()
        with self.store.transaction():
            self.store.remove(aid)
        self.engine.reload()
        self.assertIn(aid, self.engine.snoozed)
        self.assertEqual(self.engine.cancel_snooze([aid]), [aid])
        self.at(7, 6, 36)
        self.assertIsNone(self.engine.ring)


class FullScreenTests(unittest.TestCase):
    """Is the window you use full screen? Hyprland gives every window a mode, as bits: 1 maximised, 2 full screen."""

    def ask(self, answer):
        return mock.patch.object(effects, "_query", return_value=answer), \
            mock.patch.object(effects.shutil, "which", return_value="/usr/bin/hyprctl")

    def check(self, answer):
        query, which = self.ask(answer)
        with query, which:
            return effects.fullscreen_window()

    def test_full_screen_counts(self):
        self.assertTrue(self.check('{"class": "brave-origin", "fullscreen": 2, "fullscreenClient": 2}'))

    def test_a_maximised_window_does_not(self):
        self.assertFalse(self.check('{"fullscreen": 1, "fullscreenClient": 0}'))

    def test_no_full_screen_window(self):
        self.assertFalse(self.check('{"fullscreen": 0, "fullscreenClient": 0}'))

    def test_the_workspace_flag_alone_is_not_trusted(self):  # it is also on for a maximised window
        self.assertFalse(self.check('{"hasfullscreen": true}'))

    def test_no_answer_means_no(self):
        self.assertFalse(self.check(None))
        self.assertFalse(self.check("not json"))
        self.assertFalse(self.check("[]"))
        self.assertFalse(self.check("{}"))  # no window has focus
        with mock.patch.object(effects.shutil, "which", return_value=None):
            self.assertFalse(effects.fullscreen_window())


class WakeScreenTests(unittest.TestCase):
    """Each Hyprland setup accepts only its own form of the command: keep trying until one works."""

    def wake(self, accepts, have=("noctalia", "hyprctl")):
        tried = []

        def run(cmd, **kw):
            tried.append(cmd)
            ok = accepts(cmd)
            return mock.Mock(returncode=0, stdout="ok" if ok else "error: 3 syntax", stderr="")

        with mock.patch.object(effects.subprocess, "run", side_effect=run), \
                mock.patch.object(effects.shutil, "which", side_effect=lambda n: n if n in have else None):
            return effects.wake_monitors(), tried

    def test_noctalia_first(self):
        woke, tried = self.wake(lambda cmd: True)
        self.assertEqual((woke, tried), (True, [["noctalia", "msg", "dpms-on"]]))

    def test_lua_configured_hyprland_without_noctalia(self):
        woke, tried = self.wake(lambda cmd: "hl.dsp" in cmd[-1], have=("hyprctl",))
        self.assertEqual((woke, len(tried)), (True, 1))

    def test_classic_hyprland_config_gets_the_old_words(self):
        woke, tried = self.wake(lambda cmd: cmd[-2:] == ["dpms", "on"], have=("hyprctl",))
        self.assertEqual((woke, len(tried)), (True, 2))

    def test_nothing_works(self):
        self.assertFalse(self.wake(lambda cmd: False)[0])
        self.assertFalse(self.wake(lambda cmd: True, have=())[0])


class AwayTests(unittest.TestCase):
    """Are you at the PC? Read from the system's own flags: logind's locked hint and Hyprland's screen-off state."""

    def query(self, **answers):
        def fake(cmd, timeout=1.5):
            key = cmd[1] if cmd[0] == "loginctl" else cmd[0]
            if cmd[0] == "loginctl" and cmd[1] == "show-session":
                return answers.get("session:" + cmd[2])
            return answers.get(key)
        return mock.patch.object(effects, "_query", side_effect=fake)

    def test_locked_session_means_away(self):
        with self.query(**{"show-user": "4 1\n", "session:4": "LockedHint=yes\nActive=yes\n",
                           "session:1": "LockedHint=no\nActive=yes\n"}):
            self.assertTrue(effects.screen_locked())

    def test_unlocked_or_inactive_or_unknown_means_here(self):
        with self.query(**{"show-user": "4\n", "session:4": "LockedHint=no\nActive=yes\n"}):
            self.assertFalse(effects.screen_locked())
        with self.query(**{"show-user": "4\n", "session:4": "LockedHint=yes\nActive=no\n"}):
            self.assertFalse(effects.screen_locked())  # a locked session on another seat does not count
        with self.query():
            self.assertFalse(effects.screen_locked())  # loginctl missing: assume you are here

    def test_all_monitors_off_means_away(self):
        off = '[{"name": "eDP-1", "dpmsStatus": false}, {"name": "DP-1", "dpmsStatus": false}]'
        with mock.patch.object(effects.shutil, "which", return_value="/usr/bin/hyprctl"), self.query(hyprctl=off):
            self.assertTrue(effects.screens_off())

    def test_one_monitor_still_on_means_here(self):
        mixed = '[{"name": "eDP-1", "dpmsStatus": false}, {"name": "DP-1", "dpmsStatus": true}]'
        with mock.patch.object(effects.shutil, "which", return_value="/usr/bin/hyprctl"), self.query(hyprctl=mixed):
            self.assertFalse(effects.screens_off())

    def test_no_hyprctl_or_garbage_means_here(self):
        with mock.patch.object(effects.shutil, "which", return_value=None):
            self.assertFalse(effects.screens_off())
        with mock.patch.object(effects.shutil, "which", return_value="/usr/bin/hyprctl"):
            for answer in (None, "", "not json", "[]"):
                with self.query(hyprctl=answer):
                    self.assertFalse(effects.screens_off(), answer)

    def test_reason_names_what_is_wrong(self):
        with mock.patch.object(effects, "screen_locked", return_value=True), \
                mock.patch.object(effects, "screens_off", return_value=True):
            self.assertEqual(effects.away_reason(), "the screen is locked")
        with mock.patch.object(effects, "screen_locked", return_value=False), \
                mock.patch.object(effects, "screens_off", return_value=True):
            self.assertEqual(effects.away_reason(), "the screen is off")
        with mock.patch.object(effects, "screen_locked", return_value=False), \
                mock.patch.object(effects, "screens_off", return_value=False):
            self.assertIsNone(effects.away_reason())


class FrontEndTests(unittest.TestCase):
    """The Noctalia plugin draws the popups; without it the built-in windows do, if they can."""

    def setUp(self):
        self.fx = effects.SystemEffects()
        self.fx.popups = mock.Mock()

    def alive(self, plugin, built_in):
        self.fx.popups.available.return_value = built_in
        with mock.patch.object(self.fx, "plugin_alive", return_value=plugin):
            return self.fx.frontend_alive()

    def test_either_one_counts(self):
        self.assertTrue(self.alive(plugin=True, built_in=False))
        self.assertTrue(self.alive(plugin=False, built_in=True))
        self.assertFalse(self.alive(plugin=False, built_in=False))

    def test_windows_start_only_when_needed_and_never_beside_the_plugin(self):
        for wants, plugin, calls in ((False, False, 0), (True, True, 0), (True, False, 1)):
            self.fx.popups.show.reset_mock()
            self.fx._wants_window = wants
            with mock.patch.object(self.fx, "plugin_alive", return_value=plugin):
                self.fx.keep_windows()
            self.assertEqual(self.fx.popups.show.call_count, calls, (wants, plugin))


class AwaySinceTests(unittest.TestCase):
    """Reminders ask "since when have you been gone?": input idle, a locked screen or monitors off."""

    def setUp(self):
        self.fx = effects.SystemEffects()

    def test_here_then_locked_then_back(self):
        with mock.patch.object(effects, "away_reason", return_value=None):
            self.assertIsNone(self.fx.away_since(100.0))
        with mock.patch.object(effects, "away_reason", return_value="the screen is locked"):
            self.assertIsNone(self.fx.away_since(102.0))  # the last look is trusted for a few seconds
            self.assertEqual(self.fx.away_since(110.0), 110.0)
            self.assertEqual(self.fx.away_since(400.0), 110.0)  # still the moment you left
        with mock.patch.object(effects, "away_reason", return_value=None):
            self.assertIsNone(self.fx.away_since(410.0))

    def test_no_input_wins_without_asking_anything_else(self):
        self.fx.idle = mock.Mock(idle_since=50.0)
        with mock.patch.object(effects, "away_reason") as look:
            self.assertEqual(self.fx.away_since(200.0), 50.0)
        look.assert_not_called()


if __name__ == "__main__":
    unittest.main()
