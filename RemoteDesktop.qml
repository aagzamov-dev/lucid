pragma Singleton

import QtQuick
import Quickshell
import Quickshell.Io
import qs

Singleton {
    id: root

    property string state: "off"
    property string address: ""
    property string statusError: ""
    property string actionError: ""
    readonly property string error: actionError || statusError
    property bool external: false
    property bool managed: false
    property bool reduced: false
    property bool pending: false
    property int revision: 0
    property bool refreshQueued: false
    readonly property bool isOn: ["ready", "connected", "restoring"].includes(state)
    readonly property bool busy: pending || state === "restoring"
    readonly property bool canToggle: !busy && !external
    readonly property string profileLabel: Prefs.remoteDesktopProfile === "performance" ? I18n.tr("Performance")
        : Prefs.remoteDesktopProfile === "retina" ? I18n.tr("Retina") : I18n.tr("Balanced")
    readonly property string label: {
        if (pending)
            return I18n.tr("Updating…");
        switch (state) {
        case "ready": return I18n.tr("Ready");
        case "connected": return I18n.tr("Connected");
        case "restoring": return I18n.tr("Restoring…");
        case "error": return I18n.tr("Unavailable");
        }
        return I18n.tr("Off");
    }
    readonly property string subtitle: root.label + " · " + root.profileLabel
    readonly property string helper: Quickshell.shellDir + "/lucidcc/remote.py"

    function refresh() {
        if (root.pending)
            return;
        if (probe.running) {
            root.refreshQueued = true;
            return;
        }
        probe.revision = root.revision;
        probe.running = true;
    }

    function setEnabled(wanted) {
        if (!root.canToggle || wanted === root.isOn)
            return;
        const args = ["python3", root.helper, wanted ? "start" : "stop"];
        if (wanted) {
            args.push("--profile", Prefs.remoteDesktopProfile);
            if (Prefs.remoteDesktopReduceMotion)
                args.push("--reduce-motion");
            if (Prefs.remoteDesktopVirtual)
                args.push("--virtual");
            if (Prefs.remoteDesktopDisableMonitors && Prefs.remoteDesktopVirtual)
                args.push("--disable-monitors");
        }
        root.actionError = "";
        root.statusError = "";
        root.revision++;
        root.pending = true;
        change.command = args;
        change.running = true;
    }

    Process {
        id: probe
        objectName: "remoteStatus"
        property int revision: -1
        command: ["python3", root.helper, "status"]
        stdout: StdioCollector {
            onStreamFinished: {
                if (probe.revision !== root.revision || root.pending)
                    return;
                try {
                    const result = JSON.parse(text);
                    if (!["off", "ready", "connected", "restoring", "error"].includes(result.state))
                        throw new Error("Unknown Remote Desktop state");
                    root.state = result.state;
                    root.address = result.address || "";
                    root.statusError = result.error || "";
                    root.external = result.external === true;
                    root.managed = result.managed === true;
                    root.reduced = result.reduced === true;
                } catch (error) {
                    root.state = "error";
                    root.statusError = I18n.tr("Could not read Remote Desktop status");
                }
            }
        }
        onExited: code => {
            if (root.refreshQueued && !root.pending) {
                root.refreshQueued = false;
                root.refresh();
            }
        }
    }

    Process {
        id: change
        objectName: "remoteChange"
        stderr: StdioCollector { id: errors }
        onExited: code => {
            root.pending = false;
            if (code !== 0) {
                root.state = "error";
                root.actionError = errors.text.trim().split("\n").pop() || I18n.tr("Could not change Remote Desktop state");
            }
            root.refresh();
        }
    }

    Component.onCompleted: root.refresh()

    Timer {
        objectName: "remotePoll"
        interval: 2500
        running: root.isOn || root.managed || root.external
        repeat: true
        triggeredOnStart: false
        onTriggered: root.refresh()
    }
}
