"""Drive the actual singleton with simulated Hyprland and process completions."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
RUNNER = shutil.which("qmltestrunner") or "/usr/lib/qt6/bin/qmltestrunner"


@unittest.skipUnless(Path(RUNNER).is_file(), "Qt Quick Test unavailable")
class GameModeControllerTest(unittest.TestCase):
    def test_controller(self):
        with tempfile.TemporaryDirectory() as directory:
            imports = Path(directory)

            def module(name, files):
                folder = imports.joinpath(*name.split("."))
                folder.mkdir(parents=True, exist_ok=True)
                entries = ["module " + name]
                for kind, source in files.items():
                    filename = kind.split()[-1] + ".qml"
                    entries.append(f"{kind} 1.0 {filename}")
                    if isinstance(source, Path):
                        shutil.copy(source, folder / filename)
                    else:
                        (folder / filename).write_text(source)
                (folder / "qmldir").write_text("\n".join(entries) + "\n")

            module("Quickshell", {
                "Singleton": "import QtQuick\nQtObject { default property list<QtObject> children }",
                "singleton Quickshell": 'pragma Singleton\nimport QtQuick\nQtObject { property string shellDir: "/test" }',
            })
            module("Quickshell.Io", {
                "FileView": """import QtQuick
QtObject {
    property string path
    property bool watchChanges
    property bool printErrors
    signal fileChanged()
    function reload() {}
}""",
                "Process": """import QtQuick
QtObject {
    property var command: []
    property bool running: false
    property QtObject stdout
    signal exited(int code, int status)
    function complete(code, data) {
        running = false;
        stdout.text = JSON.stringify(data);
        exited(code, 0);
    }
}""",
                "StdioCollector": 'import QtQuick\nQtObject { property string text: "" }',
            })
            module("Quickshell.Hyprland", {
                "singleton Hyprland": "pragma Singleton\nimport QtQuick\nQtObject { signal rawEvent(var event) }",
            })
            module("qs", {
                "singleton GameMode": ROOT / "GameMode.qml",
                "singleton Prefs": """pragma Singleton
import QtQuick
QtObject {
    property bool loaded: true
    property bool gameModeConfigured: true
    property bool gameModeUsesDefault: true
    property var gameModeTargets: ["@steam","@stellar"]
    property string gameModeOnCmd: "custom-on"
    property string gameModeOffCmd: "custom-off"
    property string gameModeStateFile: "/tmp/mock-status"
    property string gameModeStatusCmd: ""
    property string gameModeStatusRun: gameModeStatusCmd
}""",
            })
            shutil.copy(ROOT / "GameModeTargets.js", imports / "qs")
            result = subprocess.run(
                [RUNNER, "-import", directory, "-input", ROOT / "support/tests/tst_GameModeController.qml"],
                env={**os.environ, "QT_QPA_PLATFORM": "offscreen", "QT_QUICK_BACKEND": "software"},
                capture_output=True, text=True, timeout=20,
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertNotIn("QWARN", result.stdout, result.stdout)
