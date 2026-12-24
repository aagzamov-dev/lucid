import QtQuick
import QtQuick.Layouts
import Quickshell
import Quickshell.Io
import qs

WidgetBody {
    id: widget
    property var report: null
    readonly property var drives: preview ? [
        {model: "System SSD", health: 92, temp: 43, written: 12.4e9},
        {model: "Games SSD", health: 98, temp: 39, written: 3.1e9}
    ] : report?.drives ?? []

    Timer {
        interval: 60000
        running: widget.live
        triggeredOnStart: true
        repeat: true
        onTriggered: reader.running = true
    }
    Process {
        id: reader
        command: ["python3", Quickshell.shellDir + "/lucidbar/ssd_monitor.py", "report", "0"]
        stdout: SplitParser {
            onRead: data => {
                try { widget.report = JSON.parse(data); }
                catch (e) { widget.report = null; }
            }
        }
        onExited: code => { if (code !== 0) widget.report = null; }
    }

    component Reading: Text {
        font.family: Theme.fontFamily
        font.pixelSize: Theme.dp(13)
        color: widget.toneInk
        textFormat: Text.PlainText
        elide: Text.ElideRight
    }
    ColumnLayout {
        anchors.fill: parent
        anchors.margins: Theme.dp(16)
        spacing: Theme.dp(8)
        Reading {
            objectName: "ssdWidgetTitle"
            Layout.fillWidth: true
            font.weight: Font.DemiBold
            text: !widget.preview && !Prefs.showActivity ? "Enable Activity in the bar to open"
                  : widget.preview || widget.report?.running ? "SSD monitor  ·  Written today"
                  : widget.report ? "SSD monitor  ·  Stopped" : "SSD monitor"
        }
        ListView {
            id: rows
            objectName: "ssdWidgetRows"
            Layout.fillWidth: true
            Layout.fillHeight: true
            clip: true
            model: widget.drives
            delegate: ColumnLayout {
                required property var modelData
                width: rows.width
                height: Theme.dp(48)
                spacing: 0
                RowLayout {
                    Reading { Layout.fillWidth: true; text: parent.parent.modelData.model }
                    Reading {
                        text: (parent.parent.modelData.written / 1e9).toFixed(1) + " GB"
                        color: widget.toneInkAccent
                        font.weight: Font.DemiBold
                    }
                }
                Reading {
                    readonly property var disk: parent.modelData
                    text: (disk.health == null ? "Health unavailable" : disk.health + "% health")
                        + (disk.temp == null ? "" : "   ·   " + Math.round(disk.temp) + " °C")
                    font.pixelSize: Theme.dp(12)
                }
            }
            Reading { visible: !rows.count; text: "No SSD readings yet" }
        }
    }
    TapHandler {
        enabled: widget.live && Prefs.showActivity
        onTapped: Quickshell.execDetached(["qs", "ipc", "call", "activity", "show", "ssd"])
    }
}
