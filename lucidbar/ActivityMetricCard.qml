import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import qs
import qs.lucidui as LucidUI

ActivityCard {
    id: card
    required property string kind
    required property var reading
    required property var samples
    required property var formatBytes
    property bool canCycle: false
    signal cycle()
    readonly property bool cpu: kind === "cpu"
    readonly property bool gpu: kind === "gpu"
    readonly property bool ram: kind === "ram"
    readonly property bool network: kind === "network"
    readonly property color mint: Theme.text.hslLightness > 0.5 ? "#75eab1" : "#007c56"
    readonly property color purple: Theme.text.hslLightness > 0.5 ? "#c5a6ff" : "#7543a6"
    readonly property color blue: Theme.text.hslLightness > 0.5 ? "#70c9ff" : "#066ca3"
    readonly property color ink: gpu ? purple : ram ? mint : blue
    readonly property string title: ({cpu:"CPU", ram:"RAM", gpu:"GPU", network:"Network"})[kind]
    readonly property var share: reading?.total > 0 && reading.used != null ? reading.used / reading.total : null
    readonly property var value: ram ? (share == null ? null : share * 100) : reading?.busy
    readonly property bool narrow: width < Theme.dp(245)
    readonly property bool estimated: gpu && reading?.sampled === true && value != null
    readonly property string mainReading: value == null ? "—" : (estimated ? "≈" : "") + Math.round(value) + "%"
    Accessible.description: estimated ? "GPU load estimated from the busiest readable engine" : ""
    readonly property string amount: reading?.used == null ? "—" : share == null ? formatBytes(reading.used)
        : (reading.used / 1073741824).toFixed(1) + " / " + (reading.total / 1073741824).toFixed(1) + " GiB"
    function speed(n) { return n == null ? "—" : formatBytes(n) + "/s"; }
    objectName: "metric-" + kind
    Accessible.name: title + " " + (network ? speed(reading?.receive) + " down, " + speed(reading?.send) + " up" : mainReading)
    implicitHeight: Theme.dp(112)

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: Theme.dp(card.narrow ? 8 : 10)
        anchors.topMargin: Theme.dp(6)
        anchors.bottomMargin: Theme.dp(7)
        spacing: Theme.dp(2)
        RowLayout {
            Layout.fillWidth: true
            spacing: Theme.dp(6)
            LucidUI.Icon {
                name: ({cpu:"memory", ram:"memory_alt", gpu:"developer_board", network:"swap_vert"})[card.kind]
                size: Theme.dp(17)
                color: Theme.text
            }
            ActivityText { text: card.title; px: 15; strong: true }
            LucidUI.Icon {
                visible: card.network && card.reading?.connection === "Wi-Fi"
                name: "wifi"
                color: Theme.text
                size: Theme.dp(14)
            }
            AbstractButton {
                visible: card.gpu || card.network
                enabled: card.canCycle
                objectName: card.gpu ? "cycleGpu" : ""
                Layout.maximumWidth: card.width * 0.43
                text: (card.gpu ? card.reading?.label : card.reading?.connection) ?? ""
                contentItem: ActivityText {
                    text: parent.text + (card.canCycle ? "  ⌄" : "")
                    color: parent.hovered && card.canCycle ? Theme.accent : Theme.subtext
                }
                onClicked: card.cycle()
            }
            Item { Layout.fillWidth: true }
            ActivityText {
                visible: !card.interactive && card.reading?.temperature != null
                text: Math.round(card.reading?.temperature ?? 0) + " °C"
            }
            ActivityText { visible: card.interactive; text: "›"; px: 16; strong: true }
        }

        RowLayout {
            visible: !card.network
            Layout.fillWidth: true
            Layout.fillHeight: true
            spacing: Theme.dp(8)
            ActivityText {
                text: card.mainReading
                strong: true
                px: card.narrow ? 23 : 28
            }
            ActivityTrend {
                visible: card.gpu || (card.cpu && card.interactive)
                Layout.fillWidth: true
                Layout.fillHeight: true
                Layout.minimumHeight: Theme.dp(12)
                samples: card.samples
                ink: card.ink
                floorPeak: 16
            }
            ActivityText {
                visible: card.cpu && !card.interactive
                Layout.fillWidth: true
                horizontalAlignment: Text.AlignRight
                text: card.reading?.frequencyGHz ? card.reading.frequencyGHz.toFixed(2) + " GHz" : ""
                px: 16
                strong: true
            }
            ActivityText {
                visible: card.ram
                Layout.fillWidth: true
                horizontalAlignment: Text.AlignRight
                text: card.amount
                fontSizeMode: Text.HorizontalFit
                minimumPixelSize: Theme.dp(9)
                px: card.narrow ? 11 : 13
            }
        }
        ActivityMeter {
            visible: card.ram || (card.cpu && !card.interactive)
            Layout.fillWidth: true
            ink: card.ink
            segmented: true
            fraction: card.cpu ? (card.value ?? 0) / 100 : card.share ?? 0
        }
        Rectangle {
            visible: card.cpu && card.interactive
            Layout.fillWidth: true
            implicitHeight: 1
            color: Theme.divider
        }
        RowLayout {
            visible: !card.network
            Layout.fillWidth: true
            spacing: Theme.dp(3)
            ActivityText {
                Layout.fillWidth: true
                px: card.narrow ? 11 : 12
                text: card.cpu ? (card.reading?.cores ? card.reading.cores + " logical cores" : "Reading CPU…")
                    : card.ram ? (card.reading?.available != null ? card.formatBytes(card.reading.available) + " available" : "—")
                    : card.reading?.used != null ? (card.reading.system ? "Shared RAM   " : "VRAM   ") + card.amount
                    : card.reading ? "Memory unavailable" : "No GPU readings"
            }
            ActivityText {
                visible: (card.interactive && card.cpu) || (card.gpu && card.share != null)
                text: card.cpu ? (card.reading?.frequencyGHz ? card.reading.frequencyGHz.toFixed(1) + " GHz" : "")
                    : Math.round(100 * (card.share ?? 0)) + "%"
                color: card.gpu ? card.purple : Theme.subtext
                strong: card.gpu
            }
        }
        ActivityMeter {
            Layout.fillWidth: true
            visible: card.gpu && card.share != null
            fraction: card.share ?? 0
            ink: card.purple
        }
        RowLayout {
            visible: card.network
            Layout.fillWidth: true
            spacing: Theme.dp(5)
            Repeater {
                model: card.network ? 2 : 0
                ActivityText {
                    required property int index
                    Layout.fillWidth: true
                    Layout.preferredWidth: 1
                    horizontalAlignment: index ? Text.AlignRight : Text.AlignLeft
                    text: (index ? "↑ " : "↓ ") + card.speed(index ? card.reading?.send : card.reading?.receive)
                    color: index ? card.mint : card.blue
                    strong: true
                    px: card.narrow ? 14 : 18
                    fontSizeMode: Text.HorizontalFit
                    minimumPixelSize: Theme.dp(9)
                }
            }
        }
        ActivityText {
            visible: card.network && !card.interactive
            Layout.fillHeight: true
            Layout.fillWidth: true
            text: Object.keys(card.reading?.interfaces ?? {}).join("   ·   ") || "No readable interfaces"
        }
        ActivityTrend {
            visible: card.network && card.interactive
            Layout.fillWidth: true
            Layout.fillHeight: true
            samples: card.network ? card.samples : []
            dual: true
            ink: card.blue
            secondInk: card.mint
        }
    }
}
