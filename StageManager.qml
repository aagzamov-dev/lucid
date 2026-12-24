pragma Singleton
import QtQuick
import Quickshell
import Quickshell.Hyprland
import Quickshell.Io
import qs
import "lucidstage/StageState.js" as StageState

Singleton {
    id: root
    property var desktops: []
    property string error: ""
    readonly property string runtime: Quickshell.env("XDG_RUNTIME_DIR")
    readonly property string signature: Quickshell.env("HYPRLAND_INSTANCE_SIGNATURE")
    readonly property bool sessionAvailable: runtime !== "" && /^[A-Za-z0-9_.-]+$/.test(signature)
    readonly property bool enabled: Prefs.loaded && Prefs.stageEnabled && root.sessionAvailable
    property int surfaces: 0
    property bool stateHealthy: true
    property string pending: ""
    property bool pendingRaw: false
    signal switching(string monitor, string address)
    signal desktopRequested(string monitor)

    function call(expression, raw) {
        if (dispatcher.running) {
            root.pending = expression;
            root.pendingRaw = raw === true;
            return;
        }
        dispatcher.command = ["hyprctl", "eval", raw === true ? expression : "require('modules.stage_manager')." + expression];
        dispatcher.running = true;
        commandLimit.restart();
    }
    function address(value) {
        return StageState.address(value);
    }
    function syncPreviews(model, windows) {
        StageState.syncPreviews(model, windows);
    }
    function desktopFor(screen) {
        if (!root.enabled || !screen)
            return null;
        const monitor = Hyprland.monitorFor(screen);
        const id = monitor && monitor.activeWorkspace ? monitor.activeWorkspace.id : 0;
        return root.desktops.find(d => d.id === id && d.monitor === screen.name) || null;
    }
    function toplevel(value) {
        const a = root.address(value);
        return Monitors.windows.find(t => root.address(t.address) === a) || null;
    }
    function activate(monitor, value) {
        const a = root.address(value);
        if (root.enabled && a) {
            root.switching(monitor, a);
            root.commit(a);
        }
    }
    function activatePreviewClick(monitor, value) {
        const a = root.address(value);
        if (!root.enabled || !a)
            return;
        root.switching(monitor, a);
        // Keep the cursor guard and activation in one compositor evaluation.
        // The mouse path also works with the previously installed controller.
        const command = "local previous=hl.get_config('cursor.no_warps'); "
            + "assert(type(previous)=='boolean','Could not read cursor warp setting'); "
            + "local ok,result=pcall(function() hl.config({['cursor.no_warps']=true}); "
            + "return require('modules.stage_manager').activate('" + a + "') end); "
            + "local restored,restoreError=pcall(hl.config,{['cursor.no_warps']=previous}); "
            + "if not restored then error(restoreError) end; if not ok then error(result) end";
        root.call(command, true);
    }
    function commit(value) {
        const a = root.address(value);
        if (root.enabled && a)
            root.call("activate('" + a + "')");
    }
    function desktop(screen) {
        const d = root.desktopFor(screen);
        if (d && Prefs.stageDesktopClick) {
            root.desktopRequested(screen.name);
            root.call("desktop(" + Math.floor(d.id) + ")");
        }
    }
    function desktopClickable(screen) {
        return root.enabled && root.surfaces > 0 && Prefs.stageDesktopClick && !!root.desktopFor(screen);
    }
    onEnabledChanged: {
        root.stateHealthy = true;
        if (!root.enabled) {
            root.desktops = [];
            root.pending = "";
        } else
            stateFile.reload();
    }
    Connections {
        target: Prefs
        function onStageEnabledChanged() {
            configureDelay.restart();
        }
        function onStageRecentChanged() {
            configureDelay.restart();
        }
        function onStageRevealChanged() {
            configureDelay.restart();
        }
        function onStageDesktopClickChanged() {
            configureDelay.restart();
        }
    }
    Timer {
        id: configureDelay
        // Prefs persists its adapter after a 120ms debounce.
        interval: 200
        onTriggered: if (root.sessionAvailable)
            root.call("configure()")
    }
    Process {
        id: dispatcher
        onExited: {
            commandLimit.stop();
            if (root.pending && (root.enabled || root.pending === "configure()")) {
                const next = root.pending;
                const raw = root.pendingRaw;
                root.pending = "";
                root.pendingRaw = false;
                root.call(next, raw);
            }
        }
    }
    Timer {
        id: commandLimit
        interval: 3000
        onTriggered: {
            root.pending = "";
            dispatcher.running = false;
            root.stateHealthy = false;
            root.error = "Stage controller unavailable";
        }
    }
    Timer {
        interval: 1000
        running: root.enabled && root.surfaces > 0 && root.stateHealthy
        repeat: true
        triggeredOnStart: true
        onTriggered: if (!dispatcher.running)
            root.call("heartbeat()")
    }
    FileView {
        id: stateFile
        path: root.sessionAvailable ? root.runtime + "/lucid-stage-" + root.signature + "-state.json" : ""
        watchChanges: root.enabled
        preload: true
        printErrors: false
        onFileChanged: if (root.enabled)
            reload()
        onLoadFailed: {
            root.stateHealthy = false;
            root.desktops = [];
        }
        onLoaded: {
            try {
                const state = JSON.parse(text());
                root.stateHealthy = StageState.validState(state);
                root.desktops = root.stateHealthy ? state.desktops : [];
                root.error = String(state.error || "");
            } catch (e) {
                root.stateHealthy = false;
                root.desktops = [];
                root.error = "Stage state unavailable";
            }
        }
    }
}
