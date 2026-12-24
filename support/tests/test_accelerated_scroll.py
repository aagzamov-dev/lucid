"""Validate shipped accelerated scroll bindings and their installer upgrade."""

import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[2]
BINDINGS = {
    "scroll-fast-up": ("up", -1, True),
    "scroll-fast-down": ("down", 1, True),
}


class AcceleratedScrollTest(unittest.TestCase):
    def test_defaults_bind_both_directions_and_repeat_arrows(self):
        defaults = json.loads((ROOT / "support/hypr/keybinds.json").read_text())
        self.assertFalse(any(b["id"].startswith(("scroll-wheel-", "scroll-page-")) for b in defaults["binds"]))
        for bind_id, (key, direction, repeating) in BINDINGS.items():
            with self.subTest(bind_id=bind_id):
                matches = [bind for bind in defaults["binds"] if bind["id"] == bind_id]
                self.assertEqual(len(matches), 1)
                bind = matches[0]
                self.assertEqual(bind["keys"], f"ALT + {key}")
                self.assertEqual(bind["category"], "Windows")
                self.assertEqual(bind["type"], "lua")
                self.assertEqual(bind["lua"], f'function() return require("modules.accelerated_scroll").scroll({direction}) end')
                self.assertEqual(bind.get("opts", {}).get("repeating", False), repeating)

    def test_installer_adds_free_shortcuts_and_keeps_custom_ones(self):
        # Read the whole command in case the installer wraps its arguments.
        installer = (ROOT / "install.sh").read_text().replace("\\\n", " ")
        command = next(line.strip().split("||", 1)[0] for line in installer.splitlines()
                       if line.strip().startswith('python3 "$SRC/support/hypr/scripts/stage-keybinds.py"'))
        original = [
            {"id": "scroll-fast-up", "keys": "ALT + Home", "cmd": "custom"},
            {"id": "custom", "keys": "mouse_down+ctrl+super", "enabled": False},
        ]
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "keybinds.json"
            path.write_text(json.dumps({"binds": original}))
            env = {**os.environ, "SRC": str(ROOT), "LUCID_DIR": directory}
            for _ in range(2):
                subprocess.run(["bash", "-c", command], env=env, check=True, capture_output=True)
                binds = json.loads(path.read_text())["binds"]
                self.assertEqual(binds[:2], original)
                added = [bind["id"] for bind in binds[2:] if bind["id"] in BINDINGS]
                self.assertCountEqual(added, ["scroll-fast-down"])
