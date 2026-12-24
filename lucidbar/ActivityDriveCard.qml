import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import qs
import qs.lucidui as LucidUI

ActivityCard {
    id: card
    objectName: "activityDrive"
    required property var drive
    required property var formatBytes
    property bool canCycle: false
    property bool detail: false
    signal cycle()
    signal openMonitor()
    readonly property bool narrow: width < Theme.dp(440)
    readonly property var writePercent: drive?.peakWrite > 0 && drive.write != null
        ? drive.write / (drive.peakWrite * 1e6) * 100 : null
    readonly property var spacePercent: drive?.total > 0 && drive.used != null
        ? Math.round(100 * drive.used / drive.total) : null
    readonly property string name: drive?.model ? drive.model.split(" ")[0].toUpperCase() + " SSD" : drive?.label ?? "Storage"
    readonly property color blue: Theme.text.hslLightness > 0.5 ? "#70c9ff" : "#066ca3"
    implicitHeight: Theme.dp(144)
    Accessible.name: name + ", write speed " + speed(drive?.write)

    function speed(n) {
        if (n == null) return "—";
        if (n < 1000) return Math.round(n) + " B/s";
        const rate = n >= 1e6 ? n / 1e6 : n / 1000;
        return Number(rate.toFixed(rate >= 100 ? 0 : 1)) + (n >= 1e6 ? " MB/s" : " KB/s");
    }
    function percentage(n) {
        if (n == null) return "";
        if (n > 0 && n < 0.1) return "<0.1%";
        return Number(n.toFixed(n < 10 ? 1 : 0)) + "%";
    }
    component Link: AbstractButton {
        id: link
        implicitHeight: Theme.dp(22)
        contentItem: ActivityText {
            text: link.text
            px: card.narrow ? 11 : 13
            strong: true
            color: link.hovered || link.visualFocus ? Theme.text : card.blue
        }
        HoverHandler { cursorShape: Qt.PointingHandCursor }
    }
    component Statistic: ColumnLayout {
        id: stat
        required property string label
        required property string value
        required property var share
        required property string note
        Layout.fillWidth: true
        Layout.preferredWidth: 1
        Layout.minimumWidth: 0
        spacing: Theme.dp(3)
        ActivityText { text: stat.label; Layout.fillWidth: true }
        RowLayout {
            Layout.fillWidth: true
            ActivityText {
                text: stat.value
                Layout.fillWidth: true
                strong: true
                px: card.narrow ? 17 : 21
                fontSizeMode: Text.HorizontalFit
                minimumPixelSize: Theme.dp(12)
            }
            ActivityText {
                text: card.percentage(stat.share)
                strong: true
                color: card.blue
                px: card.narrow ? 14 : 16
            }
        }
        ActivityMeter {
            Layout.fillWidth: true
            fraction: (stat.share ?? 0) / 100
            ink: card.blue
            visible: stat.share != null
        }
        ActivityText { Layout.fillWidth: true; text: stat.note; px: card.narrow ? 10 : 11 }
    }
    ColumnLayout {
        anchors.fill: parent
        anchors.margins: Theme.dp(card.narrow ? 8 : 11)
        spacing: Theme.dp(4)
        RowLayout {
            spacing: Theme.dp(6)
            Layout.fillWidth: true
            LucidUI.Icon { name: "hard_drive"; size: Theme.dp(18); color: Theme.text }
            Link {
                id: device
                objectName: "cycleDrive"
                Layout.maximumWidth: card.width * 0.48
                enabled: card.canCycle
                text: card.name + (card.canCycle ? "  ⌄" : "")
                contentItem: ActivityText {
                    text: device.text
                    px: card.narrow ? 13 : 15
                    strong: true
                    color: device.hovered && device.enabled ? card.blue : Theme.text
                }
                ToolTip.visible: hovered && !!card.drive?.model
                ToolTip.text: card.drive?.model ?? ""
                onClicked: card.cycle()
            }
            ActivityText {
                Layout.fillWidth: true
                text: card.drive?.capacity ? Math.round(card.drive.capacity / 1e9) + " GB" : ""
            }
            ActivityText {
                visible: card.detail && !card.narrow && !!card.drive?.label
                Layout.maximumWidth: card.width * 0.25
                text: card.drive?.label ?? ""
            }
            Link {
                objectName: "openSsdMonitor"
                text: "SSD monitor  ›"
                onClicked: card.openMonitor()
            }
        }
        RowLayout {
            Layout.fillWidth: true
            Layout.fillHeight: true
            spacing: Theme.dp(card.narrow ? 9 : 15)
            Statistic {
                label: "Write speed"
                value: card.speed(card.drive?.write)
                share: card.writePercent
                note: card.writePercent == null || card.detail ? "Read  " + card.speed(card.drive?.read)
                    : (card.narrow ? "" : card.percentage(share) + " of ")
                      + Number(card.drive.peakWrite).toLocaleString(I18n.locale, "f", 0) + " MB/s rated peak"
            }
            Rectangle { Layout.fillHeight: true; implicitWidth: 1; color: Theme.divider }
            Statistic {
                label: "Storage used"
                value: card.drive?.used == null ? "—" : card.formatBytes(card.drive.used)
                share: card.spacePercent
                note: card.drive?.free == null ? "No mounted volume" : card.formatBytes(card.drive.free) + " free"
            }
        }
        Rectangle { Layout.fillWidth: true; implicitHeight: 1; color: Theme.divider }
        RowLayout {
            Layout.fillWidth: true
            ActivityText { text: "Health  " + (card.drive?.health == null ? "—" : card.drive.health + "%") }
            Item { Layout.fillWidth: true }
            ActivityText { text: card.drive?.temp == null ? "—" : Math.round(card.drive.temp) + " °C" }
            Item { Layout.fillWidth: true }
            ActivityText {
                text: (card.narrow ? "Written  " : "Lifetime writes  ")
                    + (card.drive?.lifetime == null ? "—" : (card.drive.lifetime / 1e12).toFixed(2) + " TB")
            }
        }
    }
}
