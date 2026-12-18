"""install.sh and uninstall.sh, run for real in a throwaway home folder with stand-ins for the system's tools
(systemctl, noctalia, pgrep, sudo ...). Nothing here touches the machine the tests run on.

What these pin down: the installer stays inside the home folder, refuses what it cannot serve before it changes
anything, never replaces a command that is not its own, never uses sudo without a terminal to ask in, and the
uninstaller leaves nothing of HenCall behind and nothing of yours touched."""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
INSTALL = ROOT / "install.sh"
UNINSTALL = ROOT / "uninstall.sh"

# what the scripts (and `hencall doctor`, which the installer ends with) call; systemctl and friends are NOT here
TOOLS = ("bash", "sh", "env", "sed", "awk", "cp", "ln", "rm", "mkdir", "find", "grep", "id", "uname", "dirname",
         "cat", "sleep", "chmod", "tr", "mv", "basename", "head", "tail", "sort", "readlink", "touch", "date", "mktemp")

LOGGER = "#!/bin/sh\necho \"{name} $*\" >> \"$SHIM_LOG\"\nexit {code}\n"


@unittest.skipUnless(shutil.which("bash"), "needs bash")
class InstallerCase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="hencall-install-"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.home, self.run_dir = self.tmp / "home", self.tmp / "run"
        self.base, self.shims = self.tmp / "base", self.tmp / "shims"
        for d in (self.home, self.run_dir, self.base, self.shims):
            d.mkdir()
        for tool in TOOLS:
            found = shutil.which(tool)
            if found:
                (self.base / tool).symlink_to(found)
        (self.base / "python3").symlink_to(sys.executable)
        self.log = self.tmp / "shim.log"
        self.log.write_text("")
        self.shim("systemctl")
        self.shim("pgrep", code=1)          # nothing is running: no Noctalia, no hand-started service

    def shim(self, name, code=0, body=None):
        path = self.shims / name
        path.write_text(body if body is not None else LOGGER.format(name=name, code=code))
        path.chmod(0o755)

    def env(self, shims=True):
        path = f"{self.shims}:{self.base}" if shims else str(self.base)
        return {"PATH": path, "HOME": str(self.home), "XDG_RUNTIME_DIR": str(self.run_dir), "SHIM_LOG": str(self.log),
                "LANG": "C.UTF-8"}

    def sh(self, script, *args, shims=True):
        return subprocess.run(["bash", str(script), *args], env=self.env(shims), cwd=self.tmp, stdin=subprocess.DEVNULL,
                              capture_output=True, text=True, timeout=120)

    def install(self, *args, **kw):
        return self.sh(INSTALL, "--no-deps", *args, **kw)

    def files(self):
        return sorted(str(p.relative_to(self.home)) for p in self.home.rglob("*") if p.is_file() or p.is_symlink())

    def calls(self):
        return self.log.read_text().splitlines()


class InstallAndRemoveTests(InstallerCase):
    def test_everything_goes_into_the_home_folder_and_a_purge_leaves_no_file(self):
        done = self.install()
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        files = self.files()
        self.assertTrue(files)
        for name in files:
            self.assertTrue(name.startswith((".config/systemd/user/hencall.service", ".local/bin/", ".local/share/hencall/",
                                             ".local/share/noctalia/plugins/hencall/", ".config/hencall/")), name)
        for expected in (".local/bin/hencall", ".local/bin/alarm", ".local/share/hencall/source",
                         ".config/systemd/user/hencall.service"):
            self.assertIn(expected, files)
        self.assertIn("systemctl --user enable hencall.service", self.calls())

        made = subprocess.run([str(self.home / ".local/bin/alarm"), "6:30", "Wake up", "--daily"], env=self.env(),
                              capture_output=True, text=True, timeout=30)
        self.assertEqual(made.returncode, 0, made.stderr)
        self.assertIn(".config/hencall/alarms.json", self.files())

        kept = self.sh(UNINSTALL)
        self.assertEqual(kept.returncode, 0, kept.stdout + kept.stderr)
        self.assertIn("Kept your alarms", kept.stdout)
        self.assertEqual([f for f in self.files() if not f.startswith(".config/hencall/")], [])
        self.assertIn(".config/hencall/alarms.json", self.files(), "your alarms survive a plain uninstall")

        purged = self.sh(UNINSTALL, "--purge")
        self.assertEqual(purged.returncode, 0, purged.stdout + purged.stderr)
        self.assertEqual(self.files(), [], "nothing of HenCall is left")
        self.assertIn("systemctl --user disable --now hencall.service", self.calls())

    def test_a_linked_install_never_removes_the_checkout(self):
        done = self.install("--link")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertTrue((self.home / ".local/bin/hencall").is_symlink())
        self.assertEqual(self.sh(UNINSTALL, "--purge").returncode, 0)
        self.assertEqual(self.files(), [])
        for kept in ("bin/hencall", "install.sh", "integrations/noctalia/hencall/panel.luau", "src/hencall/cli.py"):
            self.assertTrue((ROOT / kept).is_file(), f"{kept} must still be there")

    def test_the_weekly_update_timer_is_removed_too(self):
        self.assertEqual(self.install().returncode, 0)
        unit_dir = self.home / ".config/systemd/user"
        (unit_dir / "hencall-update.service").write_text("[Service]\n")
        (unit_dir / "hencall-update.timer").write_text("[Timer]\n")
        self.assertEqual(self.sh(UNINSTALL, "--purge").returncode, 0)
        self.assertEqual(self.files(), [])
        self.assertIn("systemctl --user disable --now hencall-update.timer", self.calls())

    def test_the_service_is_skipped_where_there_is_no_systemd(self):
        done = self.install(shims=False)   # no systemctl on the PATH at all
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn("Skipped the systemd service", done.stdout)
        self.assertNotIn(".config/systemd/user/hencall.service", self.files())
        self.assertIn(".local/bin/hencall", self.files())


