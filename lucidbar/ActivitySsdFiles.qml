import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Quickshell
import Quickshell.Io
import qs

ColumnLayout {
    id: view
    objectName: "fileHistory"
    required property string driveId
    required property int hours
    required property var formatSize
    required property bool monitoring
    property var dataSet: null
    property bool confirming: false
    property int offset: 0
    property string failure: ""
    property bool dirty: false
    readonly property string script: Quickshell.shellDir + "/lucidbar/ssd_files.py"
    spacing: Theme.dp(6)

    function refresh() {
        if (!driveId) return;
        if (reader.running || clear.running) {
            dirty = true;
            return;
        }
        dirty = false;
        reader.command = ["python3", "-B", script, "report", driveId, String(hours),
                          String(offset), "--stdin"];
        reader.stdinEnabled = true;
        reader.running = true;
        reader.write(search.text.trim());
        reader.stdinEnabled = false;
    }
    function reset() {
        dataSet = null;
        confirming = false;
        offset = 0;
        dirty = true;
        debounce.restart();
    }
    onHoursChanged: if (visible) reset()
    onDriveIdChanged: if (visible) reset()
    Component.onCompleted: refresh()
    Timer { id: debounce; interval: 300; onTriggered: view.refresh() }
    Timer {
        running: view.visible && !view.confirming && !view.offset && rows.atYBeginning && !search.activeFocus
        interval: view.hours >= 168 ? 120000 : 30000
        repeat: true
        onTriggered: view.refresh()
    }
    Process {
        id: reader
        stdout: SplitParser {
            onRead: line => {
                if (view.dirty) return;
                try {
                    view.dataSet = JSON.parse(line);
                    view.failure = "";
                } catch (e) { view.failure = "Could not parse file history"; }
            }
        }
        onExited: code => {
            if (code) view.failure = "Could not read file history";
            if (view.dirty) debounce.restart();
        }
    }
    Process {
        id: clear
        onExited: code => {
            if (code) view.failure = "Could not clear file history";
            else view.reset();
        }
    }
    component Reading: Text {
        font.family: Theme.fontFamily
        font.pixelSize: Theme.dp(12)
        textFormat: Text.PlainText
        elide: Text.ElideRight
        color: Theme.subtext
    }
    RowLayout {
        visible: !view.confirming
        TextField {
            id: search
            Layout.fillWidth: true
            Layout.minimumWidth: 0
            Layout.preferredHeight: Theme.dp(32)
            placeholderText: "Search process or file path"
            font.family: Theme.fontFamily
            font.pixelSize: Theme.dp(13)
            color: Theme.text
            placeholderTextColor: Theme.subtext
            background: Rectangle {
                radius: Theme.rad(10)
                color: Theme.alpha(Theme.bgHigh, 0.32)
                border.color: search.activeFocus ? Theme.accent : Theme.divider
            }
            onTextEdited: view.reset()
        }
        ActivitySsdButton { text: "Refresh"; onClicked: view.refresh() }
        ActivitySsdButton {
            objectName: "askClearFiles"
            text: "Clear history"
            enabled: !!view.dataSet?.samples && !clear.running
            onClicked: view.confirming = true
        }
    }
    RowLayout {
        visible: view.confirming
        Reading {
            Layout.fillWidth: true
            wrapMode: Text.WordWrap
            text: "Clear all file records for this drive? Drive totals and actual files stay intact."
        }
        ActivitySsdButton {
            objectName: "cancelClearFiles"
            text: "Cancel"
            onClicked: view.confirming = false
        }
        ActivitySsdButton {
            text: "Clear all"
            selected: true
            onClicked: {
                view.confirming = false;
                view.dirty = true;
                clear.command = ["python3", "-B", view.script, "clear", view.driveId, String(view.hours)];
                clear.running = true;
            }
        }
    }
    ActivityCard {
        Layout.fillWidth: true
        implicitHeight: statusText.implicitHeight + Theme.dp(18)
        Reading {
            id: statusText
            anchors.fill: parent
            anchors.margins: Theme.dp(9)
            wrapMode: Text.WordWrap
            text: {
                const d = view.dataSet;
                if (view.failure) return view.failure;
                if (!d) return "Loading file history…";
                const status = !d.configured ? "File recording is not set up for this drive."
                    : !view.monitoring ? "Monitoring is stopped."
                    : d.stats?.error ? d.stats.error
                    : !d.latest ? "Waiting for the first 30-second sample."
                    : Date.now() / 1000 - d.latest > 90 ? "No recent file sample. Check the recorder."
                    : "Last sample " + Qt.formatTime(new Date(d.latest * 1000), "hh:mm:ss") + ".";
                return status + " Successful file writes before caching and compression. Some I/O is not visible."
                    + (d.lost ? " Missed events: " + d.lost : "");
            }
        }
    }
    ListView {
        id: rows
        objectName: "fileRows"
        Layout.fillHeight: true
        Layout.fillWidth: true
        clip: true
        model: view.dataSet?.rows ?? []
        ScrollBar.vertical: ScrollBar {}
        Reading {
            anchors.centerIn: parent
            text: "No matching file records in this period"
            visible: !!view.dataSet && !rows.count
        }
        delegate: ColumnLayout {
            id: row
            required property var modelData
            width: rows.width - Theme.dp(12)
            spacing: Theme.dp(4)
            Rectangle { Layout.fillWidth: true; implicitHeight: 1; color: Theme.divider }
            RowLayout {
                Layout.fillWidth: true
                Layout.topMargin: Theme.dp(4)
                Reading {
                    Layout.fillWidth: true
                    color: Theme.text
                    font.weight: Font.DemiBold
                    text: row.modelData.name + (row.modelData.hint ? "  ·  Likely " + row.modelData.hint : "")
                }
                Reading { text: Qt.formatDateTime(new Date(row.modelData.last * 1000), "MMM d, hh:mm:ss") }
                Reading {
                    color: Theme.accent
                    text: (row.modelData.written >= 1000000 ? view.formatSize(row.modelData.written) + "  ·  " : "")
                          + Number(row.modelData.written).toLocaleString(I18n.locale, "f", 0) + " B"
                }
            }
            Reading {
                Layout.fillWidth: true
                text: row.modelData.path
                wrapMode: Text.WrapAnywhere
                Layout.bottomMargin: Theme.dp(4)
            }
        }
    }
    RowLayout {
        Reading {
            Layout.fillWidth: true
            text: "120 days  ·  " + (view.offset + (rows.count ? 1 : 0)) + "–" + (view.offset + rows.count)
        }
        ActivitySsdButton {
            text: "Previous"
            enabled: view.offset > 0 && !reader.running
            onClicked: { view.offset -= 50; view.refresh(); }
        }
        ActivitySsdButton {
            text: "Next"
            enabled: !!view.dataSet?.more && !reader.running
            onClicked: { view.offset += 50; view.refresh(); }
        }
    }
}
