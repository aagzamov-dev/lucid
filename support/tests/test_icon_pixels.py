"""Exercise the real icon and jelly animation without a running desktop."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
RUNNER = shutil.which("qmltestrunner") or "/usr/lib/qt6/bin/qmltestrunner"


class IconPixelsTest(unittest.TestCase):
    @unittest.skipUnless(Path(RUNNER).is_file(), "Qt Quick Test unavailable")
    def test_icon_at_rest_and_in_motion(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            module = root / "qs"
            module.mkdir()
            (module / "qmldir").write_text("module qs\nsingleton Theme 1.0 Theme.qml\n")
            (module / "Theme.qml").write_text("""pragma Singleton
import QtQuick
QtObject {
    property real jelly: 1
    property real motionScale: 1
    property bool paletteSwap: false
    property color text: "white"
    property int durFastEffects: 100
    property int durDefaultEffects: 100
    property var curveEffects: [0.2, 0, 0, 1, 1, 1]
    function dp(px) { return px; }
}
""")
            for path in ("Jelly.qml", "lucidui/Icon.qml", "lucidui/SymbolPaths.js"):
                (root / Path(path).name).symlink_to(ROOT / path)
            (root / "tst_Icon.qml").write_text("""import QtQuick
import QtTest

Item {
    id: group
    width: 100
    height: 40
    readonly property bool jellyWobbling: spring.wobbling
    transform: Jelly { id: spring; target: group }
    Icon { id: icon; name: "volume_down"; size: 17 }

    TestCase {
        name: "IconPixels"
        when: windowShown
        function test_pixels() {
            const artwork = icon.children[0];
            const ratio = icon.Screen.devicePixelRatio;
            for (const size of [16, 17, 19, 24]) {
                icon.size = size;
                compare(icon.width, size);
                compare(icon.height, size);
                fuzzyCompare(artwork.width * ratio, Math.round(size * ratio), 0.001);
                fuzzyCompare(artwork.height * ratio, Math.round(size * ratio), 0.001);
                compare(artwork.layer.textureSize.width, Math.round(size * ratio));
                verify(artwork.boundingRect.width > 0 && artwork.boundingRect.width <= artwork.width);
                verify(artwork.layer.enabled);
                verify(!artwork.layer.smooth);
            }
        }
        function test_motion() {
            const artwork = icon.children[0];
            spring.kick(0.1);
            tryVerify(() => spring.yScale !== 1);
            verify(artwork.layer.smooth);
            tryCompare(spring, "wobbling", false);
            compare(spring.yScale, 1);
            verify(!artwork.layer.smooth);
            group.scale = 1.25;
            verify(artwork.layer.smooth);
            verify(artwork.layer.textureSize.width >= icon.width * 1.25 * icon.Screen.devicePixelRatio);
            group.scale = 1;
            verify(!artwork.layer.smooth);
        }
    }
}
""")
            for scale in ("1", "1.2", "1.25", "1.5", "2"):
                with self.subTest(scale=scale):
                    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", QT_QUICK_BACKEND="software",
                               QT_SCALE_FACTOR=scale)
                    subprocess.run([RUNNER, "-input", root, "-import", root], env=env,
                                   check=True, timeout=15)
