"""Behavior checks for workspace-switch detection, OSD placement, and dock hover."""
from pathlib import Path
import re
import subprocess
import unittest


ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "lucidosd/Osd.qml"


def qml_function(name):
    match = re.search(rf"^    function {name}\(.*?^    }}", SOURCE.read_text(), re.M | re.S)
    if match is None:
        raise AssertionError(f"Missing OSD function {name}")
    return match.group()


class DesktopOsdTests(unittest.TestCase):
    def test_desktop_switch_detection(self):
        subprocess.run(["node", "-e", qml_function("reportDesktops") + r"""
const assert = require("node:assert/strict");
const left = { name: "LEFT" }, right = { name: "RIGHT" };
const Quickshell = { screens: [left, right] };
const shown = [];
const osdWindow = {
    previousDesktopGroups: [], ready: false, overviewOpen: false, oscType: "",
    showDesktop(screen, number, total) { shown.push([screen.name, number, total]); },
};
function group(screen, active, ids) { return { name: screen.name, active, ids }; }
const a = group(left, 11, [11, 14]);
const b = group(right, 1, [1, 9, 6]);
reportDesktops([a, b]); // startup seeds both displays
osdWindow.ready = true;
reportDesktops([a, b]); // focus-only update
assert.deepEqual(shown, []);
const next = group(right, 6, [1, 9, 6]);
reportDesktops([a, next]); // independent right-hand desktop change
assert.deepEqual(shown.pop(), ["RIGHT", 3, 3]);
const another = group(left, 14, [11, 14]);
reportDesktops([another, next]); // immediately retarget to the other display
assert.deepEqual(shown.pop(), ["LEFT", 2, 2]);
reportDesktops([another]); // disconnect
reportDesktops([another, b]); // reconnect with a different active ID
assert.deepEqual(shown, []);
osdWindow.overviewOpen = true;
reportDesktops([a, next]);
osdWindow.overviewOpen = false;
reportDesktops([a, next]);
reportDesktops([group(left, 11, [11, 14, 18]), next]); // ordering/count-only update
assert.deepEqual(shown, []);
reportDesktops([another, b]); // two changes in one refresh still show only one OSD
assert.deepEqual(shown, [["RIGHT", 1, 3]]);
"""], check=True)

    def test_explicit_screen_does_not_stick_to_the_next_volume_card(self):
        subprocess.run(["node", "-e", qml_function("trigger") + r"""
const assert = require("node:assert/strict");
const left = { name: "LEFT" }, right = { name: "RIGHT" };
const Monitors = { focusedScreen: left, shellPlacement: left };
const Theme = { durEnter: 200 };
const cardJelly = { kickAfter() {}, kick() {} };
const hideTimer = { restart() {} };
const osdWindow = {
    screen: left, explicitScreen: false, aimedScreen: null, cardVisible: false,
    dockHosts: false, face: { pulse() {} },
    get placement() { return this.explicitScreen ? this.aimedScreen : null; },
    setCardVisible(visible) { this.cardVisible = visible; },
};
trigger(right);
assert.equal(osdWindow.placement, right);
trigger(left); // rapid switch to the other output before screen binding updates
assert.equal(osdWindow.placement, left);
trigger(right);
trigger(); // volume uses the regular screen policy
assert.equal(osdWindow.explicitScreen, false);
assert.equal(osdWindow.aimedScreen, left);
assert.equal(osdWindow.cardVisible, true);
"""], check=True)

    def test_switch_does_not_replace_an_auto_hide_dock_already_in_use(self):
        subprocess.run(["node", "-e", qml_function("showDesktop") + r"""
const assert = require("node:assert/strict");
const left = { name: "LEFT" }, right = { name: "RIGHT" };
const Prefs = { dockOn: true, dockAutoHide: true };
const shown = [];
const dock = {
    screen: left, heldByPointer: true, revealHovered: false,
    osdShaped: false, hides: false, // dynamic auto-hide can leave the dock visible
};
const osdWindow = {
    oscType: "volume",
    dockForScreen() { return dock; }, // fallback dock can belong to another screen
    trigger(screen) { shown.push([screen.name, this.desktopNumber, this.desktopCount]); },
};
showDesktop(left, 2, 3);
assert.deepEqual(shown, []);
assert.equal(osdWindow.oscType, "volume");

showDesktop(right, 1, 2);
assert.deepEqual(shown.pop(), ["RIGHT", 1, 2]);

dock.osdShaped = true; // the card can rise under an unmoved pointer
showDesktop(left, 3, 3);
assert.deepEqual(shown.pop(), ["LEFT", 3, 3]);

dock.osdShaped = false;
Prefs.dockAutoHide = false;
showDesktop(left, 2, 3);
assert.deepEqual(shown, [["LEFT", 2, 3]]);
"""], check=True)

    def test_reveal_hover_yields_only_a_desktop_switch_on_the_docks_screen(self):
        subprocess.run(["node", "-e", qml_function("yieldToDockHover") + r"""
const assert = require("node:assert/strict");
const left = { name: "LEFT" }, right = { name: "RIGHT" };
const Prefs = { dockOn: true, dockAutoHide: true };
const Monitors = { shellPlacement: left };
const events = [];
const hideTimer = { stop() { events.push("timer stopped"); } };
const dock = { screen: left, revealHovered: true };
const osdWindow = {
    screen: left, placement: right, oscType: "desktopSwitch", cardVisible: true,
    dockWindow: dock, yieldedToDock: false,
    setCardVisible(visible) {
        assert.equal(this.yieldedToDock, true);
        this.cardVisible = visible;
        events.push(visible);
    },
};
yieldToDockHover(); // the old window screen can lag the current placement
osdWindow.placement = left;
osdWindow.oscType = "volume";
yieldToDockHover();
osdWindow.oscType = "desktopMode";
yieldToDockHover();
osdWindow.oscType = "desktopSwitch";
dock.revealHovered = false;
yieldToDockHover();
dock.revealHovered = true;
Prefs.dockAutoHide = false;
yieldToDockHover();
assert.deepEqual(events, []);
assert.equal(osdWindow.cardVisible, true);

Prefs.dockAutoHide = true;
yieldToDockHover();
yieldToDockHover();
assert.deepEqual(events, ["timer stopped", false]);
assert.equal(osdWindow.cardVisible, false);
"""], check=True)


if __name__ == "__main__":
    unittest.main()
