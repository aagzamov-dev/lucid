import QtQuick
import Quickshell.Io
import qs

Item {
    id: history
    required property string script
    required property bool active
    required property bool previewing
    onPreviewingChanged: if (!previewing) {
        cancel()
        if (active) refresh()
    }
    property var items: []
    property string historyKey: ""
    property string previewPath: ""
    property string previewError: ""
    property string samplePath: ""
    property int received: 0
    property int total: 0
    property var queued: null
    property int generation: 0
    readonly property bool loading: reader.running
    readonly property bool removing: removal.running
    signal failed(string message)

    onActiveChanged: if (active) refresh()
    // Also expire old previews during long desktop sessions.
    Timer { interval: 3600000; running: true; repeat: true; onTriggered: history.refresh() }

    function refresh() {
        if (reader.running) reader.again = true
        else reader.running = true
    }
    function forget(key) {
        if (removal.running) return
        removal.command = ["python3", script, "forget", key || "--all"]
        removal.running = true
    }
    function cancel() {
        generation++
        queued = null
        // A process that published its reply can finish flushing its browser profile.
        if (viewer.running && !previewPath && !previewError) viewer.running = false
        historyKey = samplePath = previewPath = previewError = ""
        received = total = 0
    }
    function show(row, path, retry) {
        cancel()
        // Send preview metadata only. Inline images stay on the selected card.
        queued = {
            row: {
                source: row.source,
                category: row.category,
                remote: row.remote,
                path,
                thumb: row.thumb?.startsWith("data:") ? "" : row.thumb,
                video: row.video === true,
                likeKey: row.likeKey,
                width: row.width,
                height: row.height
            },
            retry
        }
        start()
    }
    function start() {
        if (!queued || viewer.inFlight) return
        const {row, retry} = queued
        queued = null
        viewer.token = generation
        viewer.inFlight = true
        const args = ["python3", script, "preview", "--progressive"]
        if (retry) args.push("--retry")
        viewer.command = args
        viewer.stdinEnabled = true
        viewer.running = true
        viewer.write(JSON.stringify(row) + "\n")
        viewer.stdinEnabled = false
    }
    Process {
        id: viewer
        property int token: -1
        property bool inFlight: false
        stdout: SplitParser {
            onRead: line => {
                if (viewer.token !== history.generation || !line.trim()) return
                try {
                    const reply = JSON.parse(line)
                    if (reply.sample) {
                        history.samplePath = reply.sample
                    } else if (typeof reply.received === "number") {
                        history.received = reply.received
                        history.total = reply.total || 0
                    } else {
                        history.historyKey = reply.historyKey || ""
                        history.previewPath = reply.path || ""
                        history.previewError = reply.error || ""
                    }
                } catch (_) { history.previewError = I18n.tr("Preview unavailable") }
            }
        }
        onExited: {
            inFlight = false
            if (token === history.generation && !history.previewPath && !history.previewError)
                history.previewError = I18n.tr("Preview unavailable")
            if (history.queued) Qt.callLater(history.start)
            else if (history.active && !history.previewing) history.refresh()
        }
    }
    Process {
        id: reader
        property bool again: false
        command: ["python3", history.script, "history"]
        onExited: if (again) { again = false; Qt.callLater(history.refresh) }
        stdout: StdioCollector {
            onStreamFinished: {
                try {
                    const reply = JSON.parse(text)
                    if (reply.error) history.failed(reply.error)
                    else if (history.active && !history.previewing) history.items = reply.items
                } catch (_) { history.failed(I18n.tr("Could not read history")) }
            }
        }
    }
    Process {
        id: removal
        onExited: history.refresh()
        stdout: StdioCollector {
            onStreamFinished: {
                try {
                    const reply = JSON.parse(text)
                    if (reply.error) history.failed(reply.error)
                } catch (_) { history.failed(I18n.tr("Could not remove preview")) }
            }
        }
    }
}
