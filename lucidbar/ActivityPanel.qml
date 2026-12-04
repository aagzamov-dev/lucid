import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtQml.Models
import Quickshell
import Quickshell.Io
import qs

Item {
    id: panel
    signal dismissed()

    required property bool sampling
    property string tab: "cpu"
    property var report: null
    property int selectedPid: -1
    property bool failed: false
    readonly property var selected: report ? report.rows.find(row => row.pid === selectedPid) : null
    readonly property var columns: ({
        cpu: ["CPU %", "Memory"], ram: ["Resident", ""],
        disk: ["Read / s", "Write / s"], gpu: ["Engine %", "VRAM"]
    })

    Keys.onEscapePressed: panel.dismissed()

    function bytes(amount) {
        if (amount >= 1073741824) return (amount / 1073741824).toFixed(1) + " GiB";
        if (amount >= 1048576) return (amount / 1048576).toFixed(1) + " MiB";
        if (amount >= 1024) return (amount / 1024).toFixed(1) + " KiB";
        return amount + " B";
    }

    function percent(value) {
        return value === null ? "—" : value + "%";
    }

    function primary(row) {
        if (tab === "cpu" || tab === "gpu") return percent(row.value);
        return bytes(row.value) + (tab === "disk" ? "/s" : "");
    }

    function secondary(row) {
        if (tab === "ram") return "";
        if (tab === "gpu" && !row.other) return "—";
        return bytes(row.other) + (tab === "disk" ? "/s" : "");
    }

    function cards(summary) {
        if (!summary) return [];
        if (tab === "cpu")
            return [["Total CPU", percent(summary.busy)], ["Logical cores", summary.cores], ["1 min load", summary.load.toFixed(2)]];
        if (tab === "ram")
            return [["In use", bytes(summary.used) + " / " + bytes(summary.total)],
                    ["Available", bytes(summary.available)], ["Swap in use", bytes(summary.swap) + " / " + bytes(summary.swapTotal)]];
        if (tab === "disk")
            return [["Reads", bytes(summary.read) + "/s"], ["Writes", bytes(summary.write) + "/s"],
                    ["Root filesystem free", bytes(summary.free) + " / " + bytes(summary.total)]];
        return summary.devices.map(device => [device.label + " graphics", percent(device.busy)
                    + (device.total ? "   ·   " + bytes(device.used) + " VRAM" : "")]);
    }

    function refreshRows() {
        const query = filter.text.trim().toLowerCase();
        const results = report && report.ready ? report.rows.filter(row =>
            !query || row.name.toLowerCase().includes(query) || String(row.pid).includes(query)).slice(0, 120) : [];
        for (let i = 0; i < results.length; i++) {
            let found = i;
            while (found < processRows.count && processRows.get(found).pid !== results[i].pid) found++;
            if (found === processRows.count) processRows.insert(i, results[i]);
            else {
                if (found !== i) processRows.move(found, i, 1);
                processRows.set(i, results[i]);
            }
        }
        if (processRows.count > results.length)
            processRows.remove(results.length, processRows.count - results.length);
    }

    onReportChanged: refreshRows()
    onTabChanged: {
        report = null;
        selectedPid = -1;
        failed = false;
        list.positionViewAtBeginning();
    }

    ListModel { id: processRows }

    Instantiator {
        model: [panel.tab]

        delegate: Process {
            required property string modelData
            command: ["python3", Quickshell.shellDir + "/lucidbar/activity.py", modelData]
            running: panel.sampling
            onExited: code => {
                if (code !== 0 && panel.sampling && modelData === panel.tab) panel.failed = true;
            }

            stdout: SplitParser {
                onRead: data => {
                    if (modelData !== panel.tab) return;
                    try { panel.report = JSON.parse(data); }
                    catch (error) { panel.failed = true; }
                }
            }
        }
    }

    component Caption: Text {
        color: Theme.subtext
        font.family: Theme.fontFamily
        font.pixelSize: Theme.dp(12)
        elide: Text.ElideRight
    }

    component PillButton: Button {
        id: button
        property bool current: false
        padding: Theme.dp(10)
        implicitHeight: Theme.dp(31)
        background: Rectangle {
            radius: Theme.rad(12)
            color: button.current ? Theme.accentContainer : (button.hovered ? Theme.bgHigh : "transparent")
            border.color: button.visualFocus ? Theme.accent : "transparent"
        }
        contentItem: Caption {
            text: button.text
            color: button.current ? Theme.fgAccentContainer : Theme.text
            horizontalAlignment: Text.AlignHCenter
            verticalAlignment: Text.AlignVCenter
        }
    }

    ColumnLayout {
        anchors.fill: parent
        spacing: Theme.dp(10)

        RowLayout {
            Layout.fillWidth: true
            Text {
                Layout.fillWidth: true
                text: "Activity"
                color: Theme.text
                font.family: Theme.fontFamily
                font.pixelSize: Theme.dp(22)
                font.weight: Font.DemiBold
            }
            PillButton {
                text: "Close"
                onClicked: panel.dismissed()
            }
        }

        RowLayout {
            Layout.fillWidth: true
            spacing: Theme.dp(4)
            Repeater {
                model: ["cpu", "ram", "disk", "gpu"]
                PillButton {
                    required property string modelData
                    Layout.fillWidth: true
                    text: modelData.toUpperCase()
                    current: panel.tab === modelData
                    onClicked: panel.tab = modelData
                }
            }
        }

        RowLayout {
            Layout.fillWidth: true
            spacing: Theme.dp(7)
            Repeater {
                model: panel.cards(panel.report ? panel.report.summary : null)
                Rectangle {
                    required property var modelData
                    Layout.fillWidth: true
                    Layout.preferredWidth: Theme.dp(150)
                    Layout.preferredHeight: Theme.dp(54)
                    radius: Theme.rad(12)
                    color: Theme.bgHigh
                    ColumnLayout {
                        anchors.fill: parent
                        anchors.margins: Theme.dp(8)
                        spacing: Theme.dp(3)
                        Caption { Layout.fillWidth: true; text: modelData[0] }
                        Caption {
                            Layout.fillWidth: true
                            text: modelData[1]
                            color: Theme.text
                            font.weight: Font.DemiBold
                        }
                    }
                }
            }
        }

        TextField {
            id: filter
            Layout.fillWidth: true
            Layout.preferredHeight: Theme.dp(35)
            placeholderText: "Filter by process or PID"
            font.family: Theme.fontFamily
            font.pixelSize: Theme.dp(13)
            color: Theme.text
            placeholderTextColor: Theme.subtext
            background: Rectangle {
                radius: Theme.rad(10)
                color: Theme.bgHigh
                border.color: filter.activeFocus ? Theme.accent : "transparent"
            }
            onTextChanged: panel.refreshRows()
        }

        RowLayout {
            Layout.fillWidth: true
            Layout.leftMargin: Theme.dp(8)
            Layout.rightMargin: Theme.dp(8)
            Caption { Layout.fillWidth: true; text: "Process" }
            Caption { Layout.preferredWidth: Theme.dp(48); text: "PID" }
            Caption { Layout.preferredWidth: Theme.dp(86); text: panel.columns[panel.tab][0] }
            Caption {
                visible: panel.tab !== "ram"
                Layout.preferredWidth: Theme.dp(92)
                text: panel.columns[panel.tab][1]
            }
        }

        Item {
            Layout.fillWidth: true
            Layout.fillHeight: true
            ListView {
                id: list
                anchors.fill: parent
                clip: true
                model: processRows
                ScrollBar.vertical: ScrollBar {}
                delegate: Rectangle {
                    id: row
                    required property int pid
                    required property string name
                    required property real value
                    required property real other
                    width: ListView.view.width
                    height: Theme.dp(30)
                    radius: Theme.rad(5)
                    color: pid === panel.selectedPid ? Theme.accentContainer : alternate()
                    function alternate() { return index % 2 ? Theme.bgHigh : "transparent"; }
                    required property int index
                    TapHandler { onTapped: panel.selectedPid = row.pid }
                    RowLayout {
                        anchors.fill: parent
                        anchors.leftMargin: Theme.dp(8)
                        anchors.rightMargin: Theme.dp(8)
                        Caption { Layout.fillWidth: true; color: Theme.text; text: row.name }
                        Caption { Layout.preferredWidth: Theme.dp(48); text: String(row.pid) }
                        Caption { Layout.preferredWidth: Theme.dp(86); text: panel.primary(row) }
                        Caption {
                            visible: panel.tab !== "ram"
                            Layout.preferredWidth: Theme.dp(92)
                            text: panel.secondary(row)
                        }
                    }
                }
            }

            Caption {
                anchors.centerIn: parent
                visible: !processRows.count
                text: panel.failed ? "Could not read activity counters"
                      : !panel.report ? "Reading activity…"
                      : panel.tab === "gpu" && !panel.report.rows.length ? "No readable GPU process counters"
                      : !panel.report.ready ? "Sampling activity…"
                      : "No matching processes"
            }
        }

        Caption {
            Layout.fillWidth: true
            text: panel.selected ? panel.selected.name + "   ·   PID " + panel.selected.pid + "   ·   " + panel.primary(panel.selected)
                    + (panel.secondary(panel.selected) ? "   /   " + panel.secondary(panel.selected) : "")
                  : panel.tab === "gpu" ? "Per-process engine time and VRAM depend on driver support."
                  : panel.tab === "disk" ? "Process I/O includes counters readable by your user."
                  : panel.tab === "cpu" ? "100% process CPU is one fully used logical core."
                  : "Resident memory includes pages shared with other processes."
        }
    }
}
