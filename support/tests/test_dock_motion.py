"""Dock animation geometry tests independent of the compositor."""
import os
import shutil
import subprocess
import tempfile
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[2]


class DockMotionTests(unittest.TestCase):
    def test_window_geometry_on_offset_outputs_and_reverse_path(self):
        path = ROOT / "luciddocks/DockMotion.js"
        source = path.read_text() if path.exists() else ""
        checks = """
const assert = require('node:assert/strict');
const screen = {x: -1440, y: 200, width: 1440, height: 900};
const windowRect = {x: -1290, y: 250, width: 1000, height: 720};
const rect = panelRect(windowRect, screen, 1440, 900, 36);
assert.deepEqual(rect, {x: 150, y: 86, width: 1000, height: 720});
assert.equal(panelRect({...windowRect, x: 1500}, screen, 1440, 900, 36), null);
assert.equal(panelRect({...windowRect, width: 0}, screen, 1440, 900, 36), null);
const tile = {x: 880, y: 838, width: 70, height: 41};
assert.deepEqual(interpolateRect(rect, tile, 0), rect);
assert.deepEqual(interpolateRect(rect, tile, 1), tile);
assert.deepEqual(interpolateRect(tile, rect, 1), rect);
const full = {x:0, y:0, width:1440, height:900};
const mid = interpolateRect(full, tile, 0.5);
assert(mid.y + mid.height < tile.y, "keep the dock visible while the window shrinks");
assert(mid.y + mid.height / 2 > full.height / 2);
assert.deepEqual(mid, interpolateRect(tile, full, 0.5));
"""
        subprocess.run(["node", "-e", source.replace(".pragma library", "") + checks], check=True, cwd=ROOT)

    def test_flight_releases_capture_in_both_directions(self):
        runner = shutil.which("qmltestrunner") or "/usr/lib/qt6/bin/qmltestrunner"
        if not Path(runner).is_file():
            self.skipTest("qmltestrunner is unavailable")
        with tempfile.TemporaryDirectory(prefix="lucid-dock-motion-") as directory:
            root = Path(directory)
            for name in ("DockMotion.js", "DockWindowMotion.qml"):
                shutil.copyfile(ROOT / "luciddocks" / name, root / name)
            module = root / "qs"
            module.mkdir()
            (module / "qmldir").write_text("module qs\nsingleton Theme 1.0 Theme.qml\n")
            (module / "Theme.qml").write_text(
                "pragma Singleton\nimport QtQuick\nQtObject { function ms(n) { return n / 4; } }\n"
            )
            wayland = root / "Quickshell" / "Wayland"
            wayland.mkdir(parents=True)
            (wayland / "qmldir").write_text("module Quickshell.Wayland\nScreencopyView 1.0 ScreencopyView.qml\n")
            (wayland / "ScreencopyView.qml").write_text("""
import QtQuick
Rectangle {
    property var captureSource: null
    property bool live: false
    property bool hasContent: captureSource?.renderable ?? false
    property size sourceSize: Qt.size(1600, 1000)
    signal stopped()
}
""")
            (root / "tst_Motion.qml").write_text("""
import QtQuick
import QtTest

Item {
    id: item
    width: 900
    height: 700
    DockWindowMotion { id: motion }
    SignalSpy { id: completion; target: motion; signalName: "finished" }
    SignalSpy { id: release; target: motion; signalName: "releaseRestore" }
    property var thumbnail: null
    property bool prepared: false
    property bool renderable: true

    TestCase {
        name: "DockMotion"
        when: windowShown

        function test_both_directions() {
            const windowRect = Qt.rect(100, 50, 700, 500);
            const tile = Qt.rect(730, 640, 70, 41);
            verify(motion.capture(item, true, (result, sharp) => {
                thumbnail = result;
                prepared = sharp && motion.prepare("0x123", windowRect, false);
            }));
            tryCompare(item, "prepared", true);
            verify(thumbnail !== null, "minimize creates a separate small thumbnail");
            compare(motion.captureSize, Qt.size(1600, 1000));
            motion.play(() => tile);
            tryCompare(completion, "count", 1);
            compare(completion.signalArguments[0][0], "0x123");
            compare(completion.signalArguments[0][1], false);
            compare(motion.hasCapture, false);

            prepared = false;
            verify(motion.primeRestore(item, "0x123"));
            tryCompare(motion, "hasCapture", true);
            compare(motion.active, false, "press must not restore the window");
            verify(motion.consumeRestore("0x123", sharp => {
                prepared = sharp && motion.prepare("0x123", tile, true);
            }));
            tryCompare(item, "prepared", true);
            compare(motion.captureSize, Qt.size(1600, 1000));
            compare(motion.holdsDock, true);
            motion.play(() => windowRect, true);
            compare(motion.holdsDock, false, "hide starts with expansion for an overlapping restore");
            tryCompare(release, "count", 1);
            compare(motion.progress, 1);
            compare(motion.holdsDock, false);
            compare(motion.hasCapture, true);
            compare(completion.count, 1);
            release.signalArguments[0][1]();
            tryCompare(completion, "count", 2);
            compare(completion.signalArguments[1][0], "0x123");
            compare(completion.signalArguments[1][1], true);
            compare(motion.hasCapture, false);
        }

        function test_restore_handoff_is_bounded() {
            release.clear();
            const tile = Qt.rect(730, 640, 70, 41);
            verify(motion.primeRestore(item, "0x124"));
            verify(motion.consumeRestore("0x124", sharp => {
                verify(sharp && motion.prepare("0x124", tile, true));
                motion.play(() => Qt.rect(100, 50, 700, 500));
                compare(motion.holdsDock, true, "a restore clear of the dock keeps the existing hold");
            }));
            tryCompare(release, "count", 1);
            tryCompare(motion, "active", false);
            compare(release.count, 1, "timeout must not send a second unhide");
            compare(motion.hasCapture, false);
        }

        function test_early_tap_and_canceled_press() {
            let consumed = false;
            verify(motion.primeRestore(item, "0x123"));
            verify(motion.consumeRestore("0x123", sharp => { consumed = sharp; }));
            tryVerify(() => consumed);
            compare(motion.captureSource, null);

            verify(motion.primeRestore(item, "0x123"));
            motion.cancelRestoreCapture("0x123");
            verify(!motion.consumeRestore("0x123", () => fail("canceled capture was reused")));
            compare(motion.captureSource, null);

            verify(motion.primeRestore(item, "0x123"));
            tryCompare(motion, "hasCapture", true);
            tryCompare(motion, "captureSource", null);
            verify(!motion.consumeRestore("0x123", () => fail("expired capture was reused")));
        }

        function test_unavailable_capture_releases_the_dock() {
            let timedOut = false;
            item.renderable = false;
            verify(motion.capture(item, false, (result, sharp) => {
                compare(result, null);
                compare(sharp, false);
                timedOut = true;
            }));
            verify(!motion.capture(item, true, () => fail("only one flight capture can run per dock")));
            motion.captureSource = null; // The Wayland surface disappeared before the deadline.
            verify(!motion.capture(item, true, () => fail("the pending callback must finish first")));
            tryVerify(() => timedOut);
            compare(motion.captureSource, null);
            compare(motion.active, false);
            item.renderable = true;
        }
    }
}
""")
            env = {**os.environ, "QT_QPA_PLATFORM": "offscreen", "QT_QUICK_BACKEND": "software"}
            subprocess.run([runner, "-input", str(root), "-import", str(root)], env=env, check=True, cwd=ROOT)
