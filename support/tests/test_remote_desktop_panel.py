import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[2]
RUNNER = shutil.which("qmltestrunner") or Path("/usr/lib/qt6/bin/qmltestrunner")


class RemoteDesktopPanelTest(unittest.TestCase):
    @unittest.skipUnless(Path(RUNNER).is_file(), "Qt 6 Quick Test is unavailable")
    def test_remote_panel_with_offscreen_mock(self):
        with tempfile.TemporaryDirectory() as directory:
            imports = Path(directory)
            bar = imports / "TestBar"
            bar.mkdir()
            (bar / "qmldir").write_text("module TestBar\nRemoteDesktopPanel 1.0 RemoteDesktopPanel.qml\n")
            (bar / "RemoteDesktopPanel.qml").symlink_to(ROOT / "lucidbar/RemoteDesktopPanel.qml")
            prefs_source = (ROOT / "Prefs.qml").read_text()
            start = prefs_source.index("            if (!s.remoteDesktopIntroduced)")
            end = prefs_source.index("            if (!s.systemServicesIntroduced)", start)
            migration = prefs_source[start:end]
            with (bar / "qmldir").open("a") as module:
                module.write("Migration 1.0 Migration.qml\n")
            (bar / "Migration.qml").write_text(
                "import QtQuick\nQtObject { function apply(root, s) {\n" + migration + "\n} }\n"
            )

            shell = imports / "qs"
            shell.mkdir()
            (shell / "qmldir").write_text(
                "module qs\nsingleton RemoteDesktop 1.0 RemoteDesktop.qml\nsingleton Prefs 1.0 TestPrefs.qml\nsingleton Theme 1.0 TestTheme.qml\n"
                "singleton I18n 1.0 TestI18n.qml\nJelly 1.0 TestJelly.qml\n"
            )
            for name in ("Theme", "I18n", "Jelly"):
                (shell / f"Test{name}.qml").symlink_to(
                    ROOT / "support" / "tests" / "qml" / f"Test{name}.qml"
                )

            (shell / "RemoteDesktop.qml").symlink_to(ROOT / "RemoteDesktop.qml")
            (shell / "TestPrefs.qml").write_text("""pragma Singleton
import QtQuick
QtObject {
    property string remoteDesktopProfile: "balanced"
    property bool remoteDesktopReduceMotion: true
    property bool remoteDesktopVirtual: true
    property bool remoteDesktopDisableMonitors: true
}
""")
            quickshell = imports / "Quickshell"
            quickshell.mkdir()
            (quickshell / "qmldir").write_text("module Quickshell\nSingleton 1.0 Singleton.qml\nsingleton Quickshell 1.0 Quickshell.qml\n")
            (quickshell / "Singleton.qml").write_text("import QtQuick\nItem {}\n")
            (quickshell / "Quickshell.qml").write_text('pragma Singleton\nimport QtQuick\nQtObject { property string shellDir: "/test/lucid" }\n')
            io = quickshell / "Io"
            io.mkdir()
            (io / "qmldir").write_text("module Quickshell.Io\nProcess 1.0 Process.qml\nStdioCollector 1.0 StdioCollector.qml\n")
            (io / "Process.qml").write_text("""import QtQuick
Item {
    property var command: []
    property bool running: false
    property QtObject stdout: null
    property QtObject stderr: null
    signal exited(int code, int status)
}
""")
            (io / "StdioCollector.qml").write_text('import QtQuick\nQtObject { property string text: ""; signal streamFinished() }\n')

            widgets = imports / "Quickshell" / "Widgets"
            widgets.mkdir(parents=True)
            (widgets / "qmldir").write_text(
                "module Quickshell.Widgets\nClippingRectangle 1.0 ClippingRectangle.qml\n"
            )
            (widgets / "ClippingRectangle.qml").write_text(
                "import QtQuick\nRectangle { clip: true }\n"
            )

            ui = shell / "lucidui"
            ui.mkdir()
            controls = list((ROOT / "lucidui").glob("*.qml"))
            (ui / "qmldir").write_text(
                "module qs.lucidui\n"
                + "".join(f"{source.stem} 1.0 {source.name}\n" for source in controls)
            )
            for source in controls + list((ROOT / "lucidui").glob("*.js")):
                (ui / source.name).symlink_to(source)

            result = subprocess.run(
                [RUNNER, "-import", imports, "-input", ROOT / "support/tests/remote-qml"],
                env={**os.environ, "QT_QPA_PLATFORM": "offscreen", "QT_QUICK_BACKEND": "software"},
                capture_output=True, text=True, timeout=30,
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertNotIn("QWARN", result.stdout, result.stdout)


if __name__ == "__main__":
    unittest.main()
