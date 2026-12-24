import QtQuick
import qs

Timer {
    id: transition

    property var source: null
    property var target: null
    property string phase: ""
    property real deadline: 0
    readonly property int tunnelTimeout: 45000

    signal refreshRequested()
    signal serviceRequested(string key, bool wanted)
    signal finished(string key, string error)

    interval: 500
    repeat: true
    running: phase !== ""

    function begin(current, next) {
        if (running || !current?.canToggle || !current.isOn || !next?.canToggle || next.isOn)
            return false;
        source = current;
        target = next;
        phase = "stop";
        deadline = Date.now() + tunnelTimeout;
        serviceRequested(source.spec.key, false);
        return true;
    }

    function finish(error, key = "") {
        phase = "";
        finished(key, error);
    }

    function restore() {
        phase = "restore";
        deadline = Date.now() + tunnelTimeout;
        serviceRequested(source.spec.key, true);
    }

    onTriggered: {
        refreshRequested();
        if (source.busy || target.busy) {
            if (Date.now() >= deadline)
                finish(I18n.tr("The VPN switch timed out. A service action is still pending."));
            return;
        }
        switch (phase) {
        case "stop":
            if (source.isOn || source.actionFailed) {
                finish(I18n.tr("Could not disconnect %1.", source.spec.name));
                return;
            }
            phase = "start";
            deadline = Date.now() + tunnelTimeout;
            serviceRequested(target.spec.key, true);
            break;
        case "start":
            if (target.connected) {
                finish("", target.spec.key);
            } else if (target.actionFailed || target.state === "failed" || !target.isOn || Date.now() >= deadline) {
                if (target.isOn) {
                    phase = "cleanup";
                    deadline = Date.now() + tunnelTimeout;
                    serviceRequested(target.spec.key, false);
                } else {
                    restore();
                }
            }
            break;
        case "cleanup":
            if (target.isOn)
                finish(I18n.tr("Could not stop %1. Check the service journal.", target.spec.name));
            else
                restore();
            break;
        case "restore":
            if (source.connected)
                finish(I18n.tr("Could not connect %1. Restored %2.", target.spec.name, source.spec.name));
            else if (source.actionFailed || source.state === "failed" || !source.isOn || Date.now() >= deadline)
                finish(I18n.tr("Could not connect %1 or restore %2.", target.spec.name, source.spec.name));
            break;
        }
    }
}
