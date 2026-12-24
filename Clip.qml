pragma Singleton

import QtQuick
import Quickshell
import Quickshell.Io
import Quickshell.Hyprland
import Quickshell.Wayland
import qs

// clipboard history. cliphist owns the store; the shell owns the wl-paste
// watchers that feed it, so history records for as long as the shell runs.
// Quickshell.clipboardText is no use here: a layer surface never holds
// keyboard focus, so wayland hands it nothing.
Singleton {
    id: root

    property bool probed: false
    property bool available: false
    // newest first, as cliphist lists them
    property var entries: []
    // Warm the first few thumbnails, then fill in the rest as rows appear.
    property var thumbs: ({})
    property var thumbQueue: []
    property string thumbPending: ""
    property bool refreshQueued: false
    property bool refreshing: false
    property string databaseId: ""
    property var deleteQueue: []
    property string lastList: ""
    property var target: null
    property var pasteTarget: null
    // the selected entry at full size, for the launcher's preview pane
    property var fulls: ({})
    property string fullWanted: ""
    property string textId: ""
    property string textBody: ""
    property bool textReady: false
    property bool textTruncated: false
    property string textWanted: ""
    readonly property int textLimit: 16000

    readonly property int listLimit: 300
    readonly property string thumbDir: (Quickshell.env("XDG_RUNTIME_DIR") || Quickshell.env("HOME") + "/.cache") + "/lucid-clip"
    readonly property bool watching: root.available && Prefs.clipboardEnabled

    function refresh() {
        if (!root.available)
            return;

        if (root.refreshing) {
            root.refreshQueued = true;
            return;
        }
        root.refreshing = true;
        if (listProc.running)
            listProc.write("refresh\n");
        else
            listProc.running = true;
    }

    // "[[ binary data 516 KiB png 1614x854 ]]"; anything but an image comes
    // without the dimensions, and is no use to a thumbnail
    function binaryInfo(preview) {
        var m = preview.match(/^\[\[ binary data (\S+ \S+)(?: (\S+))?(?: (\d+)x(\d+))? \]\]$/);
        if (!m)
            return null;

        return {
            "size": m[1],
            "format": (m[2] || "").toLowerCase(),
            "width": m[3] ? parseInt(m[3], 10) : 0,
            "height": m[4] ? parseInt(m[4], 10) : 0
        };
    }

    // "PNG · 637×541 · 225 KiB"
    function imageMeta(info) {
        return info.format.toUpperCase() + " · " + info.width + "×" + info.height + " · " + info.size;
    }

    // text that is a colour, a link or an address is shown as one
    function textKind(preview) {
        var t = preview.trim();
        var hex = t.match(/^#([0-9a-f]{3}|[0-9a-f]{6}|[0-9a-f]{8})$/i);
        if (hex) {
            var h = hex[1];
            if (h.length === 3)
                h = h[0] + h[0] + h[1] + h[1] + h[2] + h[2];

            var rgb = h.substring(0, 6);
            var r = parseInt(rgb.substring(0, 2), 16), g = parseInt(rgb.substring(2, 4), 16), b = parseInt(rgb.substring(4, 6), 16);
            return {
                "kind": "color",
                // Qt reads 8 digits as #AARRGGBB, CSS writes #RRGGBBAA
                "color": "#" + (h.length === 8 ? h.substring(6) + rgb : rgb),
                "darkColor": 0.2126 * r + 0.7152 * g + 0.0722 * b < 140
            };
        }
        if (/^[a-z][a-z0-9+.-]*:\/\/\S+$/i.test(t))
            return {
                "kind": "url"
            };

        if (/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(t))
            return {
                "kind": "email"
            };

        return {
            "kind": "text"
        };
    }

    function parseList(text) {
        var out = [];
        var lines = text.split("\n");
        for (var i = 0; i < lines.length && out.length < root.listLimit; i++) {
            var line = lines[i];
            if (line === "")
                continue;

            var tab = line.indexOf("\t");
            if (tab <= 0)
                continue;

            var id = line.substring(0, tab);
            var preview = line.substring(tab + 1);
            var info = root.binaryInfo(preview);
            var isImage = info !== null && info.width > 0;
            var text = info === null ? root.textKind(preview) : null;
            out.push({
                "id": id,
                "preview": isImage ? I18n.tr("Image") : (info !== null ? I18n.tr("Binary data") : preview),
                "isImage": isImage,
                "meta": isImage ? root.imageMeta(info) : (info !== null ? (info.format !== "" ? info.format + " · " : "") + info.size : ""),
                "kind": isImage ? "image" : (info !== null ? "binary" : text.kind),
                "color": text && text.color ? text.color : "",
                "darkColor": !!(text && text.darkColor),
                "width": info !== null ? info.width : 0,
                "height": info !== null ? info.height : 0
            });
        }
        return out;
    }

    function adopt(listing, database) {
        if (database !== root.databaseId) {
            root.thumbs = ({});
            root.fulls = ({});
            root.thumbQueue = [];
            root.fullWanted = "";
            root.textWanted = "";
            root.textId = "";
            root.textBody = "";
            root.textReady = false;
            root.deleteQueue = [];
            root.databaseId = database;
        } else if (listing === root.lastList) {
            return;
        }

        root.lastList = listing;
        const rows = root.parseList(listing);
        const ids = new Set(rows.map(row => row.id));
        root.thumbQueue = root.thumbQueue.filter(id => ids.has(id));
        for (const cache of [root.thumbs, root.fulls]) {
            for (const id in cache) {
                if (!ids.has(id))
                    delete cache[id];
            }
        }
        if (!ids.has(root.textId)) {
            root.textBody = "";
            root.textId = "";
            root.textReady = false;
        }
        root.entries = rows;
        for (const row of rows.slice(0, 3)) {
            if (row.isImage)
                root.requestThumb(row.id);
        }
    }

    function copy(id) {
        root.writeClipboard(id, null);
    }

    function captureTarget() {
        root.target = Hyprland.activeToplevel;
        // Immediately after reload, Hyprland may still be waiting for its first focus event.
        if (!root.target && ToplevelManager.activeToplevel)
            root.target = Hyprland.toplevels.values.find(t => t.wayland === ToplevelManager.activeToplevel) || null;
        root.pasteTarget = null;
        pasteTimer.stop();
    }

    function paste(id) {
        root.writeClipboard(id, root.target);
    }

    // An external swap need not emit a clipboard event. Check again at action time.
    function historyCommand(action, id) {
        const guard = 'db=$(cliphist version 2>&1 | sed -n "s/^db-path\\t//p"); '
            + '[[ -n "$2" && "$(stat -Lc %d:%i -- "$db")" == "$2" ]] || exit 75; ';
        return ["bash", "-o", "pipefail", "-c", guard + action, "bash", String(id), root.databaseId];
    }

    function writeClipboard(id, target) {
        if (!root.available || !id || copyProc.running)
            return;

        pasteTimer.stop();
        root.pasteTarget = target;
        copyProc.command = root.historyCommand('cliphist -db-path "$db" decode "$1" | wl-copy', id);
        copyProc.running = true;
    }

    Process {
        id: copyProc
        onExited: code => {
            if (code === 75)
                root.refresh();
            else if (code === 0 && root.pasteTarget)
                pasteTimer.restart();
        }
    }

    // Let the launcher release keyboard focus. Never paste into a different app.
    Timer {
        id: pasteTimer
        interval: 80
        onTriggered: root.sendPaste()
    }

    function sendPaste() {
        const target = root.pasteTarget;
        if (!target || Hyprland.activeToplevel !== target)
            return;

        const app = (target.wayland && target.wayland.appId) || (target.lastIpcObject || {}).class || "";
        const terminal = /(?:^|[.-])(kitty|foot|footclient|alacritty|wezterm|konsole|ghostty|gnome[.-]terminal|xfce4-terminal|tilix|ptyxis)(?:$|[.-])/i.test(app);
        const mods = terminal ? "CTRL SHIFT" : "CTRL";
        const address = String(target.address).replace(/^0x/, "");
        if (/^[0-9a-f]+$/i.test(address))
            Hyprland.dispatch('hl.dsp.send_shortcut{ window = "address:0x' + address + '", mods = "' + mods + '", key = "v" }');
    }

    function remove(id) {
        if (!root.available || id === "")
            return;

        var q = root.deleteQueue.slice();
        q.push(String(id));
        root.deleteQueue = q;
        root.pumpDeletes();
    }

    function pumpDeletes() {
        if (deleteProc.running || root.deleteQueue.length === 0)
            return;

        var q = root.deleteQueue.slice();
        var id = q.shift();
        root.deleteQueue = q;
        deleteProc.command = root.historyCommand('printf %s "$1" | cliphist -db-path "$db" delete', id);
        deleteProc.running = true;
    }

    function wipe() {
        if (!root.available || wipeProc.running)
            return;

        wipeProc.command = root.historyCommand('cliphist -db-path "$db" wipe', "");
        wipeProc.running = true;
    }

    // delegates ask on completion rather than from a binding, so nothing
    // mutates state while the binding it feeds is being evaluated
    function requestThumb(id) {
        if (!root.available || id === "" || root.thumbs[id] !== undefined)
            return;

        if (root.thumbQueue.indexOf(id) !== -1 || (root.thumbPending === id && thumbProc.database === root.databaseId))
            return;

        var q = root.thumbQueue.slice();
        q.push(id);
        root.thumbQueue = q;
        root.pumpThumbs();
    }

    function pumpThumbs() {
        if (thumbProc.running || root.thumbQueue.length === 0)
            return;

        var q = root.thumbQueue.slice();
        var id = q.shift();
        root.thumbQueue = q;
        root.thumbPending = id;
        thumbProc.database = root.databaseId;
        thumbProc.command = ["sh", "-c", 'umask 077; d="$1"; i="$2"; mkdir -p "$d" || exit 1; '
            + '(cliphist decode "$i" | magick "-[0]" -thumbnail 160x120 "png:$d/$i.part" 2>/dev/null '
            + '|| cliphist decode "$i" > "$d/$i.part") && mv "$d/$i.part" "$d/$i" || { rm -f "$d/$i.part"; exit 1; }',
            "sh", root.thumbDir, String(id)];
        thumbProc.running = true;
    }

    function setThumb(id, url) {
        var t = {};
        for (var k in root.thumbs) t[k] = root.thumbs[k];
        t[id] = url;
        root.thumbs = t;
    }

    // a cached path whose file has since gone lets the next request re-decode
    function invalidateThumb(id) {
        if (id === "" || root.thumbs[id] === undefined)
            return;

        var t = {};
        for (var k in root.thumbs) {
            if (k !== id)
                t[k] = root.thumbs[k];

        }
        root.thumbs = t;
    }

    function entry(id) {
        for (var i = 0; i < root.entries.length; i++) {
            if (root.entries[i].id === id)
                return root.entries[i];

        }
        return null;
    }

    // the original bytes, for the preview; one decode at a time, and only the
    // last entry asked for is worth decoding next
    function requestFull(id) {
        if (!root.available || id === "" || root.fulls[id] !== undefined)
            return;

        root.fullWanted = id;
        if (!fullProc.running)
            root.startFull();

    }

    function startFull() {
        var id = root.fullWanted;
        root.fullWanted = "";
        if (id === "" || root.fulls[id] !== undefined || !root.entry(id))
            return;

        fullProc.fullId = id;
        fullProc.database = root.databaseId;
        fullProc.command = ["sh", "-c", "d=\"$1\"; i=\"$2\"; mkdir -p \"$d\" && chmod 700 \"$d\" || exit 1; " + "cliphist decode \"$i\" > \"$d/full-$i.part\" && mv \"$d/full-$i.part\" \"$d/full-$i\" || { rm -f \"$d/full-$i.part\"; exit 1; }", "sh", root.thumbDir, String(id)];
        fullProc.running = true;
    }

    // the whole text, up to textLimit, for the preview
    function loadText(id) {
        if (!root.available || id === "")
            return;

        if (root.textId === id && (root.textReady || textProc.running))
            return;

        root.textWanted = id;
        if (!textProc.running)
            root.startText();

    }

    function startText() {
        var id = root.textWanted;
        root.textWanted = "";
        if (id === "")
            return;

        root.textId = id;
        root.textReady = false;
        textProc.command = ["sh", "-c", "cliphist decode \"$1\" | head -c " + (root.textLimit + 1), "sh", String(id)];
        textProc.running = true;
    }

    Process {
        id: fullProc

        property string fullId: ""
        property string database: ""

        onExited: (code) => {
            if (fullProc.database === root.databaseId && root.entry(fullProc.fullId)) {
                const url = code === 0 ? "file://" + root.thumbDir + "/full-" + fullProc.fullId : "";
                root.fulls = Object.assign({}, root.fulls, { [fullProc.fullId]: url });
            } else if (code === 0) {
                Quickshell.execDetached(["rm", "-f", root.thumbDir + "/full-" + fullProc.fullId]);
            }
            if (root.fullWanted !== "")
                root.startFull();

        }
    }

    Process {
        id: textProc

        // a newer request waiting means this text is already stale
        stdout: StdioCollector {
            onStreamFinished: {
                if (root.textWanted !== "" || !root.textId)
                    return;

                var body = this.text;
                root.textTruncated = body.length > root.textLimit;
                root.textBody = root.textTruncated ? body.substring(0, root.textLimit) : body;
                root.textReady = true;
            }
        }

        onExited: {
            if (root.textWanted !== "")
                root.startText();

        }
    }

    Process {
        id: probeProc

        running: true
        command: ["sh", "-c", "command -v cliphist >/dev/null 2>&1 && command -v wl-paste >/dev/null 2>&1"]
        onExited: (code) => {
            root.available = code === 0;
            root.probed = true;
            if (root.available)
                root.refresh();

        }
    }

    // Update the in-memory list after stores, even while the launcher is closed.
    function watchCommand(type) {
        return ["wl-paste", "--type", type, "--watch", "sh", "-c", "cliphist store && echo stored"];
    }

    Process {
        running: root.watching
        command: root.watchCommand("text")
        stdout: SplitParser { onRead: refreshTimer.restart() }
    }

    Process {
        running: root.watching
        command: root.watchCommand("image")
        stdout: SplitParser { onRead: refreshTimer.restart() }
    }

    Timer {
        id: refreshTimer
        interval: 40
        onTriggered: root.refresh()
    }

    // Sleep until the oldest entry expires. Stores and opens request a refresh directly.
    Timer {
        id: expiryTimer
        onTriggered: root.refresh()
    }

    Process {
        id: listProc
        command: ["python3", "-S", Quickshell.shellPath("luciddocks/cliphistory.py"), root.thumbDir]
        stdinEnabled: true
        stdout: SplitParser {
            onRead: data => {
                const result = JSON.parse(data);
                if (result && result.retry) {
                    expiryTimer.interval = 2000;
                    expiryTimer.restart();
                } else if (result) {
                    expiryTimer.stop();
                    if (result.expires) {
                        expiryTimer.interval = Math.max(1, result.expires * 1000 - Date.now());
                        expiryTimer.start();
                    }
                    root.adopt(result.listing, result.database);
                }
                root.refreshing = false;
                if (root.refreshQueued) {
                    root.refreshQueued = false;
                    root.refresh();
                }
            }
        }
        onExited: {
            root.refreshing = false;
            expiryTimer.interval = 5000;
            expiryTimer.restart();
        }
    }

    Process {
        id: deleteProc

        onExited: code => {
            if (code === 75)
                root.deleteQueue = [];
            if (root.deleteQueue.length > 0)
                root.pumpDeletes();
            else
                root.refresh();
        }
    }

    Process {
        id: wipeProc

        onExited: root.refresh()
    }

    Process {
        id: thumbProc
        property string database: ""

        onExited: (code) => {
            if (thumbProc.database === root.databaseId && root.entry(root.thumbPending))
                root.setThumb(root.thumbPending, code === 0 ? "file://" + root.thumbDir + "/" + root.thumbPending : "");
            else if (code === 0)
                Quickshell.execDetached(["rm", "-f", root.thumbDir + "/" + root.thumbPending]);
            root.thumbPending = "";
            root.pumpThumbs();
        }
    }

}
