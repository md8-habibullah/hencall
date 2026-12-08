"""Which packages the installer asks for."""

import io
import unittest
from contextlib import redirect_stdout
from unittest import mock

from tests import test_engine  # noqa: F401  (puts src on the path)
from hencall import deps


class DependencyTests(unittest.TestCase):
    def check(self, argv, there=(), commands=("pacman",)):
        """`there` = what is already installed."""
        have = lambda name: (lambda: name in there)
        which = lambda name: f"/usr/bin/{name}" if name in commands or (name == "notify-send" and "notify" in there) else None
        out = io.StringIO()
        with mock.patch.object(deps.shutil, "which", side_effect=which), \
                mock.patch.object(deps, "player_name", return_value="pw-play" if "sound" in there else None), \
                mock.patch.object(deps, "has_gtk", have("gtk")), mock.patch.object(deps, "has_cairo", have("cairo")), \
                mock.patch.object(deps, "has_layer_shell", have("layer-shell")), redirect_stdout(out):
            return deps.main(argv), out.getvalue().strip()

    def test_nothing_missing(self):
        self.assertEqual(self.check(["--popups"], there=("notify", "sound", "gtk", "cairo", "layer-shell")), (0, ""))

    def test_the_popup_libraries_are_not_asked_for_with_the_plugin(self):
        self.assertEqual(self.check([], there=("notify", "sound")), (0, ""))

    def test_only_what_is_missing(self):
        self.assertEqual(self.check(["--popups"], there=("notify", "sound", "gtk", "cairo")),
                         (10, "pacman -S --needed --noconfirm gtk4-layer-shell"))

    def test_each_distribution_has_its_own_names(self):
        code, out = self.check(["--popups"], commands=("apt-get",))
        self.assertEqual(code, 10)
        self.assertEqual(out, "apt-get install -y libnotify-bin pipewire-bin python3-gi gir1.2-gtk-4.0 "
                              "python3-gi-cairo libgtk4-layer-shell0 gir1.2-gtk4layershell-1.0")
        code, out = self.check(["--popups"], commands=("dnf",))
        self.assertEqual(out, "dnf install -y libnotify pipewire-utils python3-gobject gtk4 python3-cairo gtk4-layer-shell")

    def test_an_unknown_distribution_is_told_what_to_add(self):
        code, out = self.check([], commands=())
        self.assertEqual(code, 11)
        self.assertIn("notify-send", out)
        self.assertNotIn("sudo", out)


if __name__ == "__main__":
    unittest.main()
