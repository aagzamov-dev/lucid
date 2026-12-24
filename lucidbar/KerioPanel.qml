import QtQuick
import QtQuick.Layouts
import qs
import qs.lucidui
import "KerioDestinations.js" as Destinations
import "KerioApps.js" as Apps

Column {
    id: panel

    property var service: null
    property string mode: "full"
    property string serviceMode: mode
    property var destinations: []
    property bool selectedRoutingAvailable: false
    property string switchStatus: ""
    property string switchError: ""
    property string launchError: ""
    property var apps: Apps.fromJson("")
    property var installedApps: []
    property var runningApps: ({})
    property string menuApp: ""

    onVisibleChanged: if (!visible) menuApp = ""

    function addApp(id) {
        if (id && !apps.some(app => app.id === id))
            appsRequested(apps.concat([{id: id, enabled: true, scope: "all"}]));
    }

    function editApp(id, update) {
        appsRequested(apps.map(app => app.id === id ? Object.assign({}, app, update) : app));
    }

    signal serviceRequested(bool wanted, string mode)
    signal modeRequested(string mode)
    signal destinationsRequested(var destinations)
    signal appRequested(string app, string scope)
    signal appsRequested(var apps)
    signal appPickerRequested()

    readonly property bool selected: mode === "selected"
    readonly property bool canConnect: !selected || (selectedRoutingAvailable && apps.some(app => app.enabled && (app.scope === "all" || destinations.length > 0)))
    readonly property bool switching: switchStatus !== ""
    readonly property bool switchingModes: serviceRunning && mode !== serviceMode
    readonly property bool canSwitch: switchingModes && canConnect
    readonly property bool canLaunch: !switching && selected && serviceMode === "selected" && selectedRoutingAvailable
        && (service?.connected ?? false)
    readonly property bool canEditDestinations: !switching && (serviceMode !== "selected" || (!serviceRunning && !service?.busy))
    readonly property bool serviceRunning: service?.isOn ?? false
    readonly property string address: service?.address ?? ""
    readonly property bool servicePending: switching || (service?.busy ?? false) || (serviceRunning && address === "")
    readonly property string statusLabel: {
        if (switching)
            return switchStatus;
        const status = service?.status ?? I18n.tr("Checking…");
        const label = serviceMode === "selected" ? I18n.tr("Selected VPN") : I18n.tr("Full VPN");
        return serviceRunning || service?.busy ? label + " · " + status : status;
    }
    property string destinationError: ""

    function addDestination() {
        if (!canEditDestinations)
            return;
        const value = Destinations.normalize(destinationField.text);
        if (value === "") {
            destinationError = I18n.tr("Enter an IP address or hostname");
            return;
        }
        if (destinations.includes(value)) {
            destinationError = I18n.tr("This destination is already listed");
            return;
        }
        destinationsRequested(destinations.concat([value]));
        destinationField.text = "";
        destinationError = "";
    }
    spacing: Theme.dp(10)

    Rectangle {
        width: panel.width
        height: content.implicitHeight + Theme.dp(24)
        radius: Theme.shapeLg
        color: Theme.withBlur(Theme.surfaceHigh)

        RowLayout {
            id: content

            anchors.fill: parent
            anchors.margins: Theme.dp(12)
            spacing: Theme.dp(10)

            Rectangle {
                id: statusDot

                Layout.preferredWidth: Theme.dp(8)
                Layout.preferredHeight: Theme.dp(8)
                Layout.alignment: Qt.AlignVCenter
                radius: width / 2
                color: panel.service?.state === "failed" ? Theme.error
                    : panel.servicePending ? Theme.primary
                    : panel.serviceRunning && panel.address ? Theme.success : Theme.subtext

                SequentialAnimation on opacity {
                    running: panel.servicePending
                    loops: Animation.Infinite
                    onStopped: statusDot.opacity = 1
                    NumberAnimation { to: 0.35; duration: 480 }
                    NumberAnimation { to: 1; duration: 480 }
                }
            }

            ColumnLayout {
                Layout.fillWidth: true
                Layout.alignment: Qt.AlignVCenter
                spacing: Theme.dp(3)

                LText {
                    Layout.fillWidth: true
                    role: "titleSmall"
                    weight: 620
                    elide: Text.ElideRight
                    text: panel.statusLabel
                }

                LText {
                    Layout.fillWidth: true
                    visible: !panel.switching && panel.serviceRunning && panel.address !== ""
                    role: "bodySmall"
                    color: Theme.subtext
                    elide: Text.ElideRight
                    text: panel.address
                }
            }

            Button {
                objectName: "kerioConnect"
                Layout.alignment: Qt.AlignVCenter
                visible: !panel.switching
                variant: panel.serviceRunning && !panel.switchingModes ? "tonal" : "filled"
                text: panel.switchingModes ? I18n.tr("Switch")
                    : panel.serviceRunning ? I18n.tr("Disconnect") : I18n.tr("Connect")
                disabled: panel.switching || !panel.service?.canToggle
                    || ((panel.switchingModes || !panel.serviceRunning) && !panel.canConnect)
                onClicked: panel.serviceRequested(panel.canSwitch || !panel.serviceRunning, panel.mode)
            }
        }
    }

    LText {
        width: panel.width
        visible: !panel.switching && (panel.switchError !== "" || (panel.service?.actionFailed ?? false))
        role: "bodySmall"
        color: Theme.error
        wrapMode: Text.WordWrap
        text: panel.switchError || I18n.tr("Could not change VPN state. Check the system authentication prompt or the service journal.")
    }

    ButtonGroup {
        objectName: "kerioMode"
        width: panel.width
        enabled: !panel.switching
        options: [
            {key: "full", label: I18n.tr("Full VPN")},
            {key: "selected", label: I18n.tr("Selected")}
        ]
        current: panel.mode
        onPicked: mode => panel.modeRequested(mode)
    }

    Column {
        width: panel.width
        visible: panel.selected
        spacing: Theme.dp(8)

        LText {
            width: parent.width
            visible: !panel.selectedRoutingAvailable
            role: "bodySmall"
            color: Theme.subtext
            wrapMode: Text.WordWrap
            text: I18n.tr("Install the Selected VPN helper to connect")
        }

        LText {
            width: parent.width
            visible: panel.selectedRoutingAvailable && !panel.canConnect
            color: Theme.subtext
            role: "bodySmall"
            wrapMode: Text.WordWrap
            text: I18n.tr("Add a saved destination or enable an app set to All traffic")
        }

        LText {
            width: parent.width
            visible: panel.launchError !== ""
            role: "bodySmall"
            color: Theme.error
            wrapMode: Text.Wrap
            text: panel.launchError
        }

        RowLayout {
            width: parent.width
            LText {
                Layout.fillWidth: true
                role: "titleSmall"
                text: I18n.tr("Apps")
            }
            Button {
                size: "xs"
                variant: "text"
                icon: "add"
                text: I18n.tr("Add app")
                onClicked: panel.appPickerRequested()
            }
        }

        Repeater {
            model: panel.apps

            Column {
                id: appRow
                required property var modelData
                readonly property var entry: panel.installedApps.find(item => item.id === modelData.id)
                readonly property bool saved: modelData.scope === "saved"
                readonly property string runningScope: panel.runningApps[modelData.id] || ""
                width: panel.width
                spacing: Theme.dp(3)

                ListItem {
                    id: appItem
                    objectName: "kerioApp-" + appRow.modelData.id
                    width: appRow.width
                    icon: appRow.entry?.icon ? "" : "apps"
                    headline: appRow.entry?.name || (appRow.modelData.id === "kitty" ? "Kitty"
                        : appRow.modelData.id === "rookery" ? "Rookery" : appRow.modelData.id)
                    supporting: appRow.runningScope !== ""
                        ? (appRow.modelData.enabled && appRow.runningScope === appRow.modelData.scope
                            ? I18n.tr("Running via VPN") : I18n.tr("Changes apply on next launch"))
                        : appRow.saved ? I18n.tr("Saved destinations") : I18n.tr("All traffic")
                    clickable: panel.canLaunch && appRow.runningScope === ""
                        && appRow.modelData.enabled && (!appRow.saved || panel.destinations.length > 0)
                    onClicked: panel.appRequested(appRow.modelData.id, appRow.modelData.scope)

                    leading: Image {
                        visible: source.toString() !== ""
                        anchors.centerIn: parent
                        width: Theme.dp(24)
                        height: width
                        source: appRow.entry?.icon || ""
                    }

                    trailing: Switch {
                        objectName: "kerioSwitch-" + appRow.modelData.id
                        checked: appRow.modelData.enabled
                        onToggled: wanted => panel.editApp(appRow.modelData.id, {enabled: wanted})
                    }

                    TapHandler {
                        acceptedButtons: Qt.RightButton
                        onTapped: panel.menuApp = panel.menuApp === appRow.modelData.id ? "" : appRow.modelData.id
                    }
                }

                Column {
                    visible: panel.menuApp === appRow.modelData.id
                    anchors.right: parent.right
                    spacing: Theme.dp(2)

                    Button {
                        size: "xs"
                        variant: "tonal"
                        text: appRow.saved ? I18n.tr("Use all traffic") : I18n.tr("Use saved destinations")
                        onClicked: {
                            panel.menuApp = "";
                            panel.editApp(appRow.modelData.id, {scope: appRow.saved ? "all" : "saved"});
                        }
                    }

                    Button {
                        objectName: "kerioRemoveApp-" + appRow.modelData.id
                        size: "xs"
                        variant: "text"
                        icon: "delete"
                        danger: true
                        text: I18n.tr("Remove from VPN")
                        disabled: appRow.runningScope !== ""
                        onClicked: {
                            panel.menuApp = "";
                            panel.appsRequested(panel.apps.filter(app => app.id !== appRow.modelData.id));
                        }
                    }
                }
            }
        }

        LText {
            role: "titleSmall"
            text: I18n.tr("Destinations")
        }

        RowLayout {
            width: parent.width
            spacing: Theme.dp(6)

            TextField {
                id: destinationField

                objectName: "kerioDestination"
                Layout.fillWidth: true
                Layout.minimumWidth: 0
                variant: "outlined"
                label: I18n.tr("IP address or hostname")
                enabled: panel.canEditDestinations
                error: panel.destinationError !== ""
                onAccepted: panel.addDestination()
                onTextEdited: panel.destinationError = ""
            }

            Button {
                objectName: "kerioAddDestination"
                variant: "tonal"
                text: I18n.tr("Add")
                disabled: !panel.canEditDestinations || destinationField.text.trim() === ""
                onClicked: panel.addDestination()
            }
        }

        LText {
            width: parent.width
            visible: panel.destinationError !== ""
            role: "bodySmall"
            color: Theme.error
            wrapMode: Text.WordWrap
            text: panel.destinationError
        }

        Repeater {
            model: panel.destinations

            delegate: RowLayout {
                id: destinationRow

                required property string modelData
                width: panel.width
                spacing: Theme.dp(6)

                LText {
                    Layout.fillWidth: true
                    role: "bodySmall"
                    elide: Text.ElideMiddle
                    text: destinationRow.modelData
                }

                IconButton {
                    objectName: "kerioRemove-" + destinationRow.modelData
                    size: "xs"
                    icon: "close"
                    tooltip: I18n.tr("Remove %1", destinationRow.modelData)
                    disabled: !panel.canEditDestinations
                    onClicked: panel.destinationsRequested(panel.destinations.filter(
                        value => value !== destinationRow.modelData
                    ))
                }
            }
        }
    }
}
