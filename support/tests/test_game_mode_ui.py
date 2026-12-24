"""Isolated checks for configuring games from the Control Center."""
import os
import pathlib
import shutil
import subprocess
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]
RUNNER = shutil.which("qmltestrunner") or "/usr/lib/qt6/bin/qmltestrunner"


@unittest.skipUnless(shutil.which("node"), "node is required for the QML JavaScript checks")
class GameModeTargetsTest(unittest.TestCase):
    def run_checks(self, checks):
        source = (ROOT / "GameModeTargets.js").read_text().replace(".pragma library", "")
        subprocess.run(["node", "-e", source + checks], cwd=ROOT, check=True)

    def test_defaults_and_saved_empty_list(self):
        self.run_checks(r'''
const assert = require('node:assert/strict');
assert.deepEqual(normalizeList(undefined), ['@steam', '@stellar']);
assert.deepEqual(require('./defaults/prefs.json').gameModeTargets, defaults());
assert.deepEqual(normalizeList(JSON.parse('[]')), []);
assert.equal(areDefaults([]), false);
assert.equal(areDefaults(['@stellar', '@steam']), true);
assert.deepEqual(normalizeList(['@steam', '@stellar', ' Game.EXE ', 'game.exe', '@other', null]),
                 ['@steam', '@stellar', 'game.exe']);
assert.deepEqual(normalizeList(['@lexar:Stellar Blade', '@stellar', '@lexar:  Game Name ', '@lexar:../Game']),
                 ['@stellar', '@lexar:game name']);
''')

    def test_running_windows_offer_unique_literal_classes(self):
        self.run_checks(r'''
const assert = require('node:assert/strict');
const windows = [
    {lastIpcObject: {initialClass: 'A.exe', class: 'dynamic'}, title: 'Game A'},
    {lastIpcObject: {class: 'a.exe'}, title: 'Second Game A Window'},
    {lastIpcObject: {initialClass: '', class: 'B.exe'}, title: 'Game B'},
    {lastIpcObject: {}, wayland: {appId: 'native-game'}},
    {lastIpcObject: {class: '@steam'}, title: 'Reserved value'},
    {lastIpcObject: {class: 'bad\nclass'}, title: 'Control character'},
    {lastIpcObject: {class: 'org.freedesktop.Xwayland'}, title: 'Generic nested game'},
    {lastIpcObject: {class: 'steam'}, title: 'Steam launcher'},
    {lastIpcObject: {initialClass: 'dynamic', class: 'steam_app_123'}, title: 'Covered by Steam'},
    {lastIpcObject: {class: 'SB-Win64-Shipping.exe'}, title: 'Covered by Stellar Blade'}
];
assert.deepEqual(runningChoices(windows, ['@steam', '@stellar', 'b.exe']), [
    {target: 'a.exe', title: 'Game A'},
    {target: 'native-game', title: 'native-game'}
]);
''')


@unittest.skipUnless(pathlib.Path(RUNNER).is_file(), "Qt 6 Quick Test is unavailable")
class GameModePanelTest(unittest.TestCase):
    def test_panel_in_small_offscreen_window(self):
        with tempfile.TemporaryDirectory() as directory:
            imports = pathlib.Path(directory)
            shell = imports / "qs"
            bar = imports / "TestBar"
            ui = shell / "lucidui"
            hyprland = imports / "Quickshell" / "Hyprland"
            widgets = imports / "Quickshell" / "Widgets"
            for path in (bar, ui, hyprland, widgets):
                path.mkdir(parents=True, exist_ok=True)

            fixtures = ROOT / "support" / "tests"
            (bar / "qmldir").write_text("module TestBar\nGameModePanel 1.0 GameModePanel.qml\n")
            shutil.copy(ROOT / "lucidbar" / "GameModePanel.qml", bar)
            (imports / "GameModeTargets.js").symlink_to(ROOT / "GameModeTargets.js")
            (shell / "qmldir").write_text(
                "module qs\nsingleton Theme 1.0 TestTheme.qml\n"
                "singleton I18n 1.0 TestI18n.qml\nJelly 1.0 TestJelly.qml\n"
                "singleton Prefs 1.0 TestPrefs.qml\nsingleton GameMode 1.0 TestGameMode.qml\n"
            )
            for name in ("Theme", "I18n", "Jelly"):
                (shell / f"Test{name}.qml").symlink_to(fixtures / "qml" / f"Test{name}.qml")
            (shell / "TestPrefs.qml").write_text('''pragma Singleton
import QtQuick
QtObject {
    property var gameModeTargets: ["@steam", "@stellar"]
    property bool gameModeConfigured: true
}
''')
            (shell / "TestGameMode.qml").write_text('''pragma Singleton
import QtQuick
QtObject {
    property bool usesDefault: true
    property bool enabled: false
    property bool busy: false
    property bool failed: false
    property bool prioritized: false
    property string focusedTarget: ""
    property string focusedTitle: ""
    function setEnabled(wanted) { enabled = wanted; }
}
''')
            (hyprland / "qmldir").write_text(
                "module Quickshell.Hyprland\nsingleton Hyprland 1.0 TestHyprland.qml\n"
            )
            (hyprland / "TestHyprland.qml").write_text('''pragma Singleton
import QtQuick
QtObject { property var toplevels: ({values: []}) }
''')
            (widgets / "qmldir").write_text(
                "module Quickshell.Widgets\nClippingRectangle 1.0 ClippingRectangle.qml\n"
            )
            (widgets / "ClippingRectangle.qml").write_text("import QtQuick\nRectangle { clip: true }\n")
            controls = list((ROOT / "lucidui").glob("*.qml"))
            (ui / "qmldir").write_text(
                "module qs.lucidui\n" + "".join(f"{source.stem} 1.0 {source.name}\n" for source in controls)
            )
            for source in controls + list((ROOT / "lucidui").glob("*.js")):
                (ui / source.name).symlink_to(source)

            result = subprocess.run(
                [RUNNER, "-import", imports, "-input", fixtures / "game-mode-qml"],
                env={**os.environ, "QT_QPA_PLATFORM": "offscreen", "QT_QUICK_BACKEND": "software"},
                capture_output=True, text=True, timeout=30,
            )
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertNotIn("QWARN", result.stdout, result.stdout)


if __name__ == "__main__":
    unittest.main()
