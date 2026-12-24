pragma Singleton
import QtQuick
import Quickshell
import Quickshell.Hyprland
import Quickshell.Io
import qs
import "GameModeTargets.js" as Targets

// One owner across all screens, the Control Center and the thermal widget.
// Focus can change the rendering profile, never the user's on/off choice.
Singleton {
    id: root

    property bool enabled: false
    property bool failed: false
    property bool prioritized: false
    property string focusedTarget: ""
    property string focusedTitle: ""
    readonly property bool busy: action === "on" || action === "off"
    readonly property bool usesDefault: enabled || busy ? builtIn : Prefs.gameModeUsesDefault
    property bool builtIn: true
    property string savedOff: ""
    property string action: ""
    property string pending: ""

    function setEnabled(on) {
        if (busy || on === enabled || (on && !Prefs.gameModeConfigured))
            return;
        request(on ? "on" : "off");
    }

    function refresh() {
        if (Prefs.loaded && !busy)
            request(usesDefault ? "focus" : "status");
    }

    function request(next) {
        if (action !== "") {
            // A focus event must never replace a pending manual switch.
            if (pending !== "on" && pending !== "off")
                pending = next;
            return;
        }
        if (!enabled) {
            builtIn = Prefs.gameModeUsesDefault;
            savedOff = Prefs.gameModeOffCmd;
        }
        if (builtIn) {
            worker.command = ["python3", Quickshell.shellDir + "/lucidbar/game_mode.py", next,
                              JSON.stringify(Targets.normalizeList(Prefs.gameModeTargets))];
        } else {
            const cmd = next === "on" ? Prefs.gameModeOnCmd : next === "off" ? savedOff : Prefs.gameModeStatusCmd.trim();
            if (!cmd)
                return;
            worker.command = ["bash", "-c", cmd];
        }
        action = next;
        worker.running = true;
    }

    function finish(code, output) {
        const wasSwitch = busy;
        const customStatus = !builtIn && action === "status";
        failed = code !== 0 && !customStatus;
        if (!failed) {
            try {
                const state = builtIn ? JSON.parse(output) : {enabled: customStatus ? code === 0 : action === "on"};
                enabled = state.enabled === true;
                focusedTarget = state.focusedTarget || "";
                focusedTitle = state.focusedTitle || "";
                prioritized = state.prioritized === true;
            } catch (error) {
                failed = true;
            }
        }
        if (failed)
            prioritized = false;
        action = "";
        const next = pending;
        pending = "";
        if (next)
            request(next);
        else if (wasSwitch && !failed && !builtIn)
            refresh();
    }

    Process {
        id: worker
        stdout: StdioCollector { id: result }
        onExited: code => root.finish(code, result.text)
    }

    // Also follow the built-in helper when invoked outside Control Center.
    // refresh() validates the session before changing the desktop.
    FileView {
        path: Prefs.gameModeStateFile
        watchChanges: path !== ""
        printErrors: false
        onFileChanged: {
            reload();
            root.refresh();
        }
    }

    // No periodic client scans. Collapse related fullscreen and focus events.
    Timer {
        id: focusChange
        interval: 110
        onTriggered: if (root.usesDefault && (root.action === "on" || (root.enabled && root.action !== "off"))) root.request("focus")
    }
    Connections {
        target: Hyprland
        enabled: root.usesDefault && (root.enabled || root.action === "on")
        function onRawEvent(event) {
            if (["activewindowv2", "fullscreen", "configreloaded", "closewindow"].includes(event.name))
                focusChange.restart();
        }
    }
    Connections {
        target: Prefs
        function onLoadedChanged() { root.refresh(); }
        function onGameModeTargetsChanged() {
            if (root.usesDefault && (root.enabled || root.busy))
                focusChange.restart();
        }
        function onGameModeStatusCmdChanged() { root.refresh(); }
    }
    Component.onCompleted: refresh()
}
