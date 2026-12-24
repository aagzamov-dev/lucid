import QtQuick
import qs
import qs.lucidui

Column {
    id: panel

    property var configuration: ({})
    property bool busy: false
    property string draftMode: ""
    property bool keepWifi: false
    property bool wifiHeld: false
    property bool failoverBusy: false
    property string failoverError: ""

    signal saveRequested(string mode)
    signal keepWifiRequested(bool enabled)
    signal ethernetRequested()

    readonly property bool canChoose: configuration.profiles?.length === 2 && !busy

    function resetChoice() {
        draftMode = configuration.mode ?? "";
    }

    onConfigurationChanged: resetChoice()
    onVisibleChanged: if (visible) resetChoice()

    spacing: Theme.dp(10)

    ButtonGroup {
        objectName: "priorityModes"
        width: panel.width
        options: [
            {key: "auto", label: I18n.tr("Auto")},
            {key: "ethernet", label: I18n.tr("Ethernet first")},
            {key: "wifi", label: I18n.tr("Wi-Fi first")}
        ]
        current: panel.draftMode
        enabled: panel.canChoose
        opacity: enabled ? 1 : Theme.disabledContent
        onPicked: mode => panel.draftMode = mode
    }

    LText {
        width: panel.width
        visible: panel.configuration.names?.length === 2
        role: "bodySmall"
        color: Theme.subtext
        wrapMode: Text.Wrap
        text: (panel.configuration.names ?? []).join(" · ")
    }

    LText {
        width: panel.width
        role: "bodySmall"
        wrapMode: Text.Wrap
        color: panel.configuration.error ? Theme.error : Theme.subtext
        text: {
            if (panel.busy)
                return I18n.tr("Working…");
            switch (panel.configuration.error) {
            case "profiles":
                return I18n.tr("Connect the Ethernet and Wi-Fi profiles you want to prioritize, then reopen this panel");
            case "changed":
                return I18n.tr("The profiles changed. Check their names and choose a priority again");
            case "apply":
                return I18n.tr("Could not save the priority. The previous settings were restored.");
            case "rollback":
                return I18n.tr("Could not restore all previous settings. Check the profiles in Network settings.");
            case "read":
                return I18n.tr("Could not read connection priorities");
            }
            return I18n.tr("Applies the next time these profiles connect");
        }
    }

    Button {
        objectName: "savePriority"
        variant: "tonal"
        size: "xs"
        text: I18n.tr("Save priority")
        disabled: !panel.canChoose || !["auto", "ethernet", "wifi"].includes(panel.draftMode)
            || panel.draftMode === panel.configuration.mode
        onClicked: panel.saveRequested(panel.draftMode)
    }

    ListItem {
        width: panel.width
        headline: I18n.tr("Stay on Wi-Fi after failover")
        supporting: panel.wifiHeld ? I18n.tr("Wi-Fi is preferred until you switch back") : ""
        clickable: false
        trailing: Switch {
            objectName: "keepWifiAfterFailover"
            checked: panel.keepWifi
            disabled: panel.failoverBusy
            onToggled: enabled => panel.keepWifiRequested(enabled)
        }
    }

    Button {
        objectName: "useEthernet"
        visible: panel.wifiHeld
        size: "xs"
        variant: "text"
        text: I18n.tr("Use Ethernet now")
        disabled: panel.failoverBusy
        onClicked: panel.ethernetRequested()
    }

    LText {
        width: panel.width
        visible: panel.failoverError !== ""
        color: Theme.error
        role: "bodySmall"
        wrapMode: Text.Wrap
        text: panel.failoverError === "ethernet"
            ? I18n.tr("Ethernet needs internet access before you can switch back")
            : I18n.tr("Could not update the active connection priority")
    }
}
