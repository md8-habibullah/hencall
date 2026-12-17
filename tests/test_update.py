"""hencall update: finds the checkout it was installed from, looks at GitHub through git, pulls and installs again.
No test touches the network: git and the installer are replaced by fakes."""

import io
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from hencall import __version__, update

SRC = Path(__file__).resolve().parent.parent / "src"


class FakeGit:
    """Answers git commands from a table keyed by the first words, and remembers what it was asked."""

    def __init__(self, behind=0, version="9.9.9", dirty="", fetch=(0, ""), pull=(0, ""), upstream=(0, "origin/main")):
        self.calls = []
        self.answers = {
            ("git", "fetch"): fetch,
            ("git", "rev-parse"): upstream,
            ("git", "rev-list"): (0, str(behind)),
            ("git", "show"): (0, f'__version__ = "{version}"\n'),
            ("git", "status"): (0, dirty),
            ("git", "pull"): pull,
        }

    def __call__(self, argv, cwd):
        self.calls.append(argv)
        return self.answers[tuple(argv[:2])]


class FakeInstall:
    def __init__(self, code=0):
        self.calls, self.code = [], code

    def __call__(self, source, options):
        self.calls.append((source, options))
        return self.code


def checkout(root, link=False):
    """A folder that looks like a HenCall checkout, laid out as an installed copy or as a linked one."""
    root = Path(root)
    (root / "src" / "hencall").mkdir(parents=True)
    (root / ".git").mkdir()
    (root / "install.sh").write_text("#!/bin/sh\n")
    if link:
        return root, str(root / "src" / "hencall" / "update.py")
    share = root / "home" / "share" / "hencall"
    (share / "lib" / "hencall").mkdir(parents=True)
    (share / "source").write_text(f"{root}\n--no-service --no-deps\n")
    return root, str(share / "lib" / "hencall" / "update.py")


def run_main(**kwargs):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = update.main(**kwargs)
    return code, out.getvalue(), err.getvalue()


class FindSourceTests(unittest.TestCase):
    def test_a_copied_install_remembers_its_checkout_and_options(self):
        with tempfile.TemporaryDirectory() as tmp:
            root, package = checkout(tmp)
            source, options = update.find_source(package)
            self.assertEqual(source, root)
            self.assertEqual(options, ["--no-service"], "--no-deps is added by the update itself, never stored twice")

    def test_a_linked_install_is_its_own_checkout(self):
        with tempfile.TemporaryDirectory() as tmp:
            root, package = checkout(tmp, link=True)
            self.assertEqual(update.find_source(package), (root, ["--link"]))

    def test_a_deleted_checkout_says_how_to_get_it_again(self):
        with tempfile.TemporaryDirectory() as tmp:
            root, package = checkout(tmp)
            (root / "install.sh").unlink()
            with self.assertRaises(update.UpdateError) as caught:
                update.find_source(package)
            self.assertIn("git clone https://github.com/md8-habibullah/hencall.git", str(caught.exception))

    def test_a_copy_that_never_came_from_git(self):
        with tempfile.TemporaryDirectory() as tmp:
            package = Path(tmp) / "share" / "lib" / "hencall"
            package.mkdir(parents=True)
            with self.assertRaises(update.UpdateError) as caught:
                update.find_source(str(package / "update.py"))
            self.assertIn("nothing to pull", str(caught.exception))


class UpdateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root, self.package = checkout(self.tmp.name)

    def go(self, git, install=None, check=False):
        install = install or FakeInstall()
        return run_main(check=check, package_file=self.package, run=git, install=install), install

    def test_up_to_date_changes_nothing(self):
        git, install = FakeGit(behind=0), FakeInstall()
        (code, out, err), _ = self.go(git, install)
        self.assertEqual((code, err), (0, ""))
        self.assertIn(f"HenCall {__version__} is up to date", out)
        self.assertEqual(install.calls, [])
        self.assertNotIn(["git", "pull", "--ff-only", "--quiet"], git.calls)

    def test_check_reports_the_new_version_and_does_not_pull(self):
        git, install = FakeGit(behind=3, version="9.9.9"), FakeInstall()
        (code, out, _), _ = self.go(git, install, check=True)
        self.assertEqual(code, 0)
        self.assertIn("HenCall 9.9.9 is available", out)
        self.assertIn("hencall update", out)
        self.assertEqual(install.calls, [])
        self.assertFalse([c for c in git.calls if c[1] in ("pull", "status")])

    def test_changes_without_a_new_version_number_are_counted(self):
        git = FakeGit(behind=2, version=__version__)
        (_, out, _), _ = self.go(git, check=True)
        self.assertIn("2 new changes is available", out)

    def test_update_pulls_then_installs_with_the_remembered_options(self):
        git, install = FakeGit(behind=1), FakeInstall()
        (code, out, err), _ = self.go(git, install)
        self.assertEqual((code, err), (0, ""))
        self.assertIn("Updating to HenCall 9.9.9", out)
        self.assertIn(["git", "pull", "--ff-only", "--quiet"], git.calls)
        self.assertEqual(install.calls, [(self.root, ["--no-service"])])

    def test_the_installers_exit_code_is_the_result(self):
        (code, _, _), _ = self.go(FakeGit(behind=1), FakeInstall(code=3))
        self.assertEqual(code, 3)

    def test_changes_of_your_own_are_never_overwritten(self):
        git, install = FakeGit(behind=1, dirty=" M src/hencall/cli.py"), FakeInstall()
        (code, out, err), _ = self.go(git, install)
        self.assertEqual(code, 1)
        self.assertIn("changes of your own", err)
        self.assertEqual(install.calls, [])
        self.assertFalse([c for c in git.calls if c[1] == "pull"])

    def test_no_connection_is_one_plain_line(self):
        git = FakeGit(fetch=(128, "fatal: unable to access 'https://github.com/...': Could not resolve host"))
        (code, out, err), install = self.go(git)
        self.assertEqual((code, out), (1, ""))
        self.assertIn("could not reach GitHub", err)
        self.assertIn("Could not resolve host", err)
        self.assertEqual(install.calls, [])

    def test_a_pull_that_cannot_fast_forward_stops_before_installing(self):
        git = FakeGit(behind=1, pull=(128, "fatal: Not possible to fast-forward, aborting."))
        (code, _, err), install = self.go(git)
        self.assertEqual(code, 1)
        self.assertIn("fast-forward", err)
        self.assertEqual(install.calls, [])

    def test_a_checkout_with_no_remote_branch(self):
        (code, _, err), _ = self.go(FakeGit(upstream=(128, "fatal: no upstream configured")))
        self.assertEqual(code, 1)
        self.assertIn("follows no remote branch", err)

    def test_without_a_checkout_it_says_how_to_clone(self):
        with tempfile.TemporaryDirectory() as tmp:
            package = Path(tmp) / "share" / "lib" / "hencall"
            package.mkdir(parents=True)
            code, out, err = run_main(package_file=str(package / "update.py"), run=FakeGit(), install=FakeInstall())
        self.assertEqual((code, out), (1, ""))
        self.assertIn("git clone", err)


class PromiseTests(unittest.TestCase):
    """PRIVACY.md says HenCall makes no network connection of its own; the only way out is `hencall update`,
    through git. Keep it that way."""

    def test_no_module_opens_a_connection_except_the_local_socket(self):
        for path in SRC.glob("hencall/*.py"):
            text = path.read_text(encoding="utf-8")
            for banned in ("urllib", "http.client", "requests", "AF_INET", "ftplib", "smtplib"):
                self.assertNotIn(banned, text, f"{path.name} mentions {banned}")

    def test_update_is_the_only_module_that_runs_git(self):
        users = [p.name for p in SRC.glob("hencall/*.py") if '"git"' in p.read_text(encoding="utf-8")]
        self.assertEqual(users, ["update.py"])


if __name__ == "__main__":
    unittest.main()
