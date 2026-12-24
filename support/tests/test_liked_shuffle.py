"""Exercise timed shuffle against an isolated Liked library."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[2]

LIBRARY = """
import json
from pathlib import Path
import sys
import time

assert sys.argv[1:] == ['likes', '--shuffle']
names = Path(__file__).with_suffix('.likes').read_text().split()
time.sleep(0.05)
print(json.dumps({'error': '', 'items': [
    {'path': '/' + name, 'video': name.endswith('.mp4')} for name in names
]}))
"""

SHELL = """
import QtQuick
import Quickshell
import Quickshell.Io
import "./luciddocks"

ShellRoot {
    id: fixture
    property var picks: []
    property int step: 0
    property bool failed: false
    property double lockedAt: 0
    property double resumedAt: 0

    FileView {
        id: library
        path: Qt.resolvedUrl("luciddocks/wallpaper-library.likes")
    }

    LikedShuffle {
        id: shuffle
        currentPath: "/alpha.jpg"
        allowVideo: false
        onChosen: path => {
            if (path === currentPath || path.endsWith(".mp4")) fixture.fail("Ineligible wallpaper: " + path)
            fixture.picks.push(path)
            currentPath = path
        }
    }

    function fail(reason) {
        failed = true
        console.error(reason)
        Qt.quit()
    }

    Timer {
        interval: 30
        repeat: true
        running: true
        onTriggered: {
            if (shuffle.busy) return
            switch (fixture.step) {
            case 0:
                shuffle.pick()
                break
            case 1:
                if (fixture.picks.length !== 1 || shuffle.minutes !== 0) return fixture.fail("One-off shuffle")
                shuffle.pick()
                break
            case 2:
                if (fixture.picks.length !== 2 || fixture.picks[0] === fixture.picks[1]) return fixture.fail("Repeated before trying all likes")
                shuffle.previous()
                break
            case 3:
                if (fixture.picks[2] !== fixture.picks[0] || shuffle.clock.running) return fixture.fail("Manual previous")
                shuffle.pick()
                break
            case 4:
                if (fixture.picks[3] !== fixture.picks[1] || shuffle.clock.running) return fixture.fail("Manual forward")
                fixture.picks.splice(2)
                shuffle.start(0)
                if (shuffle.minutes !== 0) return fixture.fail("Accepted invalid interval")
                shuffle.start(5)
                shuffle.stop()
                break
            case 5:
                if (fixture.picks.length !== 2 || shuffle.minutes !== 0) return fixture.fail("Stopped request picked a wallpaper")
                shuffle.start(10)
                shuffle.currentPath = "/outside.jpg"
                break
            case 6:
                if (fixture.picks.length !== 2 || shuffle.minutes !== 10) return fixture.fail("Manual selection lost")
                fixture.resumedAt = shuffle.deadline
                shuffle.pick()
                shuffle.clock.interval = 10 // The old deadline expires during the shortcut read.
                break
            case 7:
                if (fixture.picks.length !== 3 || shuffle.deadline <= fixture.resumedAt || shuffle.clock.interval !== shuffle.period || !shuffle.clock.running) return fixture.fail("Shortcut did not reset timer")
                fixture.picks.pop()
                shuffle.start(1)
                shuffle.galleryEnabled = false
                break
            case 8:
                if (fixture.picks.length !== 2 || shuffle.minutes !== 0) return fixture.fail("Turning off gallery did not stop rotation")
                shuffle.galleryEnabled = true
                shuffle.start(1)
                break
            case 9:
                if (fixture.picks.length !== 3 || shuffle.minutes !== 1) return fixture.fail("Rotation did not pick immediately")
                // Lock partway through a shortened interval, with a pick in flight.
                if (!fixture.lockedAt) fixture.lockedAt = Date.now()
                if (Date.now() - fixture.lockedAt < 250) return
                shuffle.pick()
                Lockscreen.arming = true
                fixture.lockedAt = Date.now()
                break
            case 10:
                if (fixture.picks.length !== 3 || shuffle.clock.running || !shuffle.minutes)
                    return fixture.fail("Lock did not pause shuffle and discard pending pick")
                shuffle.pick()
                break
            case 11:
                if (fixture.picks.length !== 3) return fixture.fail("Picked while arming")
                Lockscreen.arming = false
                Lockscreen.locked = true
                shuffle.pick()
                break
            case 12:
                if (fixture.picks.length !== 3) return fixture.fail("Picked before secure lock")
                Lockscreen.secure = true
                shuffle.previous()
                break
            case 13:
                if (fixture.picks.length !== 4 || shuffle.clock.running) return fixture.fail("Locked previous")
                shuffle.pick()
                break
            case 14:
                if (Date.now() - fixture.lockedAt < 950) return
                if (fixture.picks.length !== 5 || fixture.picks[4] !== fixture.picks[2] || shuffle.clock.running)
                    return fixture.fail("Locked forward or paused timer")
                fixture.picks.splice(3)
                Lockscreen.secure = false
                Lockscreen.locked = false
                fixture.resumedAt = Date.now()
                if (!shuffle.clock.running || shuffle.clock.interval >= 650 || shuffle.clock.interval < 1)
                    return fixture.fail("Did not resume remaining time")
                break
            case 15:
                if (fixture.picks.length === 3) return
                if (fixture.picks.length !== 4 || Date.now() - fixture.resumedAt < 100 || shuffle.clock.interval !== 800)
                    return fixture.fail("Incorrect next tick or repeat interval")
                Lockscreen.locked = true
                shuffle.stop()
                Lockscreen.locked = false
                if (shuffle.minutes || shuffle.clock.running) return fixture.fail("Unlock restarted stopped rotation")
                shuffle.start(1)
                break
            case 16:
                library.setText(shuffle.currentPath.slice(1))
                // Advance the real timer without waiting an entire minute.
                shuffle.clock.interval = 10
                break
            default:
                if (shuffle.minutes) return
                if (!shuffle.message || fixture.picks.length !== 5)
                    return fixture.fail("Rotation failed to stop with only one liked wallpaper")
                if (!fixture.failed) console.log("LIKED SHUFFLE PASSED")
                Qt.quit()
            }
            ++fixture.step
        }
    }

    Timer { interval: 5500; running: true; onTriggered: fixture.fail("Shuffle timed out") }
}
"""


class ShuffleShortcutTests(unittest.TestCase):
    def test_shortcut_and_upgrade_preserve_existing_bindings(self):
        shipped = ROOT / "support/hypr/keybinds.json"
        bindings = json.loads(shipped.read_text())["binds"]
        matches = [b for b in bindings if b["keys"] == "SUPER + SHIFT + B"]
        self.assertEqual(len(matches), 1)
        self.assertEqual(matches[0]["cmd"], "qs ipc call launcher shuffle")
        self.assertEqual(matches[0]["id"], "wallpaper-shuffle")
        self.assertTrue(matches[0].get("opts", {}).get("locked"))
        for key, action in (("comma", "previousWallpaper"), ("period", "shuffle")):
            binding, = [b for b in bindings if b["keys"] == "SUPER + ALT + " + key]
            self.assertEqual(binding["cmd"], "qs ipc call launcher " + action)
            self.assertTrue(binding.get("opts", {}).get("locked"))
            self.assertIn(binding["id"], (ROOT / "install.sh").read_text())
        self.assertIn("wallpaper-shuffle", (ROOT / "install.sh").read_text())
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "keybinds.json"
            for initial in ([], [{"id": "custom", "keys": "Shift + B + Super", "enabled": False}]):
                path.write_text(json.dumps({"binds": initial}))
                for _ in range(2):
                    subprocess.run(["python3", ROOT / "support/hypr/scripts/stage-keybinds.py",
                                    path, shipped, "wallpaper-shuffle"], check=True, capture_output=True)
                rows = json.loads(path.read_text())["binds"]
                self.assertEqual([b for b in rows if b["id"] == "wallpaper-shuffle"], [] if initial else matches)
                self.assertEqual(rows[:len(initial)], initial)


@unittest.skipUnless(shutil.which("qs"), "requires QuickShell")
class LikedShuffleTests(unittest.TestCase):
    def test_rotation_excludes_current_and_disabled_video(self):
        with tempfile.TemporaryDirectory() as folder:
            home = Path(folder)
            docks = home / "luciddocks"
            docks.mkdir()
            component = ROOT / "luciddocks" / "LikedShuffle.qml"
            if component.is_file():
                (docks / component.name).write_text(component.read_text().replace("60000", "800").replace(
                    "id: shuffle", "id: shuffle\n    property alias clock: rotation", 1))
            (docks / "wallpaper-library.py").write_text(LIBRARY)
            (docks / "wallpaper-library.likes").write_text("alpha.jpg beta.jpg gamma.jpg video.mp4")
            (home / "shell.qml").write_text(SHELL)
            (home / "Lockscreen.qml").write_text(
                "pragma Singleton\nimport QtQuick\nQtObject { property bool arming: false; property bool locked: false; property bool secure: false }\n")
            (home / "I18n.qml").write_text(
                "pragma Singleton\nimport QtQuick\nQtObject { function tr(text) { return text } }\n")
            env = dict(os.environ, HOME=folder, XDG_RUNTIME_DIR=folder, XDG_CACHE_HOME=folder,
                       XDG_CONFIG_HOME=folder, QT_QPA_PLATFORM="offscreen")
            result = subprocess.run(["qs", "-p", home], env=env, capture_output=True, text=True, timeout=8)
            output = result.stderr + result.stdout
            self.assertEqual(result.returncode, 0, output)
            self.assertIn("LIKED SHUFFLE PASSED", output)
