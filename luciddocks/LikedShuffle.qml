import QtQuick
import Quickshell.Io
import qs

Item {
    id: shuffle

    required property string currentPath
    required property bool allowVideo
    property bool galleryEnabled: true
    onGalleryEnabledChanged: if (!galleryEnabled) stop()
    readonly property int minutes: intervalMinutes
    readonly property bool busy: reader.running
    readonly property bool suspended: Lockscreen.arming || Lockscreen.locked
    readonly property int period: minutes * 60000
    property double deadline: 0
    property int remainingMs: 0
    readonly property string message: status
    signal chosen(string path)

    property int intervalMinutes: 0
    property string status: ""
    property int queuedStep: 0
    property var backStack: []
    property var forwardStack: []
    property var played: new Set()
    readonly property string script: decodeURIComponent(Qt.resolvedUrl("wallpaper-library.py").toString().slice(7))

    onCurrentPathChanged: {
        if (reader.running) reader.discard = true
        if (minutes && !suspended) schedule(period)
    }
    onSuspendedChanged: {
        if (suspended) {
            queuedStep = 0
            reader.discard = true
            if (rotation.running) {
                remainingMs = Math.max(1, Math.min(period, deadline - Date.now()))
                rotation.stop()
            }
        } else if (minutes) {
            schedule(remainingMs)
        }
    }

    function schedule(delay) {
        rotation.interval = delay
        deadline = Date.now() + delay
        rotation.restart()
    }

    function start(value) {
        if (!galleryEnabled || suspended) return
        if (!Number.isInteger(value) || value < 1 || value > 1440) {
            status = I18n.tr("Enter a whole number of minutes from 1 to 1440.")
            return
        }
        intervalMinutes = value
        schedule(period)
        pick()
    }

    function stop() {
        intervalMinutes = 0
        rotation.stop()
        queuedStep = 0
        reader.discard = true
        status = ""
    }

    function previous() { request(-1) }
    function pick() { request(1) }

    function request(step) {
        // Only manual steps can reach here during a secure lock. The timer stays paused.
        if (Lockscreen.arming || (Lockscreen.locked && !Lockscreen.secure)) return
        status = ""
        if (reader.running) {
            queuedStep = step
            return
        }
        queuedStep = 0
        reader.step = step
        reader.discard = false
        reader.running = true
    }

    function chooseFrom(items, step) {
        const paths = [...new Set(items.filter(item => typeof item.path === "string"
            && item.path.startsWith("/") && (allowVideo || !item.video)).map(item => item.path))]
        if (!paths.length) {
            stop()
            status = I18n.tr("No eligible wallpapers in Liked.")
            return
        }

        played = new Set(paths.filter(path => played.has(path) || path === currentPath))
        const eligible = paths.filter(path => path !== currentPath)
        // Recheck history against today's likes, including the live wallpaper setting.
        const history = step < 0 ? backStack : forwardStack
        const reverse = step < 0 ? forwardStack : backStack
        let path
        while (history.length && !path) {
            const candidate = history.pop()
            if (eligible.includes(candidate)) path = candidate
        }
        let remaining = eligible.filter(path => !played.has(path))
        if (!path && !remaining.length) {
            played.clear()
            remaining = eligible
        }
        if (!path && remaining.length)
            path = remaining[Math.floor(Math.random() * remaining.length)]
        if (path) {
            if (paths.includes(currentPath)) {
                reverse.push(currentPath)
                if (reverse.length > 100) reverse.shift()
            }
            played.add(path)
            chosen(path)
        }

        if (paths.length < 2 && (minutes || !eligible.length)) {
            stop()
            status = I18n.tr("Add another wallpaper to Liked to shuffle.")
        }
    }

    Timer {
        id: rotation
        onTriggered: {
            if (shuffle.suspended || !shuffle.minutes) return
            shuffle.schedule(shuffle.period)
            if (!shuffle.busy) shuffle.pick()
        }
    }

    Process {
        id: reader
        property bool discard: false
        property int step: 1
        command: ["python3", shuffle.script, "likes", "--shuffle"]

        stdout: StdioCollector {
            onStreamFinished: {
                if (reader.discard) return
                try {
                    const result = JSON.parse(text)
                    if (result.error) shuffle.status = result.error
                    else shuffle.chooseFrom(result.items, reader.step)
                } catch (_) { shuffle.status = I18n.tr("Could not load liked wallpapers.") }
            }
        }

        onExited: code => {
            if (!discard && code !== 0) shuffle.status = I18n.tr("Could not load liked wallpapers.")
            if (shuffle.queuedStep) Qt.callLater(() => { if (shuffle.queuedStep) shuffle.request(shuffle.queuedStep) })
        }
    }
}
