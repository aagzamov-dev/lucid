"""Exercise the Game Mode policy without a compositor, devices or live apps."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "lucidbar"))
import game_mode as mode


class GameModeTests(unittest.TestCase):
    def test_steam_games_not_client_or_titles(self):
        for app in ("steam", "steamwebhelper", "steam_app_0", "steam_app_123-other", "firefox"):
            self.assertFalse(mode.match({"class": app, "title": "Stellar Blade"}, ["@steam", "@stellar"]))
        self.assertEqual(mode.match({"initialClass": "steam_app_123"}, ["@steam"]), "@steam")
        self.assertFalse(mode.match({"class": "steam_app_123"}, []))
        self.assertEqual(mode.match({"class": "SB-Win64-Shipping.exe"}, ["@stellar"]), "@stellar")
        self.assertEqual(mode.match({"class": "Other.EXE"}, ["other.exe"]), "other.exe")
        self.assertFalse(mode.match({"class": "other.exe.bak"}, ["other.exe"]))

    def test_native_steam_game_and_runtime(self):
        with tempfile.TemporaryDirectory() as tmp:
            proc = Path(tmp)
            (proc / "77").mkdir()
            exe = proc / "77/exe"
            window = {"class": "NativeGame", "pid": 77}
            exe.symlink_to("/mnt/games/SteamLibrary/steamapps/common/My Game/bin/MyGame")
            self.assertEqual(mode.match(window, ["@steam"], proc), "@steam")
            self.assertFalse(mode.match(window, [], proc))
            exe.unlink()
            exe.symlink_to("/home/u/Steam/steamapps/common/Proton 11/files/bin/wine")
            self.assertFalse(mode.match(window, ["@steam"], proc))

    def test_nested_lexar_identity(self):
        with tempfile.TemporaryDirectory() as tmp:
            proc = Path(tmp)
            for pid in range(2, 6):
                folder = proc / str(pid)
                folder.mkdir()
                (folder / "status").write_text(f"PPid:\t{pid - 1}\n")
                (folder / "cmdline").write_bytes(b"/usr/bin/bwrap\0")
            window = {"class": "org.freedesktop.Xwayland", "pid": 5}
            self.assertFalse(mode.match(window, ["@stellar", "org.freedesktop.xwayland"], proc))
            args = proc / "2/cmdline"
            prefix = b"python3\0-I\0/home/user/.local/bin/lexar-game\0/mnt/games/Games/"
            args.write_bytes(prefix + b"Stellar Blade/Stellar Blade/SB.exe\0")
            self.assertEqual(mode.match(window, ["@stellar"], proc), "@stellar")
            args.write_bytes(prefix + b"Star Quest/Game/Quest.exe\0")
            self.assertFalse(mode.match(window, ["@stellar"], proc))
            self.assertEqual(mode.match(window, ["@lexar:star quest"], proc), "@lexar:star quest")
            args.unlink()
            self.assertFalse(mode.match(window, ["@stellar"], proc))

    def test_lua_round_trip(self):
        subprocess.run(["lua", str(ROOT / "support/tests/game_mode.lua")],
                       cwd=ROOT, check=True)

    def test_session_and_recovery(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(mode, "hyprctl") as ctl:
            marker = Path(tmp) / "lucid-gamemode"
            ctl.side_effect = lambda *args: json.dumps({"class": "steam_app_4", "fullscreen": 2}) if "activewindow" in args else "ok"
            run = lambda action: mode.update(action, ["@steam"], marker, "session")
            self.assertFalse(run("focus")["enabled"])
            self.assertFalse(ctl.called)
            self.assertTrue(run("on")["prioritized"])
            self.assertTrue(marker.exists())
            self.assertFalse(mode.update("status", [], marker, "other")["enabled"])
            self.assertFalse(mode.update("focus", [], marker, "session")["prioritized"])
            ctl.side_effect = RuntimeError("compositor unavailable")
            with self.assertRaises(RuntimeError):
                run("off")
            self.assertTrue(marker.exists())
            ctl.side_effect = None
            ctl.return_value = "ok"
            self.assertFalse(run("off")["enabled"])
            self.assertFalse(marker.exists())
            with self.assertRaises(RuntimeError):
                ctl.side_effect = RuntimeError("compositor unavailable")
                run("on")
            self.assertFalse(marker.exists())


if __name__ == "__main__":
    unittest.main()