class WhatIsYoursStaysYoursTests(InstallerCase):
    def own(self, name, text):
        path = self.home / ".local/bin" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        path.chmod(0o755)
        return path

    def test_your_own_alarm_command_is_left_alone(self):
        mine = self.own("alarm", "#!/bin/sh\necho my own alarm\n")
        done = self.install()
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn("is your own program, so it is left alone", done.stdout)
        self.assertEqual(mine.read_text(), "#!/bin/sh\necho my own alarm\n")
        self.assertIn(".local/bin/hencall", self.files())
        removed = self.sh(UNINSTALL, "--purge")
        self.assertIn("Left", removed.stdout)
        self.assertEqual(mine.read_text(), "#!/bin/sh\necho my own alarm\n", "the uninstaller leaves it too")
        self.assertNotIn(".local/bin/hencall", self.files())

    def test_another_program_called_hencall_stops_the_install_before_any_change(self):
        mine = self.own("hencall", "#!/bin/sh\necho not this one\n")
        done = self.install()
        self.assertEqual(done.returncode, 1)
        self.assertIn("is not HenCall's", done.stdout)
        self.assertEqual(self.files(), [".local/bin/hencall"])
        self.assertEqual(mine.read_text(), "#!/bin/sh\necho not this one\n")

    def test_a_dead_link_or_an_older_install_of_ours_is_replaced(self):
        bin_dir = self.home / ".local/bin"
        bin_dir.mkdir(parents=True)
        (bin_dir / "alarm").symlink_to(self.tmp / "deleted-checkout" / "bin" / "alarm")   # leads nowhere
        self.assertEqual(self.install().returncode, 0)
        self.assertEqual(self.install().returncode, 0, "installing again over our own files works")
        self.assertTrue((bin_dir / "alarm").exists())


class RefusalTests(InstallerCase):
    def assert_refused(self, done, text):
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertIn(text, done.stdout)
        self.assertEqual(self.files(), [], "nothing was changed")
        self.assertEqual(self.calls(), [], "no system tool was called")

    def test_root_is_refused(self):
        self.shim("id", body="#!/bin/sh\necho 0\n")
        self.assert_refused(self.install(), "not as root and not with sudo")

    def test_another_operating_system_is_refused(self):
        self.shim("uname", body="#!/bin/sh\necho Darwin\n")
        self.assert_refused(self.install(), "made for Linux")

    def test_an_old_python_is_refused(self):
        self.shim("python3", body="#!/bin/sh\nexit 1\n")
        done = self.install()
        self.assertEqual(done.returncode, 1)
        self.assertIn("Python 3.10 or newer is required", done.stdout)
        self.assertEqual(self.files(), [])

    def test_check_only_looks(self):
        done = self.sh(INSTALL, "--check")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn("Nothing was changed.", done.stdout)
        self.assertIn("Linux, normal user, Python", done.stdout)
        self.assertEqual(self.files(), [])
        self.assertEqual(self.calls(), ["systemctl --user show-environment"])

    def test_check_on_a_system_that_is_not_fine_says_so(self):
        self.shim("uname", body="#!/bin/sh\necho FreeBSD\n")
        done = self.sh(INSTALL, "--check")
        self.assertEqual(done.returncode, 1)
        self.assertIn("made for Linux", done.stdout)


class PackagesTests(InstallerCase):
    def test_no_package_is_installed_and_no_sudo_is_used_without_a_terminal_to_ask_in(self):
        self.shim("pacman")            # a package manager is there, notify-send and a sound player are not
        self.shim("sudo")
        done = self.sh(INSTALL, "--no-service", "--no-noctalia")     # packages allowed: it must only show the command
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn("sudo pacman -S --needed --noconfirm", done.stdout)
        self.assertIn("No terminal to ask for your password, so nothing was installed", done.stdout)
        self.assertEqual([c for c in self.calls() if c.startswith(("sudo", "pacman"))], [])

    def test_no_deps_never_asks_at_all(self):
        self.shim("pacman")
        self.shim("sudo")
        done = self.install("--no-service", "--no-noctalia")
        self.assertEqual(done.returncode, 0)
        self.assertNotIn("sudo", done.stdout)
        self.assertEqual([c for c in self.calls() if c.startswith(("sudo", "pacman"))], [])


if __name__ == "__main__":
    unittest.main()
