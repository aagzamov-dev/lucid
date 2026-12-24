pragma ComponentBehavior: Bound
import QtQuick
import Quickshell.Wayland
import qs
import "DockMotion.js" as Motion

Item {
    id: root

    property string address: ""
    property var captureSource: null
    property var captureFinished: null
    property bool captureThumbnail: false
    property string restoreCaptureAddress: ""
    property var restoreOnCapture: null
    property bool restoring: false
    property bool hideDockOnRestore: false
    property bool parked: false
    property var startRect: null
    property var destination: null
    property var restoreAcknowledgment: null
    property real progress: 0
    property var frame: null
    signal finished(string address, bool restoring)
    signal releaseRestore(string address, var acknowledge)

    readonly property bool active: root.address !== ""
    readonly property bool holdsDock: root.active && (!root.restoring || (!root.hideDockOnRestore && root.progress < 0.80))
    readonly property int restoreDuration: Theme.ms(230)
    readonly property ScreencopyView captureItem: flightCapture.item as ScreencopyView
    readonly property bool hasCapture: root.captureItem?.hasContent ?? false
    readonly property size captureSize: root.captureItem?.sourceSize ?? Qt.size(0, 0)

    function capture(source, thumbnail, completed) {
        if (!source || root.active || root.captureSource || root.captureFinished)
            return false;
        root.captureFinished = completed;
        root.captureThumbnail = thumbnail;
        root.captureSource = source;
        captureDeadline.restart();
        return true;
    }

    function completeCapture(result, sharp) {
        const completed = root.captureFinished;
        if (!completed)
            return;
        root.captureFinished = null;
        captureDeadline.stop();
        completed(result, sharp);
        if (!root.active && !restoreExpiry.running)
            root.captureSource = null;
    }

    function primeRestore(source, address) {
        if (!root.capture(source, false, (_, sharp) => {
            const tapped = root.restoreOnCapture;
            root.restoreOnCapture = null;
            if (tapped || !sharp)
                root.restoreCaptureAddress = "";
            if (tapped)
                tapped(sharp);
            else if (sharp)
                restoreExpiry.restart();
        }))
            return false;
        root.restoreCaptureAddress = address;
        return true;
    }

    function consumeRestore(address, tapped) {
        if (address !== root.restoreCaptureAddress)
            return false;
        if (root.restoreOnCapture)
            return true;
        if (root.captureFinished) {
            root.restoreOnCapture = tapped;
            return true;
        }
        restoreExpiry.stop();
        root.restoreCaptureAddress = "";
        tapped(root.hasCapture);
        if (!root.active)
            root.captureSource = null;
        return true;
    }

    function cancelRestoreCapture(address) {
        if (!root.restoreCaptureAddress || address !== root.restoreCaptureAddress)
            return;
        restoreExpiry.stop();
        root.restoreCaptureAddress = "";
        if (root.restoreOnCapture) {
            root.completeCapture(null, false);
        } else {
            root.captureFinished = null;
            captureDeadline.stop();
            root.captureSource = null;
        }
    }

    function prepare(address, start, restoring) {
        if (root.active || !root.hasCapture || !start)
            return false;
        root.restoring = restoring;
        root.startRect = start;
        root.frame = start;
        root.progress = 0;
        root.address = address;
        timeout.restart();
        return true;
    }

    function play(destination, hideDock = false) {
        if (!root.active || shrink.running)
            return;
        timeout.stop();
        root.hideDockOnRestore = hideDock;
        root.destination = destination;
        root.updateFrame();
        shrink.restart();
    }

    function updateFrame() {
        if (!root.destination)
            return;
        const end = root.destination();
        if (end)
            root.frame = Motion.interpolateRect(root.startRect, end, root.progress);
    }

    function finish() {
        if (!root.active)
            return;
        const address = root.address;
        const restoring = root.restoring;
        shrink.stop();
        timeout.stop();
        handoffDeadline.stop();
        if (restoring && !root.restoreAcknowledgment)
            root.releaseRestore(address, null);
        root.restoreAcknowledgment = null;
        root.address = "";
        root.hideDockOnRestore = false;
        root.captureSource = null;
        root.startRect = null;
        root.frame = null;
        root.parked = false;
        root.destination = null;
        root.finished(address, restoring);
    }

    function finishFlight() {
        if (!root.restoring) {
            root.finish();
            return;
        }
        // Hyprland unhides the real window before finishing this IPC command.
        // Hold the final frame over it until then, with a bounded fallback.
        const acknowledge = () => {
            if (root.restoreAcknowledgment === acknowledge)
                root.finish();
        };
        root.restoreAcknowledgment = acknowledge;
        handoffDeadline.restart();
        root.releaseRestore(root.address, acknowledge);
    }

    onProgressChanged: root.updateFrame()

    Loader {
        id: flightCapture

        active: root.captureSource !== null
        x: root.frame ? root.frame.x + (root.frame.width - width) / 2 : root.width
        y: root.frame ? root.frame.y + (root.frame.height - height) / 2 : 0
        sourceComponent: ScreencopyView {
            id: captureView

            readonly property real sourceWidth: Math.max(1, captureView.sourceSize.width)
            readonly property real sourceHeight: Math.max(1, captureView.sourceSize.height)
            readonly property real thumbnailScale: Math.min(1, 224 / sourceWidth, 140 / sourceHeight)
            readonly property real scaleToBounds: root.frame
                ? Math.min(root.frame.width / sourceWidth, root.frame.height / sourceHeight)
                : thumbnailScale

            width: Math.max(1, Math.round(captureView.sourceWidth * captureView.scaleToBounds))
            height: Math.max(1, Math.round(captureView.sourceHeight * captureView.scaleToBounds))
            captureSource: root.captureSource
            live: false
            smooth: true

            function captured() {
                if (!captureView.hasContent || !root.captureFinished)
                    return;
                if (!root.captureThumbnail) {
                    root.completeCapture(null, true);
                    return;
                }
                // Keep the original frame on the GPU for the animation. The
                // only readback is exactly the size of the persistent tile.
                const pending = root.captureFinished;
                if (!captureView.grabToImage(result => {
                    if (root.captureFinished === pending && root.captureItem === captureView)
                        root.completeCapture(result, true);
                }, Qt.size(captureView.width, captureView.height)))
                    root.completeCapture(null, true);
            }

            onHasContentChanged: Qt.callLater(captureView.captured)
        }
    }

    NumberAnimation {
        id: shrink
        target: root
        property: "progress"
        from: 0
        to: 1
        duration: root.restoring ? root.restoreDuration : Theme.ms(280)
        easing.type: root.restoring ? Easing.OutQuad : Easing.InOutCubic
        onFinished: root.finishFlight()
    }

    Timer {
        id: handoffDeadline
        interval: 100
        onTriggered: root.finish()
    }

    Timer {
        id: restoreExpiry
        interval: 220
        onTriggered: root.cancelRestoreCapture(root.restoreCaptureAddress)
    }

    Timer {
        id: captureDeadline
        interval: 110
        onTriggered: root.completeCapture(null, root.hasCapture)
    }

    Timer {
        id: timeout
        interval: 650
        onTriggered: root.finish()
    }
}
