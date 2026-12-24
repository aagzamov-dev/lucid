pragma Singleton
import QtQuick
import Quickshell
import Quickshell.Io
import qs

Singleton {
    id: root

    property var floatingDesktops: []
    readonly property var stageDesktops: StageManager.enabled ? StageManager.desktops : []

    function mode(id) {
        return stageDesktops.some(desktop => desktop.id === id) ? "stage" : (isTiling(id) ? "tiling" : "floating");
    }

    function parking(name) {
        return root.minimized(name) || String(name || "").indexOf("special:lucid-stage-") === 0;
    }

    function minimized(name) {
        return name === "special:minimized";
    }

    function workspaceOf(address) {
        const clean = String(address || "").replace(/^0x/, "");
        for (const desktop of stageDesktops) {
            if ((desktop.windows || []).some(window => String(window.address || "").replace(/^0x/, "") === clean))
                return desktop.id;
        }
        return 0;
    }

    function focusCommand(address) {
        const clean = String(address || "").replace(/^0x/, "");
        if (!/^[0-9a-fA-F]+$/.test(clean))
            return "function() end";
        const target = '"address:0x' + clean + '"';
        return 'function() local w=hl.get_window(' + target + ') if not w then return end '
            + 'local name=w.workspace and w.workspace.name '
            + 'if name=="special:minimized" then require("modules.desktop_modes").restore_minimized(w.address) return end '
            + 'local ok,stage=pcall(require,"modules.stage_manager") '
            + 'if ok and stage.is_parking(name) then stage.activate(w.address) else hl.dispatch(hl.dsp.focus({window=w})) end end';
    }

    function focus(address) {
        Quickshell.execDetached(["hyprctl", "eval", "(" + focusCommand(address) + ")()"]);
    }

    function isTiling(id) {
        return !root.floatingDesktops.includes(id);
    }

    function label(tiling) {
        return tiling === "stage" ? I18n.tr("Stage Manager") : ((tiling === true || tiling === "tiling") ? I18n.tr("Tiling") : I18n.tr("Floating"));
    }

    function icon(tiling) {
        return tiling === "stage" ? "view_carousel" : ((tiling === true || tiling === "tiling") ? "grid_view" : "filter_none");
    }

    FileView {
        path: Quickshell.env("HOME") + "/.config/lucid/desktop-modes.json"
        watchChanges: true
        preload: true
        printErrors: false
        onFileChanged: reload()
        onLoaded: {
            try {
                const ids = JSON.parse(text());
                if (Array.isArray(ids))
                    root.floatingDesktops = ids;
            } catch (error) {
                console.warn("Could not read desktop modes:", error);
            }
        }
    }
}
