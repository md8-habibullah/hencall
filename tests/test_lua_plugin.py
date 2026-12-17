"""The Noctalia plugin's Luau code, run under plain Lua 5.4 against a stand-in for the plugin runtime
(tests/lua/stub.lua): the bar slot and its ticking, the popup cards, every panel tab and button, and the service.
Skipped where `lua5.4` is not installed. Luau is a superset of what these files use."""

import os
import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LUA = shutil.which("lua5.4") or shutil.which("lua")


@unittest.skipUnless(LUA, "no Lua interpreter")
class PluginTests(unittest.TestCase):
    def run_script(self, name):
        env = {**os.environ, "HENCALL_PLUGIN_DIR": str(ROOT / "integrations" / "noctalia" / "hencall")}
        out = subprocess.run([LUA, str(ROOT / "tests" / "lua" / name)], capture_output=True, text=True, env=env, cwd=ROOT)
        self.assertEqual(out.returncode, 0, out.stdout[-1500:] + out.stderr)
        self.assertIn("PASSED", out.stdout)

    def test_bar_and_popup(self):
        self.run_script("bar_test.lua")

    def test_panel(self):
        self.run_script("panel_test.lua")

    def test_service(self):
        self.run_script("service_test.lua")


if __name__ == "__main__":
    unittest.main()
