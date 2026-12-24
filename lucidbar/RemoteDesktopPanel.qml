import QtQuick
import qs
import qs.lucidui

Column {
    id: panel

    property string stateLabel: ""
    property string address: ""
    property string error: ""
    property bool external: false
    property bool busy: false
    property string profile: "balanced"
    property bool reduceMotion: true
    property bool virtualDisplay: true
    property bool disableMonitors: true

    signal profileRequested(string profile)
    signal reduceMotionRequested(bool value)
    signal virtualDisplayRequested(bool value)
    signal disableMonitorsRequested(bool value)
    signal copyRequested()

    spacing: Theme.dp(10)

    ListItem {
        width: panel.width
        icon: "desktop_windows"
        headline: panel.stateLabel
        supporting: panel.address || I18n.tr("Connect Kerio to enable remote access")
        clickable: panel.address !== ""
        onClicked: panel.copyRequested()
        trailing: Icon {
            visible: panel.address !== ""
            name: "content_copy"
            size: Theme.dp(18)
            color: Theme.subtext
        }
    }

    LText {
        width: panel.width
        visible: panel.external || panel.error !== ""
        role: "bodySmall"
        color: panel.error !== "" ? Theme.error : Theme.subtext
        wrapMode: Text.WordWrap
        text: panel.error || I18n.tr("Remote Desktop was started outside Lucid. Stop that server before enabling it here.")
    }

    LText {
        role: "labelLarge"
        color: Theme.subtext
        text: I18n.tr("Quality")
    }

    Column {
        width: panel.width
        spacing: Theme.dp(2)
        Repeater {
            model: [
                { key: "performance", name: I18n.tr("Performance"), detail: I18n.tr("1920 × 1200 · Up to 30 fps") },
                { key: "balanced", name: I18n.tr("Balanced"), detail: I18n.tr("2560 × 1600 · Up to 60 fps") },
                { key: "retina", name: I18n.tr("Retina"), detail: I18n.tr("Client resolution · Up to 60 fps") }
            ]
            ListItem {
                required property var modelData
                required property int index
                objectName: "remoteProfile" + modelData.key
                width: parent.width
                first: index === 0
                last: index === 2
                headline: modelData.name
                supporting: modelData.detail
                selected: panel.profile === modelData.key
                disabled: panel.external || panel.busy
                icon: selected ? "radio_button_checked" : "radio_button_unchecked"
                onClicked: panel.profileRequested(modelData.key)
            }
        }
    }

    LText {
        role: "labelLarge"
        color: Theme.subtext
        text: I18n.tr("While connected")
    }

    ListItem {
        objectName: "remoteReduceMotion"
        width: panel.width
        headline: I18n.tr("Reduce motion")
        icon: "animation"
        disabled: panel.external || panel.busy
        onClicked: panel.reduceMotionRequested(!panel.reduceMotion)
        trailing: Switch {
            checked: panel.reduceMotion
            disabled: panel.external || panel.busy
            onToggled: value => panel.reduceMotionRequested(value)
        }
    }

    ListItem {
        width: panel.width
        headline: I18n.tr("Use one virtual display")
        icon: "desktop_windows"
        disabled: panel.external || panel.busy
        onClicked: panel.virtualDisplayRequested(!panel.virtualDisplay)
        trailing: Switch {
            checked: panel.virtualDisplay
            disabled: panel.external || panel.busy
            onToggled: value => panel.virtualDisplayRequested(value)
        }
    }

    ListItem {
        width: panel.width
        headline: I18n.tr("Turn off office monitors")
        icon: "monitor"
        disabled: panel.external || panel.busy || !panel.virtualDisplay
        onClicked: panel.disableMonitorsRequested(!panel.disableMonitors)
        trailing: Switch {
            checked: panel.disableMonitors
            disabled: panel.external || panel.busy || !panel.virtualDisplay
            onToggled: value => panel.disableMonitorsRequested(value)
        }
    }

    LText {
        width: panel.width
        role: "bodySmall"
        color: Theme.subtext
        wrapMode: Text.WordWrap
        text: I18n.tr("Restore both monitors on disconnect. Settings apply the next time Remote Desktop is enabled.")
    }
}
