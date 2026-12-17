"""hencall update: bring an installed HenCall up to date.

HenCall never looks for updates by itself and makes no network connection of its own. When you type
`hencall update` it asks GitHub through `git`, inside the checkout you installed from, pulls what is new
and runs that checkout's installer again with the same options. `hencall update --check` only looks.

Everything that touches the outside (git, the installer) goes through two small functions passed in by the
caller, so the logic here is tested without a network.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

from . import __version__

CLONE_COMMANDS = ("git clone https://github.com/md8-habibullah/hencall.git\n"
                  "    cd hencall && ./install.sh")

Runner = Callable[[list[str], Path], tuple[int, str]]
Installer = Callable[[Path, list[str]], int]


class UpdateError(Exception):
    """Something to show as one plain line."""


def run_git(argv: list[str], cwd: Path) -> tuple[int, str]:
    """Run a command, return (exit code, its output). Never asks for a password: no terminal prompt."""
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "LC_ALL": "C"}
    try:
        done = subprocess.run(argv, cwd=cwd, env=env, capture_output=True, text=True, timeout=90)
    except (OSError, subprocess.TimeoutExpired) as err:
        return 1, str(err)
    return done.returncode, (done.stdout + done.stderr).strip()


def run_installer(source: Path, options: list[str]) -> int:
    """Run the installer of the updated checkout. No system packages (so no password prompt): `hencall doctor`,
    which the installer ends with, names anything the new version needs."""
    return subprocess.call(["bash", str(source / "install.sh"), "--no-deps", *options], cwd=source)


def find_source(package_file: str = __file__) -> tuple[Path, list[str]]:
    """The checkout this copy came from, and the installer options it was installed with."""
    here = Path(package_file).resolve()
    prefix = here.parents[2]            # <share>/lib/hencall/update.py, or <checkout>/src/hencall/update.py
    note = prefix / "source"
    if note.is_file():                  # a copied install: install.sh wrote down where it came from
        lines = note.read_text(encoding="utf-8", errors="replace").splitlines()
        source = Path(lines[0].strip()) if lines and lines[0].strip() else None
        options = lines[1].split() if len(lines) > 1 else []
        if source is not None and (source / ".git").exists() and (source / "install.sh").is_file():
            return source, [o for o in options if o != "--no-deps"]
        raise UpdateError(f"the folder this was installed from ({source}) is gone or is not a git checkout.\n"
                          f"Get it again:\n    {CLONE_COMMANDS}")
    if (prefix / ".git").exists() and (prefix / "install.sh").is_file():   # a linked install runs from the checkout
        return prefix, ["--link"]
    raise UpdateError("this copy was not installed from a git checkout, so there is nothing to pull.\n"
                      f"Get the latest:\n    {CLONE_COMMANDS}")


def _version_in(text: str) -> str | None:
    found = re.search(r'__version__\s*=\s*"([^"]+)"', text)
    return found.group(1) if found else None


def look(source: Path, run: Runner = run_git) -> tuple[int, str | None]:
    """Ask GitHub what is new: (how many changes are waiting, the version they make)."""
    code, out = run(["git", "fetch", "--quiet", "origin"], source)
    if code != 0:
        raise UpdateError(f"could not reach GitHub: {out or 'git fetch failed'}")
    code, _ = run(["git", "rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}"], source)
    if code != 0:
        raise UpdateError(f"the checkout in {source} follows no remote branch, so there is nothing to compare with")
    code, count = run(["git", "rev-list", "--count", "HEAD..@{u}"], source)
    if code != 0 or not count.strip().isdigit():
        raise UpdateError("could not compare with GitHub")
    code, text = run(["git", "show", "@{u}:src/hencall/__init__.py"], source)
    return int(count), (_version_in(text) if code == 0 else None)


def main(check: bool = False, package_file: str = __file__, run: Runner = run_git,
         install: Installer = run_installer) -> int:
    try:
        source, options = find_source(package_file)
        waiting, newer = look(source, run)
        if waiting == 0:
            print(f"HenCall {__version__} is up to date.")
            return 0
        what = f"HenCall {newer}" if newer and newer != __version__ else f"{waiting} new change{'s' * (waiting != 1)}"
        if check:
            print(f"{what} is available (you have {__version__}). Update with: hencall update")
            return 0
        code, dirty = run(["git", "status", "--porcelain", "--untracked-files=no"], source)
        if code != 0 or dirty:
            raise UpdateError(f"{source} has changes of your own. Save or undo them there, then run this again.")
        print(f"Updating to {what} ...")
        code, out = run(["git", "pull", "--ff-only", "--quiet"], source)
        if code != 0:
            raise UpdateError(f"could not pull the new version: {out or 'git pull failed'}")
        return install(source, options)
    except UpdateError as err:
        print(f"hencall update: {err}", file=sys.stderr)
        return 1
