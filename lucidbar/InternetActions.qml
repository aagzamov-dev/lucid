import QtQuick
import qs
import qs.lucidui

Column {
    id: actions

    property string priorityLabel: ""
    property string vpnStatus: ""

    signal priorityRequested()
    signal vpnRequested()
    signal settingsRequested()

    spacing: Theme.dp(8)

    component NavigationRow: ListItem {
        id: nav

        property string summary: ""
        width: actions.width
        containerColor: Theme.withBlur(Theme.surfaceHigh)
        trailing: [
            LText {
                anchors.verticalCenter: parent.verticalCenter
                role: "bodySmall"
                color: Theme.subtext
                maximumLineCount: 1
                width: Math.min(implicitWidth, nav.width * 0.32)
                elide: Text.ElideRight
                text: nav.summary
            },
            Icon {
                anchors.verticalCenter: parent.verticalCenter
                name: "chevron_right"
                size: Theme.dp(16)
                color: Theme.subtext
            }
        ]
    }

    NavigationRow {
        objectName: "internetPriority"
        icon: "swap_vert"
        headline: I18n.tr("Connection priority")
        summary: actions.priorityLabel
        onClicked: actions.priorityRequested()
    }

    NavigationRow {
        objectName: "internetKerio"
        icon: "vpn_key"
        headline: I18n.tr("Kerio VPN")
        summary: actions.vpnStatus
        onClicked: actions.vpnRequested()
    }

    OpenSettingsButton {
        onClicked: actions.settingsRequested()
    }
}
