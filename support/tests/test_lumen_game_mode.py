import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[2]
QUICKSHELL = shutil.which("quickshell") or shutil.which("qs")
SHELL = """
import QtQuick
import Quickshell
import Quickshell.Io

ShellRoot {
    id: fixture
    settings.watchFiles: false
    readonly property string marker: Quickshell.env("XDG_RUNTIME_DIR") + "/lucid-gamemode"
    LumenGameMode { id: mode }
    Process {
        id: markerWriter
    }
    Timer {
        property int step: 0
        property var contents: ["local-session", "old-session", "local-session",
                                null, "local-session", ""]
        interval: 400
        repeat: true
        running: true
        onTriggered: {
            const expected = step === 0 ? Quickshell.env("LUMEN_TEST_START_ENABLED") === "1"
                                        : step === 1 || step === 3 || step === 5;
            if (mode.enabled !== expected) {
                console.error("step " + step + ": expected Game Mode " + expected);
                Qt.exit(1);
            } else if (step === contents.length) {
                console.log("LUMEN GAME MODE PASSED");
                Qt.quit();
            } else {
                const content = contents[step++];
                markerWriter.command = content === null ? ["unlink", fixture.marker]
                    : ["python3", "-c", "from pathlib import Path; import sys; Path(sys.argv[1]).write_text(sys.argv[2])",
                       fixture.marker, content];
                markerWriter.running = true;
            }
        }
    }
}
"""


@unittest.skipUnless(QUICKSHELL, "Quickshell unavailable")
class LumenGameModeTest(unittest.TestCase):
    def test_marker_creation_replacement_and_removal(self):
        self.run_fixture()

    def test_existing_marker_is_read_on_startup(self):
        self.run_fixture(start_enabled=True)

    def run_fixture(self, start_enabled=False):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for name in ("runtime", "config", "state", "cache", "data"):
                (root / name).mkdir(mode=0o700)
            if start_enabled:
                (root / "runtime/lucid-gamemode").write_text("local-session")
            shutil.copyfile(ROOT / "lucidlumen/LumenGameMode.qml", root / "LumenGameMode.qml")
            (root / "shell.qml").write_text(SHELL)
            env = dict(os.environ, HOME=directory, XDG_RUNTIME_DIR=str(root / "runtime"),
                       XDG_CONFIG_HOME=str(root / "config"), XDG_STATE_HOME=str(root / "state"),
                       XDG_CACHE_HOME=str(root / "cache"), XDG_DATA_HOME=str(root / "data"),
                       HYPRLAND_INSTANCE_SIGNATURE="local-session", LUMEN_TEST_START_ENABLED=str(int(start_enabled)),
                       DBUS_SESSION_BUS_ADDRESS="unix:path=/nonexistent", QT_QPA_PLATFORM="offscreen",
                       QT_QUICK_BACKEND="software", QML_DISABLE_DISK_CACHE="1")
            env.pop("WAYLAND_DISPLAY", None)
            env.pop("DISPLAY", None)
            result = subprocess.run([QUICKSHELL, "--no-duplicate", "-p", root], env=env,
                                    text=True, capture_output=True, timeout=10)
            output = result.stdout + result.stderr
            self.assertEqual(result.returncode, 0, output)
            self.assertIn("LUMEN GAME MODE PASSED", output)
