"""What HenCall needs from the system, and the package command that provides what is missing.

install.sh runs this and then the command it prints with sudo, so you are asked for your password.

    python3 -m hencall.deps [--popups]

--popups also asks for what the built-in popup and reminder strip need (not needed with the Noctalia plugin).
Exit status 0: nothing is missing. 10: prints the install command (without sudo). 11: this distribution's
package names are not known, so it prints what to add by hand.
"""

from __future__ import annotations

import shutil
import sys
from ctypes import CDLL

from .effects import player_name

NEEDS = {
    "notify": "notify-send (desktop notifications)",
    "sound": "an audio player: pw-play, paplay, ffplay or mpv",
    "gtk": "GTK 4 with its Python bindings (PyGObject)",
    "cairo": "the cairo support of PyGObject",
    "layer-shell": "gtk4-layer-shell with its introspection data",
}

# package manager -> (install command, packages per need)
MANAGERS = {
    "pacman": (["pacman", "-S", "--needed", "--noconfirm"], {
        "notify": ["libnotify"], "sound": ["pipewire-audio"], "gtk": ["python-gobject", "gtk4"],
        "cairo": ["python-cairo"], "layer-shell": ["gtk4-layer-shell"]}),
    "apt-get": (["apt-get", "install", "-y"], {
        "notify": ["libnotify-bin"], "sound": ["pipewire-bin"], "gtk": ["python3-gi", "gir1.2-gtk-4.0"],
        "cairo": ["python3-gi-cairo"], "layer-shell": ["libgtk4-layer-shell0", "gir1.2-gtk4layershell-1.0"]}),
    "dnf": (["dnf", "install", "-y"], {
        "notify": ["libnotify"], "sound": ["pipewire-utils"], "gtk": ["python3-gobject", "gtk4"],
        "cairo": ["python3-cairo"], "layer-shell": ["gtk4-layer-shell"]}),
}


def has_gtk() -> bool:
    try:
        import gi
        gi.require_version("Gtk", "4.0")
    except (ImportError, ValueError):
        return False
    return True


def has_cairo() -> bool:
    try:
        import cairo  # noqa: F401
        import gi
        gi.require_foreign("cairo")
    except ImportError:
        return False
    return True


def has_layer_shell() -> bool:
    try:
        import gi
        gi.require_version("Gtk4LayerShell", "1.0")
        CDLL("libgtk4-layer-shell.so.0")
    except (ImportError, ValueError, OSError):
        return False
    return True


def missing(popups: bool) -> list[str]:
    needs = []
    if shutil.which("notify-send") is None:
        needs.append("notify")
    if player_name() is None:
        needs.append("sound")
    if popups:
        needs += [name for name, there in (("gtk", has_gtk), ("cairo", has_cairo), ("layer-shell", has_layer_shell))
                  if not there()]
    return needs


def manager() -> str | None:
    return next((name for name in MANAGERS if shutil.which(name)), None)


def install_command(needs: list[str], name: str) -> list[str]:
    base, packages = MANAGERS[name]
    return base + [pkg for need in needs for pkg in packages[need]]


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    needs = missing("--popups" in argv)
    if not needs:
        return 0
    name = manager()
    if name is None:
        print("Please install these with your system's package manager:")
        for need in needs:
            print(f"  - {NEEDS[need]}")
        return 11
    print(" ".join(install_command(needs, name)))
    return 10


if __name__ == "__main__":
    sys.exit(main())
