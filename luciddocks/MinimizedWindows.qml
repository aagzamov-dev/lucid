pragma ComponentBehavior: Bound
import QtQuick
import Quickshell
import Quickshell.Hyprland
import Quickshell.Io
import Quickshell.Wayland
import qs

Item {
    id: root

    readonly property alias model: windowsModel
    readonly property var parkedWindows: Monitors.windows.filter(window => DesktopModes.minimized(window.workspace?.name))
    required property var dockForOutput

    // The result owns its image URL. Retain the small image only while its
    // window is parked, and tear down the capture as soon as the grab finishes.
    property var snapshots: ({})
    property string pendingAddress: ""
    property var pendingImage: null
    property var captureSource: null
    property bool awaitingMove: false
    property var pendingDock: null
    property var pendingGeometry: null

    function address(window) {
        const value = String(window.address || "").toLowerCase();
        return value.startsWith("0x") ? value : "0x" + value;
    }

    function syncWindows() {
        const parked = new Map(root.parkedWindows.map(window => [root.address(window), window]));
        for (let i = windowsModel.count - 1; i >= 0; i--) {
            const key = windowsModel.get(i).windowAddress;
            if (!parked.delete(key)) {
                windowsModel.remove(i);
                delete root.snapshots[key];
            }
        }
        for (const [key, window] of parked) {
            const result = key === root.pendingAddress ? root.pendingImage : null;
            if (result)
                root.snapshots[key] = result;
            const info = window.lastIpcObject || {};
            const size = info.size;
            windowsModel.append({
                "windowAddress": key,
                "caption": window.title || info.title || "",
                "appClass": info.class || window.wayland?.appId || "",
                "aspect": size && size[0] > 0 && size[1] > 0 ? size[0] / size[1] : 1.5,
                "snapshotUrl": result ? String(result.url) : ""
            });
            if (key === root.pendingAddress && root.pendingDock)
                root.pendingDock.windowParked(key);
        }
        if (root.awaitingMove && root.parkedWindows.some(window => root.address(window) === root.pendingAddress))
            root.clearRequest();
    }

    function request(address, output, geometry) {
        if (!Prefs.dockOn || root.pendingAddress !== "" || !/^0x[0-9a-f]+$/.test(address))
            return;
        root.pendingAddress = address;
        const window = Monitors.windows.find(window => root.address(window) === address);
        const info = window?.lastIpcObject;
        const dock = root.dockForOutput(output || window?.monitor?.name || "");
        dock?.cancelRestoreFlight(address);
        root.pendingDock = dock?.revealForMinimize() ? dock : null;
        root.pendingGeometry = geometry || (info?.at && info?.size ? {
            x: info.at[0], y: info.at[1], width: info.size[0], height: info.size[1]
        } : null);
        const surface = root.visible ? window?.wayland || null : null;
        if (surface && root.pendingDock?.captureWindow(surface, (result, sharp) => {
            if (address === root.pendingAddress)
                root.commit(result, sharp);
        })) {
            deadline.restart();
        } else if (surface) {
            root.captureSource = surface;
            deadline.restart();
        } else {
            root.commit(null);
        }
    }

    function commit(result, sharp = false) {
        if (root.pendingAddress === "" || root.awaitingMove)
            return;
        root.pendingImage = result;
        root.awaitingMove = true;
        root.captureSource = null;
        deadline.restart();
        const animate = !!(sharp && root.pendingDock?.prepareMinimize(root.pendingAddress, root.pendingGeometry));
        Quickshell.execDetached(["hyprctl", "eval", "require('modules.desktop_modes').minimize('"
            + root.pendingAddress + "', " + animate + ")"]);
    }

    function primeRestore(dock, address) {
        const window = root.parkedWindows.find(window => root.address(window) === address);
        dock.primeRestore(address, window?.wayland);
    }

    function restore(dock, address) {
        const output = dock.screen?.name || "";
        if (!/^0x[0-9a-f]+$/.test(address))
            return;
        const monitor = /^[\w.-]+$/.test(output) ? output : "";
        const commit = sharp => {
            dock.stopMinimizeFlight(address);
            const duration = sharp && monitor && dock.prepareRestore(address) ? dock.restoreDuration : 0;
            dock.releaseMinimizeHold();
            Quickshell.execDetached(["hyprctl", "eval", "require('modules.desktop_modes').restore_minimized('"
                + address + "', '" + monitor + "', " + duration + ")"]);
        };
        if (!dock.consumeRestore(address, commit))
            commit(false);
    }

    function clearRequest() {
        deadline.stop();
        root.captureSource = null;
        root.pendingAddress = "";
        root.pendingImage = null;
        root.awaitingMove = false;
        root.pendingDock = null;
        root.pendingGeometry = null;
    }

    onParkedWindowsChanged: root.syncWindows()
    Component.onCompleted: root.syncWindows()

    ListModel {
        id: windowsModel
    }

    IpcHandler {
        target: "dock"

        function minimize(address: string): void {
            root.request(address.toLowerCase());
        }

        function minimizeAt(address: string, output: string, x: int, y: int, width: int, height: int): void {
            root.request(address.toLowerCase(), output, {x, y, width, height});
        }
    }

    Connections {
        target: Hyprland

        function onRawEvent(event) {
            const prefix = "lucid-dock-restored:";
            if (event.name !== "custom" || !event.data.startsWith(prefix))
                return;
            const [address, output, x, y, width, height] = event.data.slice(prefix.length).split(" ");
            root.dockForOutput(output)?.windowRestored(address.toLowerCase(), {
                x: Number(x), y: Number(y), width: Number(width), height: Number(height)
            });
        }
    }

    Timer {
        id: deadline

        interval: root.awaitingMove ? 700 : 130
        onTriggered: {
            if (root.awaitingMove)
                root.clearRequest();
            else
                root.commit(null);
        }
    }

    Loader {
        active: root.captureSource !== null
        sourceComponent: ScreencopyView {
            id: capture

            readonly property real snapshotScale: Math.min(1, 224 / Math.max(1, sourceSize.width), 140 / Math.max(1, sourceSize.height))
            captureSource: root.captureSource
            live: false
            constraintSize: Qt.size(224, 140)
            width: Math.max(1, Math.round(capture.sourceSize.width * capture.snapshotScale))
            height: Math.max(1, Math.round(capture.sourceSize.height * capture.snapshotScale))

            function grabSnapshot() {
                if (!capture.hasContent)
                    return;
                const address = root.pendingAddress;
                const size = Qt.size(capture.width, capture.height);
                if (!capture.grabToImage(result => {
                    if (root.pendingAddress === address)
                        root.commit(result);
                }, size))
                    root.commit(null);
            }

            onHasContentChanged: Qt.callLater(capture.grabSnapshot)
        }
    }
}
