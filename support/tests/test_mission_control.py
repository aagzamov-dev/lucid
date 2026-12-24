import json
from pathlib import Path
import os
import tempfile
import re
import shutil
import subprocess
import unittest


ROOT = Path(__file__).resolve().parents[2]
RUNNER = shutil.which("qmltestrunner") or "/usr/lib/qt6/bin/qmltestrunner"


class MissionControlTests(unittest.TestCase):
    def test_show_desktop_releases_keyboard_on_other_monitor(self):
        source = (ROOT / "luciddesktop/Desktop.qml").read_text()
        binding = source.split("WlrLayershell.keyboardFocus: ", 1)[1].split("\n            }", 1)[0]
        subprocess.run(["node", "-e", """
const assert = require("node:assert/strict");
const WlrKeyboardFocus = {None: 0, OnDemand: 1, Exclusive: 2};
const unit = {modelData: {name: "HDMI-A-2"}, icons: true};
const Monitors = {focusedScreen: unit.modelData};
const layer = {showingDesktop: true, grabbing: false, looking: false};
const DesktopIcons = {armed: false}, Edit = {active: false};
function focus() """ + binding + """
}
assert.equal(focus(), WlrKeyboardFocus.Exclusive);
Monitors.focusedScreen = {name: "DP-4"};
assert.equal(focus(), WlrKeyboardFocus.None);
layer.grabbing = true;
assert.equal(focus(), WlrKeyboardFocus.None);
layer.grabbing = false;
Monitors.focusedScreen = null;
assert.equal(focus(), WlrKeyboardFocus.None);
Monitors.focusedScreen = unit.modelData;
assert.equal(focus(), WlrKeyboardFocus.Exclusive);
layer.showingDesktop = false;
assert.equal(focus(), WlrKeyboardFocus.None);
layer.grabbing = true;
assert.equal(focus(), WlrKeyboardFocus.Exclusive);
"""], check=True)

    def test_only_full_overview_has_an_entry_point(self):
        bindings = json.loads((ROOT / "support/hypr/keybinds.json").read_text())["binds"]
        by_id = {bind["id"]: bind for bind in bindings}
        self.assertEqual(by_id["overview-main"]["keys"], "SUPER + Tab")
        self.assertEqual(by_id["show-desktop"]["keys"], "SUPER + Space")
        tap = [bind for bind in bindings if bind["keys"] == "SUPER + Super_L"]
        self.assertEqual(len(tap), 1)
        self.assertIn('open_at_cursor("launcher")', tap[0]["lua"])
        self.assertTrue(tap[0]["opts"]["release"])
        for path in ("shell.qml", "support/hypr/modules/desktop_workspaces.lua"):
            self.assertNotIn("desktoppicker", (ROOT / path).read_text())
        self.assertNotIn("quickPreview", (ROOT / "lucidbar/Workspaces.qml").read_text())

    def test_show_desktop_replaces_only_stock_launcher(self):
        import runpy
        upgrade = runpy.run_path(str(ROOT / "support/hypr/scripts/stage-keybinds.py"))["upgrade_show_desktop"]
        defaults = json.loads((ROOT / "support/hypr/keybinds.json").read_text())
        by_id = {bind["id"]: bind for bind in defaults["binds"]}
        stock = dict(by_id["show-desktop"], id="launcher", desc="App launcher", lua=by_id["launcher-tap"]["lua"])
        for entry in [stock, dict(stock, enabled=False), dict(stock, keys="SUPER + F8"), dict(stock, lua="custom")]:
            data = {"binds": [entry.copy(), by_id["launcher-tap"]]}
            upgrade(data, defaults)
            self.assertEqual(data["binds"][0], by_id["show-desktop"] if entry == stock else entry)
            self.assertFalse(upgrade(data, defaults))

    def test_saved_tap_shortcut_upgrade(self):
        shipped = ROOT / "support/hypr/keybinds.json"
        defaults = json.loads(shipped.read_text())["binds"]
        launcher = next(bind for bind in defaults if bind["id"] == "launcher-tap")
        legacy = dict(launcher, id="overview-tap",
                      desc="Mission Control preview on one monitor (tap Super)",
                      lua='function() require("modules.desktop_workspaces").open_at_cursor("desktoppicker") end')
        custom = dict(legacy, keys="SUPER + F8", opts={"release": False, "locked": True}, enabled=False)
        unrelated = dict(legacy, lua='function() run_custom_tool() end')
        existing = dict(launcher, keys="SUPER + F9", enabled=False, opts={"release": True, "locked": True})

        def upgraded(action, canonical=True):
            return dict(action, id="launcher-tap" if canonical else "overview-tap",
                        desc=launcher["desc"], lua=launcher["lua"])

        for name, before, after in (
            ("stock", [legacy], [upgraded(legacy)]),
            ("customized", [custom], [upgraded(custom)]),
            ("removed", [], []),
            ("custom action", [unrelated], [unrelated]),
            ("already upgraded", [launcher], [launcher]),
            ("same chord collision", [legacy, launcher], [launcher]),
            ("distinct chord collision", [custom, existing], [upgraded(custom, False), existing]),
        ):
            with self.subTest(name=name), tempfile.TemporaryDirectory() as tmp:
                config = Path(tmp, "keybinds.json")
                other = [bind for bind in defaults if bind["id"].startswith("desktop-mode-")]
                config.write_text(json.dumps({"binds": before + other}))
                command = ["python3", str(ROOT / "support/hypr/scripts/stage-keybinds.py"), str(config), str(shipped)]
                subprocess.run(command, check=True, capture_output=True)
                self.assertEqual(json.loads(config.read_text())["binds"], after + other)
                written = config.read_text()
                subprocess.run(command, check=True, capture_output=True)
                self.assertEqual(config.read_text(), written)

    def test_launcher_tap_is_unique(self):
        bindings = json.loads((ROOT / "support/hypr/keybinds.json").read_text())["binds"]
        self.assertEqual([b["id"] for b in bindings if b["keys"] == "SUPER + Super_L"], ["launcher-tap"])

    @unittest.skipUnless(Path(RUNNER).is_file(), "Qt 6 Quick Test is unavailable")
    def test_qt_desktop_slots_keep_real_ids_and_local_numbers(self):
        source = (ROOT / "lucidbar/Workspaces.qml").read_text()
        bindings = source[source.index("readonly property var desktopSlots:"):source.index("    function desktopNumber")]
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "tst_Slots.qml").write_text("""
import QtQuick
import QtTest
TestCase {
    id: root
    name: "Slots"
    property var desktopGroups: [{ids:[11,12]}, {ids:[1,9,2]}]
    """ + bindings + """
    function test_order() {
        compare(desktopIds, [11,12,1,9,2])
        compare(desktopSlots[4].number, 3)
        compare(desktopSlots[4].display, 2)
    }
}
""")
            subprocess.run([RUNNER, "-input", tmp], check=True,
                           env={**os.environ, "QT_QPA_PLATFORM": "offscreen", "QT_QUICK_BACKEND": "software"})

    def test_managed_bar_does_not_pin_numeric_workspaces(self):
        source = (ROOT / "lucidbar/Workspaces.qml").read_text()
        keep = re.search(r"    function keepWorkspaces\(\) \{.*?\n    \}", source, re.S).group()
        subprocess.run(["node", "-e", f"""
const Monitors = {{managedDesktops:true, desktopLayoutReady:false}};
const Prefs = {{loaded:true, workspacesShown:6}};
const commands = [];
const Quickshell = {{execDetached: command => commands.push(command)}};
{keep}
keepWorkspaces();
require('node:assert/strict').equal(commands.length, 0);
Monitors.managedDesktops = false;
Prefs.loaded = false;
keepWorkspaces();
require('node:assert/strict').equal(commands.length, 0);
Prefs.loaded = true;
keepWorkspaces();
require('node:assert/strict').equal(commands.length, 1);
"""], check=True)

    def test_desktop_order_and_navigation(self):
        for fixture in ("desktop_workspaces.lua", "remote_workspaces.lua"):
            with self.subTest(fixture=fixture):
                subprocess.run(["lua", f"support/tests/{fixture}"], check=True, cwd=ROOT)

    def test_capture_objects_live_through_close_and_then_release(self):
        source = (ROOT / "lucidbar/Workspaces.qml").read_text()
        lifecycle = re.search(r"readonly property bool capturePreviews: (.+)", source)
        self.assertIsNotNone(lifecycle, "Overview must tie captures to the animation lifecycle")
        self.assertRegex(
            source, r"(?s)Loader\s*\{\s*id: previewLoader\s+[^{}]*active: root\.capturePreviews",
        )
        subprocess.run(
            ["node", "-e", f"""
const assert = require('node:assert/strict');
const root = {{}};
for (const slides of [true, false]) {{
    for (const [expanded, progress, expected] of [
        [false, 0, false], [true, 0, true], [true, 1, true],
        [false, 1, true], [false, 0.01, true], [false, 0, false],
        [true, 0, true], [false, 0, false]
    ]) {{
        Object.assign(root, {{ expanded, slides,
            slideT: slides ? progress : 0, reveal: slides ? 0 : progress }});
        assert.equal(({lifecycle.group(1)}), expected);
    }}
}}
"""],
            check=True,
        )


if __name__ == "__main__":
    unittest.main()
