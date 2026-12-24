"""Isolated integration checks. Never connect to the running desktop."""
import copy
import importlib.util
import json
import subprocess
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("stage_keybinds", ROOT / "support/hypr/scripts/stage-keybinds.py")
keybinds = importlib.util.module_from_spec(spec)
spec.loader.exec_module(keybinds)


class StageIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.defaults = json.loads((ROOT / "support/hypr/keybinds.json").read_text())

    def test_add_shortcuts_once_and_keep_custom_bindings(self):
        custom = {"id": "custom", "keys": "SUPER + Z", "cmd": "my-app"}
        data = {"binds": [copy.deepcopy(custom)]}
        self.assertEqual(len(keybinds.merge(data, self.defaults)), 3)
        self.assertEqual(data["binds"][0], custom)
        self.assertEqual(keybinds.merge(data, self.defaults), [])

    def test_custom_chord_and_custom_mode_id_are_preserved(self):
        original = [{"id": "my-action", "keys": "Alt + 1 + Super", "enabled": False},
                    {"id": "desktop-mode-floating", "keys": "SUPER + F2", "lua": "custom"}]
        data = {"binds": copy.deepcopy(original)}
        self.assertEqual(keybinds.merge(data, self.defaults), ["desktop-mode-stage"])
        self.assertEqual(data["binds"][:2], original)

    def test_minimize_upgrade_preserves_super_m_and_custom_assignments(self):
        minimize_id = "minimize-window"
        defaults = next(entry for entry in self.defaults["binds"] if entry["id"] == minimize_id)
        self.assertEqual(defaults["keys"], "SUPER + M")
        self.assertIn("request_minimize()", defaults["lua"])
        self.assertIn(minimize_id, (ROOT / "install.sh").read_text())
        empty = {"binds": []}
        self.assertEqual(keybinds.merge(empty, self.defaults, {minimize_id}), [minimize_id])
        self.assertEqual(keybinds.merge(empty, self.defaults, {minimize_id}), [])
        for custom in ({"id": "another", "keys": "m + Super"}, {"id": minimize_id, "keys": "Alt + M"}):
            occupied = {"binds": [copy.deepcopy(custom)]}
            self.assertEqual(keybinds.merge(occupied, self.defaults, {minimize_id}), [])
            self.assertEqual(occupied["binds"], [custom])

    def test_generated_focus_command_routes_parked_windows(self):
        source = (ROOT / "DesktopModes.qml").read_text()
        function = source.split("    function focusCommand(address) {", 1)[1].split("\n    function focus(address)", 1)[0]
        script = "function focusCommand(address) {" + function + "\nconsole.log(focusCommand('0xabc'));"
        command = subprocess.check_output(["node", "-e", script], text=True).strip()
        for workspace in ("1", "special:lucid-stage-1", "special:minimized"):
            lua = """
                local focused, activated, restored = false, false, false
                local workspace = "WORKSPACE"
                local window = {address='0xabc', workspace={name=workspace}}
                hl={get_window=function(address) assert(address=='address:0xabc') return window end,
                    dispatch=function(value) focused=true end,
                    dsp={focus=function(value) return value end}}
                package.preload['modules.stage_manager']=function()
                    return {is_parking=function(name) return name=='special:lucid-stage-1' end,
                            activate=function(address) assert(address=='0xabc') activated=true end}
                end
                package.preload['modules.desktop_modes']=function()
                    return {restore_minimized=function(address) assert(address=='0xabc') restored=true end}
                end
                (COMMAND)()
                assert(activated==(workspace=='special:lucid-stage-1'))
                assert(restored==(workspace=='special:minimized'))
                assert(focused==(workspace=='1'))
            """.replace("WORKSPACE", workspace).replace("COMMAND", command)
            subprocess.run(["lua", "-"], input=lua, text=True, check=True)

    def test_stage_defaults_and_parking_recovery_routes(self):
        prefs = (ROOT / "Prefs.qml").read_text()
        self.assertIn('"stageEnabled": false', prefs)
        self.assertIn('property bool stageEnabled: false', prefs)
        self.assertIn('property string stageReveal: "both"', prefs)
        for relative in ("lucidbar/Apps.qml", "lucidswitch/Switcher.qml", "luciddocks/Dock.qml"):
            self.assertIn("DesktopModes.focus", (ROOT / relative).read_text())
        workspaces = (ROOT / "lucidbar/Workspaces.qml").read_text()
        self.assertIn("!DesktopModes.parking(w.name)", workspaces)
        self.assertIn('DesktopModes.mode(root.slotWsId(slot)) === "stage"', workspaces)


if __name__ == "__main__":
    unittest.main()
