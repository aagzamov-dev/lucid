import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Quickshell
import Quickshell.Io
import qs

ColumnLayout {
    id: monitor
    objectName: "ssdMonitor"
    signal back()
    signal dismissed()
    spacing: Theme.dp(8)

    property var report: null
    property string driveId: ""
    property int hours: 0
    property string error: ""
    readonly property var drives: report?.drives ?? []
    readonly property var drive: drives.find(d => d.id === driveId) ?? drives[0] ?? null
    readonly property string directory: Quickshell.shellDir + "/lucidbar/"

    function size(n) {
        if (n == null) return "—";
        for (const [unit, factor] of [["TB", 1e12], ["GB", 1e9], ["MB", 1e6], ["KB", 1e3]])
            if (n >= factor) return (n / factor).toFixed(unit === "TB" ? 2 : 1) + " " + unit;
        return Math.round(n) + " B";
    }

    function cacheMessage(event) {
        const labels = {deleted: "Disappeared", replaced: "Replaced", shrunk: "Shrank", regenerated: "Regenerated"};
        const prefix = {deleted: "last size ", replaced: "last size ", shrunk: "down ", regenerated: "growth "};
        const amount = event.bytes ? "  ·  " + prefix[event.kind] + size(event.bytes) : "";
        return labels[event.kind] + amount;
    }

    function refresh() {
        if (reader.running) return;
        reader.range = hours;
        reader.command = ["python3", directory + "ssd_monitor.py", "report", String(hours)];
        reader.running = true;
    }

    Component.onCompleted: refresh()
    onHoursChanged: refresh()
    Timer {
        interval: monitor.hours >= 720 ? 60000 : 10000
        repeat: true
        running: monitor.visible && !monitor.investigating
        onTriggered: monitor.refresh()
    }
    Process {
        id: reader
        property int range
        stdout: SplitParser {
            onRead: data => {
                if (reader.range !== monitor.hours) return;
                try {
                    monitor.report = JSON.parse(data);
                    monitor.error = "";
                } catch (e) { monitor.error = "Invalid SSD report"; }
            }
        }
        onExited: code => {
            if (reader.range !== monitor.hours) Qt.callLater(monitor.refresh);
            else if (code !== 0) monitor.error = "Could not read SSD history";
        }
    }
    Process {
        id: control
        property bool failed: false
        onExited: code => {
            failed = code !== 0;
            if (!failed) settle.restart();
        }
    }
    Timer { id: settle; interval: 1500; onTriggered: monitor.refresh() }

    component LabelText: Text {
        color: Theme.subtext
        font.family: Theme.fontFamily
        font.pixelSize: Theme.dp(12)
        font.features: ({"tnum": 1})
        textFormat: Text.PlainText
        elide: Text.ElideRight
    }
    property bool investigating: false
    property bool showFiles: false
    Loader {
        Layout.fillWidth: true
        Layout.fillHeight: true
        visible: active
        active: monitor.investigating
        sourceComponent: ActivitySsdInvestigation {
            disk: monitor.drive
            formatSize: monitor.size
            onBack: {
                monitor.investigating = false;
                monitor.refresh();
            }
            onDismissed: monitor.dismissed()
        }
    }

    RowLayout {
        visible: !monitor.investigating
        Layout.fillWidth: true
        ActivitySsdButton { objectName: "ssdBack"; text: "‹ Back"; onClicked: monitor.back() }
        LabelText {
            Layout.fillWidth: true
            text: monitor.width < Theme.dp(490) ? "SSD" : "SSD monitor"
            font.pixelSize: Theme.dp(monitor.width < Theme.dp(490) ? 15 : 20)
            font.weight: Font.DemiBold
            color: Theme.text
        }
        ActivitySsdButton {
            objectName: "fileHistoryButton"
            visible: monitor.drive !== null
            text: monitor.showFiles ? "Drive totals" : "File history"
            selected: monitor.showFiles
            onClicked: monitor.showFiles = !monitor.showFiles
        }
        ActivitySsdButton {
            visible: monitor.report !== null && (!monitor.showFiles || monitor.width >= Theme.dp(490))
            enabled: !control.running && !settle.running
            text: !enabled ? "Updating…" : monitor.report?.running ? "Stop monitoring" : "Start monitoring"
            selected: !monitor.report?.running
            onClicked: {
                control.command = monitor.report.running
                    ? ["systemctl", "--user", "disable", "--now", "lucid-ssd-monitor.service"]
                    : ["systemctl", "--user", "enable", "--now", monitor.directory + "lucid-ssd-monitor.service"];
                control.running = true;
            }
        }
        ActivitySsdButton { text: "Close"; onClicked: monitor.dismissed() }
    }
    LabelText {
        Layout.fillWidth: true
        visible: !monitor.investigating && text !== ""
        wrapMode: Text.WordWrap
        text: monitor.error || (control.failed ? "Could not change the monitoring service"
            : !monitor.report ? "Loading SSD activity…"
            : !monitor.report.running ? "Monitoring stopped. Start to collect activity at login."
            : !monitor.drive ? "Waiting for NVMe drives…" : "")
    }
    RowLayout {
        Layout.fillWidth: true
        visible: !monitor.investigating && monitor.drive !== null
        Repeater {
            model: monitor.drives
            ActivitySsdButton {
                required property var modelData
                Layout.fillWidth: true
                Layout.minimumWidth: 0
                Layout.preferredWidth: 1
                objectName: "drive-" + modelData.id
                text: modelData.model
                selected: monitor.drive?.id === modelData.id
                onClicked: monitor.driveId = modelData.id
            }
        }
    }
    RowLayout {
        visible: !monitor.investigating && monitor.drive !== null
        Layout.fillWidth: true
        spacing: Theme.dp(2)
        Repeater {
            model: [1, 0, 168, 720, 2880]
            ActivitySsdButton {
                required property int modelData
                required property int index
                objectName: "range-" + modelData
                text: ["1 hour", "Today", "7 days", "30 days", "120 days"][index]
                selected: monitor.hours === modelData
                Layout.fillWidth: true
                Layout.minimumWidth: 0
                Layout.preferredWidth: 1
                onClicked: monitor.hours = modelData
            }
        }
    }
    Loader {
        Layout.fillWidth: true
        Layout.fillHeight: true
        visible: active
        active: monitor.showFiles && !!monitor.drive && !monitor.investigating
        sourceComponent: ActivitySsdFiles {
            driveId: monitor.drive?.id ?? ""
            hours: monitor.hours
            monitoring: !!monitor.report?.running
            formatSize: monitor.size
        }
    }
    ScrollView {
        id: scroll
        visible: !monitor.investigating && !monitor.showFiles
        Layout.fillWidth: true
        Layout.fillHeight: true
        contentWidth: availableWidth
        clip: true
        ColumnLayout {
            width: scroll.availableWidth
            visible: !monitor.investigating && monitor.drive !== null
            spacing: Theme.dp(8)
            RowLayout {
                Layout.fillWidth: true
                spacing: Theme.dp(6)
                Repeater {
                    model: [["Health", monitor.drive?.health == null ? "—" : monitor.drive.health + "%"],
                            ["Temperature", monitor.drive?.temp == null ? "—" : Math.round(monitor.drive.temp) + " °C"],
                            ["Written", monitor.size(monitor.drive?.written)], ["Read", monitor.size(monitor.drive?.read)]]
                    ActivityCard {
                        id: stat
                        required property var modelData
                        required property int index
                        Layout.fillWidth: true
                        Layout.minimumWidth: 0
                        Layout.preferredWidth: 1
                        implicitHeight: Theme.dp(58)
                        ColumnLayout {
                            anchors.fill: parent
                            anchors.margins: Theme.dp(7)
                            spacing: Theme.dp(2)
                            ActivityText { Layout.fillWidth: true; text: stat.modelData[0]; px: monitor.width < Theme.dp(460) ? 10 : 12 }
                            ActivityText {
                                Layout.fillWidth: true
                                text: stat.modelData[1]
                                strong: true
                                color: stat.index === 2 ? Theme.accent : Theme.text
                                px: 17
                                fontSizeMode: Text.HorizontalFit
                                minimumPixelSize: Theme.dp(10)
                            }
                        }
                    }
                }
            }
            LabelText {
                Layout.fillWidth: true
                text: "Lifetime writes  " + monitor.size(monitor.drive?.lifetime)
                    + "     ·     Media errors  " + (monitor.drive?.errors ?? "—")
            }
            ActivityCard {
                Layout.fillWidth: true
                Layout.preferredHeight: Theme.dp(96)
                ColumnLayout {
                    anchors.fill: parent
                    anchors.margins: Theme.dp(10)
                    RowLayout {
                        LabelText { Layout.fillWidth: true; text: "Write activity"; color: Theme.text }
                        LabelText {
                            visible: !!monitor.report?.running
                            text: "↓ " + monitor.size(monitor.drive?.readRate) + "/s    ↑ " + monitor.size(monitor.drive?.writeRate) + "/s"
                        }
                    }
                    Item {
                        id: chart
                        objectName: "ssdChart"
                        Layout.fillWidth: true
                        Layout.fillHeight: true
                        readonly property var points: monitor.drive?.series ?? []
                        readonly property real peak: Math.max(0, ...points)
                        readonly property int hoveredIndex: pointer.hovered && points.length
                            ? Math.min(points.length - 1, Math.max(0, Math.floor(pointer.point.position.x / width * points.length))) : -1
                        HoverHandler { id: pointer }
                        function intervalText() {
                            const {start, end} = monitor.report ?? {};
                            if (hoveredIndex < 0 || !start || !end)
                                return "Peak interval  " + monitor.size(peak);
                            const seconds = (end - start) / points.length;
                            const date = new Date(1000 * (start + hoveredIndex * seconds));
                            return Qt.formatDateTime(date, "MMM d, hh:mm") + "   ·   " + monitor.size(points[hoveredIndex]);
                        }
                        Repeater {
                            model: chart.points
                            Rectangle {
                                required property int index
                                required property real modelData
                                readonly property real step: chart.width / chart.points.length
                                width: Math.max(1, step - Theme.dp(2))
                                x: index * step
                                anchors.bottom: parent.bottom
                                height: modelData && chart.peak ? Math.max(2, chart.height * modelData / chart.peak) : 0
                                color: chart.hoveredIndex === index ? Theme.text : Theme.accent
                                radius: Math.min(width / 2, Theme.dp(3))
                            }
                        }
                        LabelText { anchors.centerIn: parent; visible: !chart.peak; text: "No writes recorded" }
                    }
                    RowLayout {
                        LabelText {
                            Layout.fillWidth: true
                            text: monitor.report?.start ? Qt.formatDateTime(new Date(monitor.report.start * 1000), "MMM d, hh:mm") : "Start"
                        }
                        LabelText { text: chart.intervalText() }
                        LabelText { Layout.fillWidth: true; horizontalAlignment: Text.AlignRight; text: "Now" }
                    }
                }
            }
            RowLayout {
                Layout.fillWidth: true
                LabelText {
                    Layout.fillWidth: true
                    text: "Writes by application group"
                    font.weight: Font.DemiBold
                    color: Theme.text
                }
                ActivitySsdButton {
                    objectName: "openInvestigation"
                    text: "Deep investigation"
                    selected: true
                    onClicked: monitor.investigating = true
                }
            }
            Repeater {
                model: monitor.drive?.apps ?? []
                RowLayout {
                    required property var modelData
                    Layout.fillWidth: true
                    LabelText {
                        Layout.fillWidth: true
                        text: parent.modelData.name === "ChatGPT" ? "ChatGPT (includes Codex)" : parent.modelData.name
                    }
                    ActivityMeter {
                        Layout.preferredWidth: monitor.width * 0.24
                        visible: monitor.drive?.written > 0
                        fraction: monitor.drive?.written ? parent.modelData.written / monitor.drive.written : 0
                    }
                    LabelText {
                        Layout.preferredWidth: Theme.dp(80)
                        horizontalAlignment: Text.AlignRight
                        color: Theme.text
                        text: monitor.size(parent.modelData.written)
                    }
                }
            }
            LabelText {
                visible: !monitor.drive?.apps?.length
                text: "No application activity recorded"
            }
            Rectangle { Layout.fillWidth: true; implicitHeight: 1; color: Theme.divider }
            LabelText {
                Layout.fillWidth: true
                text: "Development cache alerts  ·  All drives"
                font.weight: Font.DemiBold
                color: Theme.text
            }
            LabelText {
                visible: !cacheEvents.count
                text: "No cache alerts in this period"
            }
            Repeater {
                id: cacheEvents
                objectName: "cacheEvents"
                model: monitor.report?.cacheEvents ?? []
                ColumnLayout {
                    id: eventRow
                    required property var modelData
                    Layout.fillWidth: true
                    spacing: Theme.dp(2)
                    RowLayout {
                        LabelText { Layout.fillWidth: true; text: eventRow.modelData.name; color: Theme.text }
                        LabelText { text: Qt.formatDateTime(new Date(eventRow.modelData.time * 1000), "MMM d, hh:mm") }
                    }
                    LabelText {
                        Layout.fillWidth: true
                        text: monitor.cacheMessage(eventRow.modelData)
                        color: eventRow.modelData.kind === "regenerated" ? Theme.accent : Theme.subtext
                    }
                }
            }
            Rectangle { Layout.fillWidth: true; implicitHeight: 1; color: Theme.divider }
            LabelText { text: "Health history"; font.weight: Font.DemiBold; color: Theme.text }
            LabelText {
                visible: !monitor.drive?.history?.length
                text: "No health readings in this period"
            }
            Repeater {
                model: monitor.drive?.history ?? []
                RowLayout {
                    required property var modelData
                    Layout.fillWidth: true
                    LabelText { Layout.fillWidth: true; text: Qt.formatDateTime(new Date(parent.modelData.time * 1000), "MMM d, yyyy hh:mm") }
                    LabelText { text: (parent.modelData.health == null ? "—" : parent.modelData.health + "%") + "    ·    " + monitor.size(parent.modelData.written) }
                }
            }
            LabelText { text: "Local history is kept for 120 days" }
        }
    }
}
