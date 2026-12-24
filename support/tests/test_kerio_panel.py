import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[2]
RUNNER = shutil.which("qmltestrunner") or Path("/usr/lib/qt6/bin/qmltestrunner")


class KerioPanelTest(unittest.TestCase):
    @unittest.skipUnless(Path(RUNNER).is_file(), "Qt 6 Quick Test is unavailable")
    def test_panel_with_offscreen_mock(self):
        with tempfile.TemporaryDirectory() as directory:
            imports = Path(directory)
            bar = imports / "TestBar"
            bar.mkdir()
            (bar / "qmldir").write_text(
                "module TestBar\nKerioPanel 1.0 KerioPanel.qml\n"
                "KerioDestinations 1.0 KerioDestinations.js\n"
                "InternetActions 1.0 InternetActions.qml\n"
                "ConnectionPriorityPanel 1.0 ConnectionPriorityPanel.qml\n"
                "OpenSettingsButton 1.0 OpenSettingsButton.qml\n"
                "KerioModeSwitch 1.0 KerioModeSwitch.qml\n"
            )
            for name in ("KerioPanel.qml", "KerioDestinations.js", "KerioApps.js", "InternetActions.qml",
                         "ConnectionPriorityPanel.qml", "OpenSettingsButton.qml"):
                (bar / name).symlink_to(ROOT / "lucidbar" / name)
            (bar / "KerioModeSwitch.qml").symlink_to(ROOT / "KerioModeSwitch.qml")

            shell = imports / "qs"
            shell.mkdir()
            (shell / "qmldir").write_text(
                "module qs\nsingleton Theme 1.0 TestTheme.qml\n"
                "singleton I18n 1.0 TestI18n.qml\nJelly 1.0 TestJelly.qml\n"
            )
            for name in ("Theme", "I18n", "Jelly"):
                (shell / f"Test{name}.qml").symlink_to(
                    ROOT / "support" / "tests" / "qml" / f"Test{name}.qml"
                )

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
                [RUNNER, "-import", imports, "-input", ROOT / "support/tests/qml"],
                env={**os.environ, "QT_QPA_PLATFORM": "offscreen", "QT_QUICK_BACKEND": "software"},
                capture_output=True, text=True, errors="replace", timeout=30,
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertNotIn("QWARN", result.stdout, result.stdout)


if __name__ == "__main__":
    unittest.main()
