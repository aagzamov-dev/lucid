import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import Quickshell
import Quickshell.Io
import qs

ColumnLayout {
    id: view
    objectName: "ssdInvestigation"
    required property var disk
    required property var formatSize
    signal back()
    signal dismissed()

    property var sample: null
    property var traceReport: null
    property string section: "breakdown"
    property bool confirming: false
    property bool stopped: false
    property bool tracing: false
    property string error: ""
    property string traceError: ""
    readonly property string directory: Quickshell.shellDir + "/lucidbar/"
    readonly property var rows: section === "files" && traceReport ? traceReport.files : sample?.[section] ?? []
    readonly property bool compact: width < Theme.dp(490)
    readonly property real percent: sample?.written ? sample.unattributed * 100 / sample.written : 0
    spacing: Theme.dp(8)

    function restart() {
        sample = null;
        error = "";
        stopped = false;
        capture.running = true;
    }
    function stop() {
        stopped = true;
        capture.running = false;
        tracing = false;
        tracer.running = false;
        confirming = false;
    }
    function description() {
        switch (section) {
        case "breakdown": return "Writes outside named apps. Kernel / unassigned can include filesystem metadata and delayed writes. Linux cannot identify their original app.";
        case "apps": return "User application groups on this drive. Child tasks can count toward the app that launched them.";
        case "containers": return "Container writes are already included in Docker or system totals. Docker’s own logs and service writes are separate.";
        case "processes": return "Process counters cover all drives and may include child tasks. They overlap with app totals.";
        case "spikes": return "Largest intervals on this drive. The busiest app and Btrfs commits happened at the same time. Either may be unrelated to the spike.";
        case "files":
            if (traceError) return traceError + " Showing sampled changes.";
            if (tracing && !traceReport) return "Checking the protected helper. Approve the system prompt to begin.";
            if (traceReport) return "File trace · " + traceReport.elapsed + "s · Successful file writes before caching or compression. Excludes mapped writes and some asynchronous I/O."
                + (traceReport.elapsed && !traceReport.total && traceReport.stats
                   ? " Selected: " + traceReport.stats.selected + ", counted: " + traceReport.stats.counted + "." : "")
                + (traceReport.lost ? " Missed events: " + traceReport.lost : "")
                + (traceReport.total > 100 ? " Showing the top 100." : "");
            return "Changes observed on open files. The app holding a file may differ from the writer. Short-lived files can be missed.";
        }
        return "";
    }
    function detail(row) {
        if (section === "files") return row.path;
        if (section === "processes") return "PID " + row.pid + (row.parent ? "  ·  Parent " + row.parent : "");
        if (section === "spikes") return (row.apps?.length ? row.apps.map(a => a.name + " " + formatSize(a.written)).join("   ·   ") : row.name)
            + (row.commits == null ? "" : "   ·   Btrfs commits " + row.commits);
        return "";
    }
    Component.onCompleted: restart()
    Component.onDestruction: stop()
    onSectionChanged: {
        confirming = false;
        results.positionViewAtBeginning();
    }

    Process {
        id: capture
        command: ["python3", "-B", view.directory + "ssd_investigate.py", view.disk.id]
        stdout: SplitParser {
            onRead: data => {
                try { view.sample = JSON.parse(data); }
                catch (e) { view.error = "Invalid investigation sample"; }
            }
        }
        onExited: code => {
            if (code && !view.stopped) view.error = "Capture failed. Check that this drive is still connected.";
        }
    }
    Process {
        id: tracer
        command: ["python3", "-B", view.directory + "ssd_trace.py", view.disk.id]
        stdout: SplitParser {
            onRead: data => {
                try { view.traceReport = JSON.parse(data); }
                catch (e) { view.traceError = "Could not read file events"; }
            }
        }
        onExited: code => {
            if (view.tracing && code) {
                view.traceReport = null;
                view.traceError = code === 3 ? "Protected helper required. Run in a terminal first:\npython3 ~/.config/quickshell/lucidbar/ssd_trace.py --install\n"
                    : code === 126 || code === 127 ? "Administrator approval was cancelled or unavailable."
                    : "File trace unavailable. Check kernel eBPF support and permissions.";
            }
            view.tracing = false;
        }
    }
    component Reading: Text {
        color: Theme.subtext
        font.family: Theme.fontFamily
        font.pixelSize: Theme.dp(12)
        font.features: ({"tnum": 1})
        textFormat: Text.PlainText
        elide: Text.ElideRight
    }
    RowLayout {
        Layout.fillWidth: true
        ActivitySsdButton { objectName: "deepBack"; text: "‹ Back"; onClicked: view.back() }
        Reading {
            Layout.fillWidth: true
            font.pixelSize: Theme.dp(view.compact ? 15 : 19)
            font.weight: Font.DemiBold
            text: "Deep investigation"
            color: Theme.text
        }
        ActivitySsdButton {
            text: capture.running || view.tracing ? "Stop" : "Run again"
            onClicked: {
                if (capture.running || view.tracing) view.stop();
                else {
                    view.traceReport = null;
                    view.traceError = "";
                    view.restart();
                }
            }
        }
        ActivitySsdButton { text: "Close"; onClicked: view.dismissed() }
    }
    ActivityCard {
        Layout.fillWidth: true
        implicitHeight: Theme.dp(82)
        ColumnLayout {
            anchors.fill: parent
            anchors.margins: Theme.dp(10)
            spacing: Theme.dp(5)
            RowLayout {
                Reading { Layout.fillWidth: true; text: view.disk.model; color: Theme.text; font.weight: Font.DemiBold }
                Reading { text: (capture.running ? "Recording" : view.stopped ? "Stopped" : "Finished") + "  ·  " + (view.sample?.elapsed ?? 0) + " / 60 s" }
            }
            RowLayout {
                ActivityText {
                    Layout.fillWidth: true
                    text: "Written  " + view.formatSize(view.sample?.written)
                    strong: true
                    px: view.compact ? 12 : 15
                }
                ActivityText {
                    text: "Unattributed  " + view.formatSize(view.sample?.unattributed)
                        + (view.sample?.written ? "  ·  " + Math.round(view.percent) + "%" : "")
                    color: Theme.accent
                    strong: true
                    px: view.compact ? 12 : 15
                }
            }
            ActivityMeter { Layout.fillWidth: true; fraction: view.percent / 100 }
        }
    }
    RowLayout {
        Layout.fillWidth: true
        spacing: Theme.dp(2)
        Repeater {
            model: ["breakdown", "apps", "processes", "files", "containers", "spikes"]
            ActivitySsdButton {
                required property string modelData
                required property int index
                objectName: "deep-" + modelData
                Layout.fillWidth: true
                Layout.minimumWidth: 0
                Layout.preferredWidth: [80, 52, 82, 48, 65, 60][index]
                horizontalPadding: Theme.dp(3)
                selected: view.section === modelData
                text: [view.compact ? "Other" : "Unattributed", "Apps", "Processes", "Files", "Docker", "Spikes"][index]
                onClicked: view.section = modelData
            }
        }
    }
    Reading {
        Layout.fillWidth: true
        wrapMode: Text.WordWrap
        text: view.error || view.description()
    }
    RowLayout {
        visible: view.section === "files"
        Layout.fillWidth: true
        Reading {
            Layout.fillWidth: true
            wrapMode: Text.WordWrap
            text: view.confirming ? "Allow an administrator probe to see all users’ file paths and byte counts on this drive for 60 seconds? This view is temporary. File history runs separately."
                : view.tracing ? "File trace in progress" : "Temporary trace · history runs separately"
        }
        ActivitySsdButton {
            objectName: "traceFiles"
            text: view.confirming ? "Cancel" : view.tracing ? "Stop trace" : "Trace file bytes"
            onClicked: {
                if (view.tracing) {
                    view.tracing = false;
                    tracer.running = false;
                } else view.confirming = !view.confirming;
            }
        }
        ActivitySsdButton {
            objectName: "confirmTrace"
            visible: view.confirming
            text: "Authorize"
            selected: true
            onClicked: {
                view.confirming = false;
                view.traceError = "";
                view.traceReport = null;
                view.tracing = true;
                tracer.running = true;
            }
        }
    }
    ListView {
        id: results
        Layout.fillWidth: true
        Layout.fillHeight: true
        clip: true
        model: view.rows
        ScrollBar.vertical: ScrollBar {}
        Reading {
            anchors.centerIn: parent
            width: parent.width
            horizontalAlignment: Text.AlignHCenter
            visible: !results.count
            text: !view.sample && capture.running ? "Sampling drive activity…" : "No matching writes observed"
        }
        delegate: ColumnLayout {
            id: row
            required property var modelData
            width: results.width - Theme.dp(12)
            spacing: Theme.dp(4)
            Rectangle { Layout.fillWidth: true; implicitHeight: 1; color: Theme.divider }
            RowLayout {
                Layout.topMargin: Theme.dp(4)
                Layout.fillWidth: true
                Reading {
                    Layout.fillWidth: true
                    color: Theme.text
                    font.weight: Font.DemiBold
                    text: view.section === "spikes" ? Qt.formatTime(new Date(row.modelData.time * 1000), "hh:mm:ss")
                        : row.modelData.name + (view.section === "files" && row.modelData.pid ? "  ·  " + row.modelData.pid : "")
                }
                Reading {
                    color: Theme.accent
                    text: row.modelData.changes != null ? row.modelData.changes + (row.modelData.changes === 1 ? " change" : " changes") : view.formatSize(row.modelData.written)
                }
            }
            Reading {
                Layout.fillWidth: true
                text: view.detail(row.modelData)
                visible: text.length > 0
                wrapMode: Text.WrapAnywhere
            }
            Item { implicitHeight: Theme.dp(1) }
        }
    }
}
