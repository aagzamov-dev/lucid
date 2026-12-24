import QtQuick
import QtQuick.Layouts
import QtMultimedia
import Quickshell
import Quickshell.Io
import Quickshell.Widgets
import qs
import qs.lucidui
import "Gallery.js" as Gallery

Item {
    id: root
    required property var localModel
    required property var shuffle
    required property string appliedPath
    required property bool live
    signal chosen(string path)
    signal closeRequested()
    signal backRequested()
    signal kindRequested(string kind)

    readonly property var sources: ["Local", "Downloaded", "OS Wallpapers", "Joao Wallpapers"]
    readonly property var onlineProviders: ["Wallhaven", "Konachan", "WallpaperWaifu"]
    readonly property string managedDirectory: Quickshell.env("HOME") + "/Pictures/wallpapers/Downloaded/"
    property string mode: "local"
    readonly property bool wall: mode === "wall"
    readonly property bool savedOnline: mode === "saved"
    readonly property bool onlineMode: wall || savedOnline
    property string lastOnlineMode: "wall"
    property string savedProviderFilter: ""
    property var savedOnlineItems: []
    readonly property bool liked: mode === "liked"
    readonly property bool history: mode === "history"
    property var likedItems: []
    readonly property string shuffleFilter: ["all", "excluded"].includes(Prefs.wallpaperShuffleFilter) ? Prefs.wallpaperShuffleFilter : "enabled"
    property var pendingUnlike: null
    readonly property var likedKeys: {
        const keys = new Map()
        for (const item of likedItems) {
            keys.set(item.likeKey, item)
            keys.set(item.path, item)
        }
        return keys
    }
    // Keep one grid and store only the controls and position for each tab.
    property var tabViews: ({})
    property bool restoringView: false
    property string onlineProvider: "Wallhaven"
    readonly property var feed: feedFor(onlineProvider)
    function feedFor(source) {
        return source === "WallpaperWaifu" ? waifuFeed : source === "Konachan" ? konaFeed : wallFeed
    }
    readonly property string viewKey: wall ? feed.provider : mode
    readonly property bool browsing: wall && visible && !live
    readonly property var choices: ({
        topic: feed.topics,
        ratio: [["", "Any ratio"], ["16x9","16:9"], ["16x10","16:10"], ["21x9","21:9"], ["32x9","32:9"], ["4x3","4:3"], ["9x16","9:16"], ["1x1","1:1"]],
        colorCode: [["","Color"], ["660000","Red"], ["ff9900","Orange"], ["ffff00","Yellow"], ["77cc33","Green"], ["0099cc","Blue"], ["663399","Purple"], ["ea4c88","Pink"], ["000000","Black"], ["ffffff","White"]],
        sorting: feed.konachan ? [["date_added","Latest"], ["favorites","Top score"]] : [["date_added","Latest"], ["hot","Hot"], ["relevance","Relevance"], ["random","Random"], ["views","Views"], ["favorites","Favorites"], ["toplist","Toplist"]],
        range: [["1d","Day"], ["3d","3 days"], ["1w","Week"], ["1M","Month"], ["3M","3 months"], ["6M","6 months"], ["1y","Year"]]
    })
    property Item filterTrigger: null
    function switchMode(next, source = onlineProvider) {
        if ((mode === next && (next !== "wall" || source === onlineProvider)) || saving) return
        shuffleBar.editing = false
        saveView()
        restoringView = true
        if (live && next !== "local") kindRequested("wallpaper")
        onlineProvider = source
        mode = next
        if (onlineMode) lastOnlineMode = next
        message = menu = ""
        preview = false
        const view = tabViews[viewKey]
        search.text = view?.query || ""
        resolution = view?.resolution || 0
        selectedKey = view?.selection || ""
        scrollOffset = view?.offset ?? 0
        filters.contentX = view?.filtersX || 0
        Qt.callLater(restoreView)
        if (liked) refreshLikes()
        else load(false)
        focusField()
    }
    function submitSearch(force) {
        if (!wall || menu || preview || confirming) return
        message = ""
        feed.submit(force)
    }
    property int sourceIndex: 0
    readonly property string provider: wall ? feed.provider : savedOnline ? "Saved" : sources[sourceIndex]
    readonly property bool online: sourceIndex === 2 || sourceIndex === 3
    readonly property string catalogSource: savedOnline ? "Saved" :
        mode === "local" && !live ? (online ? provider : "LocalPacks") : ""
    property string category: ""
    property int resolution: 0
    property var favorites: {
        try { return JSON.parse(Prefs.wallpaperFavorites) } catch (_) { return [] }
    }
    readonly property var resolutions: [I18n.tr("My screen or higher"), I18n.tr("Any resolution"), "1080p+", "1440p+", "4K+"]
    readonly property var minimum: [Gallery.screenSize(Monitors.outputs, Screen.name, Screen.width, Screen.height, Screen.devicePixelRatio), [0,0], [1920,1080], [2560,1440], [3840,2160]][resolution]
    property var library: []
    property bool pathsReady: false
    property var excludedKeys: new Set()
    Process {
        id: exclusions
        command: ["python3",root.script,"excluded-paths"]
        stdout: StdioCollector {
            onStreamFinished: {
                try {
                    const result = JSON.parse(text)
                    if (result.error) { root.message = result.error; return }
                    if (!Array.isArray(result.pathKeys)) throw new Error()
                    root.excludedKeys = new Set(result.pathKeys)
                    root.pathsReady = true
                } catch (_) { root.message = I18n.tr("Could not check local wallpaper availability") }
            }
        }
    }
    readonly property var localRows: {
        if (!pathsReady) return []
        const rows = []
        for (let i = 0; localModel && i < localModel.count; ++i) {
            const r = localModel.get(i)
            if (excludedKeys.size && excludedKeys.has(Qt.md5(r.path))) continue
            // The scanner injects the active wallpaper even when it's outside the Local folder.
            if (onlineProviders.some(source => r.path.startsWith(managedDirectory + source + "/"))) continue
            rows.push({name:r.name, path:r.path, thumb:r.thumb, category:"", source:"Local",
                width:r.pixelWidth, height:r.pixelHeight, modifiedAt:r.modifiedAt || 0, trashIdentity:r.trashIdentity || ""})
        }
        return rows
    }
    readonly property var rows: {
        if (live) return newestFirst(localRows.slice())
        if (sourceIndex !== 0) return online ? library : newestFirst(library.slice())
        // The scanner can also include the active download as a temporary local row.
        const managed = new Map(library.map(r => [r.path, r]))
        const local = localRows.map(r => {
            const record = managed.get(r.path)
            managed.delete(r.path)
            return record || r
        })
        return newestFirst(local.concat(Array.from(managed.values())))
    }
    function newestFirst(items) {
        return items.sort((a, b) => (b.modifiedAt || 0) - (a.modifiedAt || 0))
    }
    readonly property var packs: Gallery.packs(rows)
    readonly property var tabs: sourceIndex === 0 ? Gallery.localTabs(packs) : packs
    readonly property var likedRows: {
        // Keep pre-gallery path favorites discoverable without copying personal files on upgrade.
        const legacy = (pathsReady ? favorites : []).filter(path => !likedKeys.has(path) && (!excludedKeys.size || !excludedKeys.has(Qt.md5(path)))).map(path => ({
            path, name: path.split("/").pop(), source: "Local", category: "", thumb: "", legacy: true
        }))
        return likedItems.concat(legacy)
    }
    readonly property int shuffleCount: likedItems.filter(item => item.shuffleEnabled !== false).length
    readonly property var results: {
        if (wall) return []
        if (history) return Gallery.filterRows(records.items, "", search.text, 0, 0, null)
        if (savedOnline) return Gallery.filterRows(
            savedProviderFilter ? savedOnlineItems.filter(row => row.source === savedProviderFilter) : savedOnlineItems,
            "", search.text, minimum[0], minimum[1], null)
        if (!liked) return Gallery.filterRows(rows, live ? "" : category, search.text, minimum[0], minimum[1], null)
        const items = shuffleFilter === "all" ? likedRows : likedItems.filter(item =>
            (item.shuffleEnabled !== false) === (shuffleFilter === "enabled"))
        return Gallery.filterRows(items, "", search.text, 0, 0, null)
    }
    readonly property var selected: wall ? (grid.currentIndex >= 0 && grid.currentIndex < feed.model.count ? feed.model.get(grid.currentIndex).entry : null) : results[grid.currentIndex] || null
    function likedCopy(row) {
        return row && (likedKeys.get(keyFor(row)) || likedKeys.get(row.path))
    }
    function isLiked(row) {
        return !!row && (!!likedCopy(row) || favorites.includes(row.path))
    }
    readonly property bool saved: isLiked(selected)
    readonly property string availablePath: selected ? selected.path || likedCopy(selected)?.path || "" : ""
    property string menu: ""
    property bool preview: false
    property string previewKey: ""
    property string pendingPreviewAction: ""
    property bool pickingFolder: false
    property string destination: Quickshell.env("HOME")
    property string exportError: ""
    readonly property bool matchingPreview: preview && !!selected && keyFor(selected) === previewKey
    readonly property bool previewingWaifu: matchingPreview && selected?.source === "WallpaperWaifu"
    readonly property bool previewingVideo: matchingPreview && (live || !!selected?.video || previewingWaifu)
    // A remote Waifu preview is a WebM sample. Exports and saves use the MP4.
    readonly property string previewOriginal: !matchingPreview ? "" :
        selected.path || (previewingVideo ? availablePath : records.previewPath)
    onMatchingPreviewChanged: if (!matchingPreview) pendingPreviewAction = ""
    onPreviewOriginalChanged: {
        if (previewOriginal && pendingPreviewAction) Qt.callLater(finishPreviewAction)
    }
    onPreviewChanged: if (!preview) pickingFolder = false
    function savePreview() {
        if (!pickingFolder || !matchingPreview || (!previewOriginal && !previewingWaifu) || busy) return
        exportError = message = ""
        exportJob.command = previewOriginal
            ? ["python3", script, "export", "--", previewOriginal, destination, selected.name]
            : ["python3", script, "export-waifu", selected.remote, destination]
        exportJob.running = true
    }
    Process {
        id: exportJob
        stdout: StdioCollector {
            onStreamFinished: {
                try {
                    const reply = JSON.parse(text)
                    if (reply.error) root.exportError = reply.error
                    else {
                        root.message = I18n.tr("Saved to") + " " + reply.path
                        root.pickingFolder = false
                    }
                } catch (_) { root.exportError = I18n.tr("Could not save wallpaper") }
            }
        }
    }
    property bool confirming: false
    property bool clearingHistory: false
    property var pendingTrash: null
    function forgetHistory(key) {
        if (records.removing || (!key && !clearingHistory)) return
        saveView()
        confirming = clearingHistory = false
        records.forget(key)
    }
    WallpaperHistory {
        id: records
        script: root.script
        active: root.visible && root.history
        previewing: root.preview
        onFailed: message => root.message = message
        onPreviewErrorChanged: if (previewError) root.pendingPreviewAction = ""
    }
    function openPreview(retry = false) {
        if (!selected || confirming || menu) return
        if (saving) {
            if (!progress) message = I18n.tr("Wait for the current save to finish")
            return
        }
        rememberSelection()
        message = ""
        pendingPreviewAction = ""
        if (retry && previewingVideo) videoPreview.restart()
        previewKey = keyFor(selected)
        records.show(selected, availablePath, retry)
        preview = true
    }
    function waitForPreview(action) {
        if (!preview) return false
        if (pendingPreviewAction || !matchingPreview) return true
        if (previewOriginal || previewingWaifu) return false
        if (!records.previewError) pendingPreviewAction = action
        return true
    }
    function finishPreviewAction() {
        if (!previewOriginal || !pendingPreviewAction) return
        const action = pendingPreviewAction
        pendingPreviewAction = ""
        if (action === "apply") applySelection()
        else if (action === "like") toggleFavorite()
        else if (action === "download") openPreviewFolder()
    }
    function openPreviewFolder() {
        if (!matchingPreview || busy || waitForPreview("download")) return
        exportError = ""
        pickingFolder = true
    }
    property string message: ""
    property string progress: ""
    property bool applying: false
    property string selectedKey: ""
    function keyFor(row) {
        return row.likeKey || (row.remote ? row.source + "/" + row.remote : row.path)
    }
    function rememberSelection() {
        selectedKey = selected ? keyFor(selected) : ""
    }
    function move(direction) {
        if (confirming || menu || pickingFolder || (preview && saving)) return
        grid.stopWheelScroll()
        scrollOffset = -1
        const previous = grid.currentIndex
        grid[direction]()
        if (preview && previous !== grid.currentIndex) openPreview()
        else rememberSelection()
    }
    readonly property string script: decodeURIComponent(Qt.resolvedUrl("wallpaper-library.py").toString().slice(7))
    readonly property bool saving: exportJob.running || job.running || likeJob.running || trashJob.running
    readonly property bool busy: saving || (!!catalogSource && catalog.running)
    WallhavenFeed {
        id: wallFeed
        active: root.browsing && root.onlineProvider === provider
        script: root.script
        query: active ? search.text : ""
        minimum: root.minimum
    }
    WallhavenFeed {
        id: konaFeed
        provider: "Konachan"
        active: root.browsing && root.onlineProvider === provider
        script: root.script
        query: active ? search.text : ""
        minimum: root.minimum
    }
    WallhavenFeed {
        id: waifuFeed
        provider: "WallpaperWaifu"
        active: root.browsing && root.onlineProvider === provider
        script: root.script
        query: active ? search.text : ""
        minimum: root.minimum
    }
    Connections {
        target: root.feed
        function onResetView() {
            const view = root.tabViews[root.feed.provider]
            if (view) {
                view.selection = ""
                view.offset = 0
            }
            if (root.wall) {
                grid.stopWheelScroll()
                root.selectedKey = ""
                root.scrollOffset = -1
                root.preview = false
                root.applying = false
                grid.positionViewAtBeginning()
            }
        }
        function onLoadingChanged() {
            if (!root.feed.loading) Qt.callLater(grid.prefetch)
        }
        function onPageReady() {
            if (!root.wall || root.restoringView) return
            if (grid.currentIndex < 0 && feed.model.count) grid.currentIndex = 0
            Qt.callLater(grid.prefetch)
        }
    }

    function thumbnailUrl(row) {
        const thumb = row?.thumb || ""
        if (thumb.startsWith("https://") || thumb.startsWith("data:image/jpeg;base64,")) return thumb
        return fileUrl(thumb || (live || row?.video ? "" : row?.path))
    }
    function fileUrl(path) {
        return path ? "file://" + path.split("/").map(encodeURIComponent).join("/") : ""
    }
    function focusField() {
        search.forceActiveFocus()
    }
    function dismiss() {
        if (menu) menu = ""
        else if (pickingFolder) { if (!exportJob.running) pickingFolder = false }
        else if (confirming) { confirming = clearingHistory = false; pendingUnlike = pendingTrash = null }
        else if (preview) preview = false
        else closeRequested()
    }
    function load(force) {
        if (!catalogSource || !visible || busy) return
        catalog.requestSource = catalogSource
        catalog.command = ["python3", script, force && mode === "local" && online ? "refresh" : "list", catalogSource, ""]
        catalog.running = true
    }
    function switchSource(index) {
        if (busy) return
        menu = ""
        category = ""
        message = ""
        search.clear()
        library = []
        sourceIndex = index
        load(false)
    }
    function run(action, pack, remote, apply) {
        if (busy) return
        menu = ""
        confirming = false
        applying = apply
        progress = action === "remove" ? I18n.tr("Removing…") : I18n.tr("Downloading…")
        message = ""
        const source = history ? selected.source : action === "remove" && provider === "Downloaded" ? "LocalPacks" : provider
        let args = ["python3", script, action, source, pack]
        if (remote) args.push(remote)
        if (action === "remove") args.push("--protect", appliedPath)
        job.onlineId = onlineProviders.includes(source) ? remote : ""
        job.command = args
        job.running = true
    }
    function chooseCard(index, action) {
        if (index < 0 || index >= grid.count) return
        grid.stopWheelScroll()
        scrollOffset = -1
        grid.currentIndex = index
        rememberSelection()
        focusField()
        if (action === "preview") openPreview()
        if (action === "apply") applySelection()
    }
    function applySelection() {
        if (!selected || confirming || menu || busy || pickingFolder || waitForPreview("apply")) return
        grid.stopWheelScroll()
        rememberSelection()
        preview = false
        if (availablePath && (!wall || selected.path)) chosen(availablePath)
        else run("download", selected.category, selected.remote, true)
    }
    function refreshLikes() {
        if (!exclusions.running) exclusions.running = true
        // Reopening while a shuffle save waits on the library lock can read stale flags.
        if (likeJob.running && likeJob.command[2] === "set-shuffle") {
            likeJob.refreshAfterSave = true
            return
        }
        if (likeList.running) likeList.again = true
        else likeList.running = true
    }
    function toggleFavorite() {
        if (!selected || busy || likeList.running) return
        if (saved) {
            pendingUnlike = likedCopy(selected) || {path: selected.path, legacy: true}
            confirming = true
            return
        }
        if (waitForPreview("like")) return
        const args = ["python3", script, "like", selected.source, selected.category || "", selected.remote || ""]
        const original = preview ? previewOriginal : selected.path || (selected.source === "WallpaperWaifu" ? "" : selected.previewPath)
        if (original) args.push("--local", original)
        message = ""
        progress = I18n.tr("Saving to Liked…")
        likeJob.command = args
        likeJob.running = true
    }
    function removeLike() {
        const item = pendingUnlike
        if (!item || busy) return
        dismiss()
        if (preview && records.previewPath === item.path) preview = false
        if (item.legacy) {
            Prefs.wallpaperFavorites = JSON.stringify(favorites.filter(path => path !== item.path))
            return
        }
        message = ""
        progress = I18n.tr("Removing from Liked…")
        likeJob.command = ["python3", script, "unlike", item.likeKey, "--protect", appliedPath]
        likeJob.running = true
    }
    function canTrash(row) {
        return (mode === "local" || savedOnline) && !!row?.path && !!row.trashIdentity
    }
    function confirmTrash(row) {
        if (!canTrash(row) || busy || confirming || row.path === appliedPath) return
        pendingTrash = {path: row.path, identity: row.trashIdentity, source: row.source, remote: row.remote || ""}
        confirming = true
    }
    function trashSelection() {
        const item = pendingTrash
        if (!item || busy || item.path === appliedPath) return
        saveView()
        dismiss()
        message = ""
        progress = I18n.tr("Moving wallpaper to Trash…")
        trashJob.item = item
        trashJob.stdinEnabled = true
        trashJob.running = true
        trashJob.write(JSON.stringify(Object.assign({}, item, {protect: appliedPath, folder: Prefs.wallpaperDir})) + "\n")
        trashJob.stdinEnabled = false
    }
    Process {
        id: trashJob
        property var item: null
        command: ["python3", root.script, "trash"]
        stdout: StdioCollector {
            onStreamFinished: {
                root.progress = ""
                try {
                    const reply = JSON.parse(text)
                    if (reply.error || reply.count !== 1) {
                        root.message = reply.error || I18n.tr("Could not move wallpaper to Trash")
                        return
                    }
                    const removed = trashJob.item
                    const keep = row => row.path !== removed.path || row.trashIdentity !== removed.identity
                    root.library = root.library.filter(keep)
                    root.savedOnlineItems = root.savedOnlineItems.filter(keep)
                    for (let i = (root.localModel?.count || 0) - 1; i >= 0; i--) {
                        if (!keep(root.localModel.get(i))) root.localModel.remove(i)
                    }
                    if (root.onlineProviders.includes(removed.source)) {
                        const sourceFeed = root.feedFor(removed.source)
                        sourceFeed.markSaved(removed.remote, "")
                    }
                    root.message = I18n.tr("Moved wallpaper to Trash")
                } catch (_) { root.message = I18n.tr("Could not move wallpaper to Trash") }
            }
        }
        onExited: Qt.callLater(root.load, false)
    }
    // A JS array replacement resets GridView. Patch the visible row in place while
    // the save runs, and apply the inverse change if the library rejects it.
    ListModel { id: likedGrid; dynamicRoles: true }
    property bool patchingShuffle: false
    function updateShuffle(key, enabled) {
        const index = likedItems.findIndex(row => row.likeKey === key)
        if (index < 0) return
        const rows = likedItems.slice()
        rows[index] = Object.assign({}, rows[index], {shuffleEnabled: enabled})
        const before = results.findIndex(row => row.likeKey === key)
        patchingShuffle = true
        likedItems = rows
        const after = results.findIndex(row => row.likeKey === key)
        patchingShuffle = false
        if (!liked) return
        const offset = grid.contentY - grid.originY
        if (after < 0 && before >= 0) likedGrid.remove(before)
        else if (before < 0 && after >= 0) likedGrid.insert(after, {entry: rows[index]})
        else if (after >= 0) likedGrid.setProperty(after, "entry", rows[index])
        grid.forceLayout()
        grid.contentY = grid.originY + Math.max(0, Math.min(offset, grid.contentHeight - grid.height))
        rememberSelection()
    }
    function setShuffle(item, enabled) {
        if (busy || likeList.running || !item.likeKey) return
        message = ""
        const key = item.likeKey
        likeJob.command = ["python3", script, "set-shuffle", "--", key, enabled ? "on" : "off"]
        likeJob.savedShuffle = false
        likeJob.running = true
        updateShuffle(key, enabled)
    }
    Process {
        id: likeList
        property bool again: false
        command: ["python3", root.script, "likes"]
        onExited: if (again) { again = false; Qt.callLater(root.refreshLikes) }
        stdout: StdioCollector {
            onStreamFinished: {
                try {
                    const reply = JSON.parse(text)
                    if (reply.error) root.message = reply.error
                    else root.likedItems = reply.items
                } catch (_) { root.message = I18n.tr("Could not load Liked") }
            }
        }
    }
    Process {
        id: likeJob
        property bool savedShuffle: false
        property bool refreshAfterSave: false
        onExited: {
            if (command[2] === "set-shuffle") {
                if (!savedShuffle) {
                    root.updateShuffle(command[4], command[5] === "off")
                    if (!root.message) root.message = I18n.tr("Could not update Liked")
                }
                if (refreshAfterSave) {
                    refreshAfterSave = false
                    Qt.callLater(root.refreshLikes)
                }
                return
            }
            root.progress = ""
            root.refreshLikes()
            if (root.history) records.refresh()
        }
        stdout: StdioCollector {
            onStreamFinished: {
                try {
                    const reply = JSON.parse(text)
                    likeJob.savedShuffle = !reply.error && reply.count === 1
                    root.message = reply.error || ({
                        "like": I18n.tr("Saved to Liked"),
                        "unlike": I18n.tr("Removed from Liked")
                    })[likeJob.command[2]] || ""
                } catch (_) { root.message = I18n.tr("Could not update Liked") }
            }
        }
    }
    property real scrollOffset: -1
    function saveView() {
        grid.stopWheelScroll()
        // A hidden launcher can resize its grid. Only record a settled view.
        if (restoringView) return
        grid.cancelFlick()
        if (selected) rememberSelection()
        scrollOffset = Math.max(0, grid.contentY - grid.originY)
        tabViews[viewKey] = {
            query: search.text,
            resolution: resolution,
            selection: selectedKey,
            offset: scrollOffset,
            filtersX: filters.contentX
        }
    }
    function restoreView() {
        restoreSelection()
        restoringView = false
    }
    function restoreScroll() {
        if (!visible || scrollOffset < 0) return
        const wasRestoring = restoringView
        restoringView = true
        grid.forceLayout()
        grid.contentY = grid.originY + Math.min(scrollOffset, Math.max(0, grid.contentHeight - grid.height))
        restoringView = wasRestoring
    }
    onVisibleChanged: {
        if (!visible) {
            shuffleBar.editing = false
            konaFeed.cancelSearch()
            waifuFeed.cancelSearch()
            saveView()
            applying = preview = confirming = clearingHistory = false
            pendingUnlike = pendingTrash = null
            message = menu = ""
        } else {
            Qt.callLater(focusField)
            restoringView = true
            Qt.callLater(restoreView)
            Qt.callLater(refreshLikes)
            if (live && mode !== "local") switchMode("local")
            Qt.callLater(load, false)
        }
    }
    Component.onCompleted: if (visible) { focusField(); Qt.callLater(refreshLikes); Qt.callLater(load, false) }
    onLiveChanged: {
        if (live && visible && mode !== "local") switchMode("local")
        if (!live) Qt.callLater(load, false)
    }
    onCategoryChanged: scrollOffset = -1
    onResolutionChanged: scrollOffset = -1
    onShuffleFilterChanged: scrollOffset = 0
    onResultsChanged: {
        if (patchingShuffle) return
        if (liked) {
            likedGrid.clear()
            for (const row of results) likedGrid.append({entry: row})
        }
        if (!wall && !restoringView) Qt.callLater(restoreLocalSelection)
    }
    function restoreLocalSelection() {
        if (!wall && !restoringView) restoreSelection()
    }
    function restoreSelection() {
        grid.stopWheelScroll()
        let current = -1
        if (wall) {
            for (let i = 0; selectedKey && i < feed.model.count; i++) {
                if (keyFor(feed.model.get(i).entry) !== selectedKey) continue
                current = i
                break
            }
        } else {
            if (selectedKey) current = results.findIndex(r => keyFor(r) === selectedKey)
            if (current < 0 && appliedPath) current = results.findIndex(r => r.path === appliedPath)
        }
        grid.forceLayout()
        grid.currentIndex = grid.count ? Math.max(0, current) : -1
        restoreScroll()
    }

    Process {
        id: catalog
        property string requestSource: ""
        onExited: if (requestSource !== root.catalogSource) Qt.callLater(root.load, false)
        stdout: StdioCollector {
            onStreamFinished: {
                try {
                    if (catalog.requestSource !== root.catalogSource) return
                    const response = JSON.parse(text)
                    if (response.items) {
                        if (root.savedOnline) root.savedOnlineItems = root.newestFirst(response.items)
                        // Put downloaded previews first without loading remote originals.
                        else root.library = root.online ? response.items.filter(r => r.path).concat(response.items.filter(r => !r.path)) : response.items
                    }
                    if (response.error) root.message = response.error
                } catch (_) { root.message = I18n.tr("Could not read the wallpaper library") }
            }
        }
    }
    Process {
        id: job
        property string onlineId: ""
        stdout: SplitParser {
            onRead: line => {
                if (!line.trim()) return
                try {
                    const reply = JSON.parse(line)
                    if (reply.total !== undefined && reply.count === undefined) {
                        root.progress = typeof reply.received === "number"
                            ? root.transferProgress(reply.received, reply.total) : reply.done + " / " + reply.total
                        return
                    }
                    if (job.onlineId && reply.path && !reply.error) {
                        const sourceFeed = root.feedFor(job.command[3])
                        sourceFeed.markSaved(job.onlineId, reply.path)
                    }
                    root.message = reply.error || I18n.tr("Completed") + " · " + reply.count
                    if (root.applying && reply.path && !reply.error && root.visible) {
                        if (root.history || (reply.width >= root.minimum[0] && reply.height >= root.minimum[1]))
                            root.chosen(reply.path)
                        else
                            root.message = I18n.tr("Saved only. Below the selected resolution or size unknown.")
                    }
                } catch (_) { root.message = I18n.tr("Could not read download status") }
            }
        }
        onExited: (code, status) => {
            root.progress = ""
            if (code && !root.message) root.message = I18n.tr("Wallpaper operation failed")
            if (root.history) records.refresh()
            else Qt.callLater(root.load, false)
        }
    }
    function transferProgress(received, total) {
        const transferred = (received / 1048576).toFixed(1)
        return total > 0 ? Math.floor(received * 100 / total) + "%  ·  " + transferred + " / " + (total / 1048576).toFixed(1) + " MiB"
                         : transferred + " MiB"
    }

    ColumnLayout {
        anchors.fill: parent
        spacing: Theme.dp(10)
        RowLayout {
            Layout.fillWidth: true
            spacing: Theme.dp(12)
            IconButton { icon: "arrow_back"; onClicked: root.backRequested() }
            LText {
                role: "titleLarge"
                text: I18n.tr("Wallpapers")
                visible: root.width > Theme.dp(1280)
            }
            Row {
                spacing: Theme.dp(4)
                Button { text: I18n.tr("Local"); variant: root.mode === "local" ? "tonal" : "text"; disabled: root.saving; onClicked: root.switchMode("local") }
                Button { text: I18n.tr("Online"); variant: root.onlineMode ? "tonal" : "text"; disabled: root.saving; onClicked: root.switchMode(root.lastOnlineMode) }
                Button { text: I18n.tr("Liked"); icon: "favorite"; variant: root.liked ? "tonal" : "text"; disabled: root.saving; onClicked: root.switchMode("liked") }
                Button { text: I18n.tr("History"); icon: "history"; variant: root.history ? "tonal" : "text"; disabled: root.busy; onClicked: root.switchMode("history") }
            }
            Rectangle {
                Layout.fillWidth: true
                implicitHeight: Theme.dp(42)
                radius: height / 2
                color: Theme.surfaceHigh
                Icon { id: magnifier; anchors.left: parent.left; anchors.leftMargin: Theme.dp(14); anchors.verticalCenter: parent.verticalCenter; name: "search"; size: Theme.dp(20); color: Theme.subtext }
                TextInput {
                    id: search
                    onTextChanged: root.scrollOffset = -1
                    anchors { left: magnifier.right; right: parent.right; margins: Theme.dp(12); verticalCenter: parent.verticalCenter }
                    readOnly: root.preview
                    clip: true
                    color: Theme.text
                    font.family: Theme.fontFamily
                    font.pixelSize: Theme.typeSize("bodyLarge")
                    selectByMouse: true
                    Keys.onEscapePressed: root.dismiss()
                    Keys.onReturnPressed: root.wall && !root.preview ? root.submitSearch(false) : root.applySelection()
                    Keys.onEnterPressed: root.wall && !root.preview ? root.submitSearch(false) : root.applySelection()
                    Keys.onDownPressed: root.move("moveCurrentIndexDown")
                    Keys.onUpPressed: root.move("moveCurrentIndexUp")
                    Keys.onRightPressed: event => { event.accepted = !text; if (!text) root.move("moveCurrentIndexRight") }
                    Keys.onLeftPressed: event => { event.accepted = !text; if (!text) root.move("moveCurrentIndexLeft") }
                    Keys.onSpacePressed: event => {
                        event.accepted = !text && !!root.selected && !root.confirming && !root.menu
                        if (event.accepted) { if (root.preview) root.dismiss(); else root.openPreview() }
                    }
                    LText { visible: !search.text; text: root.wall && feed.wallhaven ? I18n.tr("Search tags, keywords or collection:user/id") : root.wall && feed.konachan ? I18n.tr("Search tags, e.g. night sky") : I18n.tr("Search wallpapers"); color: Theme.subtext }
                }
            }
            Button {
                visible: root.wall
                text: I18n.tr("Search")
                icon: "search"
                variant: feed.dirty ? "filled" : "tonal"
                onClicked: root.submitSearch(false)
            }
            IconButton { icon: "refresh"; tooltip: I18n.tr("Refresh library"); disabled: root.busy; onClicked: { root.message = ""; if (root.wall) root.submitSearch(true); else if (root.history) records.refresh(); else if (root.liked) root.refreshLikes(); else root.load(true) } }
            IconButton { icon: "close"; onClicked: root.closeRequested() }
        }
        Flickable {
            Layout.fillWidth: true
            visible: root.onlineMode
            implicitHeight: Theme.dp(34)
            contentWidth: toggles.width
            clip: true
            boundsBehavior: Flickable.StopAtBounds
            Row {
                id: toggles
                spacing: Theme.dp(8)
                Repeater {
                    model: root.onlineProviders.concat(["Saved"])
                    delegate: Button {
                        required property string modelData
                        size: "xs"
                        text: I18n.tr(modelData)
                        variant: root.provider === modelData ? "filled" : "outlined"
                        disabled: root.saving
                        onClicked: modelData === "Saved" ? root.switchMode("saved") : root.switchMode("wall", modelData)
                    }
                }
                Rectangle { visible: root.wall && !feed.waifu; width: 1; height: Theme.dp(30); color: Theme.outline }
                Repeater {
                    model: root.wall && feed.wallhaven ? ["General", "Anime", "People"] : []
                    delegate: Button {
                        required property int index
                        required property string modelData
                        size: "xs"
                        text: I18n.tr(modelData)
                        variant: feed.categories[index] === "1" ? "filled" : "outlined"
                        disabled: feed.collection
                        onClicked: feed.categories = Gallery.toggleBit(feed.categories, index)
                    }
                }
            }
        }
        RowLayout {
            id: shuffleBar
            visible: root.liked
            Layout.fillWidth: true
            spacing: Theme.dp(8)
            property bool editing: false
            readonly property bool blocked: root.busy || root.shuffle.busy
            function schedule(minutes) {
                editing = false
                root.focusField()
                root.shuffle.start(minutes)
            }
            Button {
                text: I18n.tr("Shuffle now")
                icon: "shuffle"
                disabled: shuffleBar.blocked
                onClicked: {
                    root.shuffle.pick()
                }
            }
            LText {
                Layout.leftMargin: Theme.dp(10)
                text: I18n.tr("Every")
                color: Theme.subtext
            }
            Repeater {
                model: shuffleBar.editing ? [] : [1, 5, 10]
                delegate: Button {
                    required property int modelData
                    text: modelData + " " + I18n.tr("min")
                    variant: root.shuffle.minutes === modelData ? "tonal" : "outlined"
                    disabled: shuffleBar.blocked
                    onClicked: shuffleBar.schedule(modelData)
                }
            }
            Button {
                visible: !shuffleBar.editing
                readonly property bool custom: ![0, 1, 5, 10].includes(root.shuffle.minutes)
                text: custom ? root.shuffle.minutes + " " + I18n.tr("min") : I18n.tr("Custom")
                variant: custom ? "tonal" : "outlined"
                onClicked: {
                    shuffleBar.editing = true
                    customMinutes.text = custom ? String(root.shuffle.minutes) : ""
                    customMinutes.input.forceActiveFocus()
                    customMinutes.input.selectAll()
                }
            }
            TextField {
                id: customMinutes
                visible: shuffleBar.editing
                Layout.preferredWidth: Theme.dp(165)
                variant: "outlined"
                label: I18n.tr("Minutes (1–1440)")
                input.validator: IntValidator { bottom: 1; top: 1440; locale: "C" }
                input.maximumLength: 4
                readonly property bool valid: /^[0-9]+$/.test(text) && Number(text) >= 1 && Number(text) <= 1440
                error: !!text && !valid
                onAccepted: if (valid && !shuffleBar.blocked) shuffleBar.schedule(Number(text))
                onEscaped: { shuffleBar.editing = false; root.focusField() }
            }
            Button {
                visible: shuffleBar.editing
                text: I18n.tr("Start")
                disabled: !customMinutes.valid || shuffleBar.blocked
                onClicked: shuffleBar.schedule(Number(customMinutes.text))
            }
            Button {
                visible: shuffleBar.editing
                text: I18n.tr("Cancel")
                variant: "text"
                onClicked: customMinutes.escaped()
            }
            Item { Layout.fillWidth: true }
            Button {
                text: I18n.tr("Manual")
                variant: root.shuffle.minutes === 0 ? "tonal" : "outlined"
                onClicked: { root.shuffle.stop(); customMinutes.escaped() }
            }
        }
        RowLayout {
            visible: root.liked
            Layout.fillWidth: true
            spacing: Theme.dp(4)
            Repeater {
                model: [
                    {value: "all", label: I18n.tr("All"), count: root.likedRows.length},
                    {value: "enabled", label: I18n.tr("Shuffle enabled"), count: root.shuffleCount},
                    {value: "excluded", label: I18n.tr("Excluded"), count: root.likedItems.length - root.shuffleCount}
                ]
                delegate: Button {
                    required property var modelData
                    size: "xs"
                    text: modelData.label + " (" + modelData.count + ")"
                    variant: root.shuffleFilter === modelData.value ? "filled" : "text"
                    onClicked: Prefs.wallpaperShuffleFilter = modelData.value
                }
            }
            Item { Layout.fillWidth: true }
        }
        RowLayout {
            visible: root.history
            Layout.fillWidth: true
            LText { Layout.fillWidth: true; color: Theme.subtext; text: I18n.tr("Previews from the last 7 days") }
            Button {
                variant: "text"
                icon: "delete"
                text: I18n.tr("Clear history")
                disabled: records.removing || !records.items.length
                onClicked: root.clearingHistory = root.confirming = true
            }
        }
        Flickable {
            id: filters
            visible: !root.liked && !root.history
            Layout.fillWidth: true
            implicitHeight: Theme.dp(38)
            contentWidth: filterRow.width
            clip: true
            boundsBehavior: Flickable.StopAtBounds
            Row {
                id: filterRow
                spacing: Theme.dp(8)
                Repeater {
                    model: root.savedOnline ? [
                        ["", I18n.tr("All sources")],
                        ["Wallhaven", I18n.tr("From Wallhaven")],
                        ["Konachan", I18n.tr("From Konachan")],
                        ["WallpaperWaifu", I18n.tr("From WallpaperWaifu")]
                    ] : []
                    delegate: Button {
                        required property var modelData
                        size: "xs"
                        text: modelData[1]
                        variant: root.savedProviderFilter === modelData[0] ? "filled" : "text"
                        onClicked: {
                            root.scrollOffset = -1
                            root.savedProviderFilter = modelData[0]
                        }
                    }
                }
                Repeater {
                    model: !root.wall || feed.collection ? [] : feed.waifu ? ["topic"] : feed.konachan ? ["topic","sorting","ratio"]
                        : feed.sorting === "toplist" ? ["topic","sorting","range","ratio","colorCode"] : ["topic","sorting","ratio","colorCode"]
                    delegate: Button {
                        required property string modelData
                        variant: "outlined"
                        text: I18n.tr(root.choices[modelData].find(pair => pair[0] === feed[modelData])[1]) + "  ▾"
                        onClicked: { root.filterTrigger = this; root.menu = modelData }
                    }
                }
                IconButton { visible: root.wall && feed.wallhaven && !feed.collection; icon: feed.order === "desc" ? "arrow_downward" : "arrow_upward"; tooltip: I18n.tr("Reverse sort order"); onClicked: feed.order = feed.order === "desc" ? "asc" : "desc" }
                Button { id: sourceButton; icon: "layers"; text: root.provider + "  ▾"; variant: "outlined"; visible: root.mode === "local" && !root.live; disabled: root.busy; onClicked: root.menu = "source" }
                Button { id: packButton; icon: "inventory_2"; text: (root.category && root.category !== "@anime" ? Gallery.packLabel(root.category) : I18n.tr("All packs")) + "  ▾"; variant: "outlined"; visible: root.mode === "local" && !root.live; onClicked: root.menu = "pack" }
                Button { id: sizeButton; icon: "monitor"; text: root.resolutions[root.resolution] + "  ▾"; variant: "outlined"; onClicked: root.menu = "size" }
                Button { visible: root.mode === "local" && Prefs.liveWallpapers; icon: "movie"; text: I18n.tr("Live"); variant: root.live ? "tonal" : "text"; disabled: root.saving; onClicked: root.kindRequested(root.live ? "wallpaper" : "live") }
                Button { visible: root.mode === "local" && root.online && !root.live && !!root.category; icon: "download"; text: I18n.tr("Download pack"); disabled: root.busy; onClicked: root.run("download", root.category, "", false) }
                Button { visible: root.mode === "local" && root.sourceIndex > 0 && !root.live && root.library.some(r => r.path && (!root.category || root.category === r.category)); variant: "text"; icon: "delete"; text: root.category ? I18n.tr("Remove pack") : I18n.tr("Remove downloads"); disabled: root.busy; onClicked: root.confirming = true }
            }
        }
        ListView {
            Layout.fillWidth: true
            implicitHeight: Theme.dp(32)
            visible: root.mode === "local" && !root.live && root.packs.length > 0
            orientation: ListView.Horizontal
            spacing: Theme.dp(4)
            clip: true
            model: [{category:""}].concat(root.tabs)
            delegate: Button {
                required property var modelData
                size: "xs"
                text: modelData.category ? (root.sourceIndex === 1 ? Gallery.packLabel(modelData.category) : Gallery.label(modelData.category)) : I18n.tr("All")
                variant: root.category === modelData.category ? "filled" : "text"
                onClicked: root.category = modelData.category
            }
        }
        Item {
            Layout.fillHeight: true
            Layout.fillWidth: true
            GridView {
                id: grid
                anchors.fill: parent
                clip: true
                // Reusing delegates across the local array and the online ListModel can crash Qt.
                reuseItems: false
                boundsBehavior: Flickable.StopAtBounds
                readonly property int columns: Math.max(1, Math.min(5, Math.round(width / Theme.dp(371))))
                cellWidth: Math.max(1, Math.floor(width / columns))
                cellHeight: Math.round(cellWidth * 0.57)
                readonly property int thumbWidth: Math.max(1, Math.round((cellWidth - 2 * Theme.dp(5)) * Screen.devicePixelRatio))
                cacheBuffer: cellHeight
                model: root.wall ? feed.model : root.liked ? likedGrid : root.results
                readonly property bool wheelScrolling: wheelAnimation.running
                function stopWheelScroll() {
                    wheelAnimation.stop()
                }
                function scrollBy(pixelDelta, angleDelta) {
                    if (!wheelInput.enabled || dragging || (!pixelDelta && !angleDelta)) return false
                    // Qt's wheel step is 24 pixels per configured scroll line.
                    const distance = -2.5 * (pixelDelta || angleDelta / 120 * Qt.styleHints.wheelScrollLines * 24)
                    const pending = wheelScrolling ? wheelAnimation.to - contentY : 0
                    const sameDirection = pending * distance > 0
                    // Keep queued motion within reach when the wheel sends a burst.
                    const lookahead = Math.max(height * 0.75, Math.abs(distance))
                    const requested = sameDirection ? pending + distance * (pixelDelta ? 1 : 1.25) : distance
                    const travel = Math.max(-lookahead, Math.min(lookahead, requested))
                    const end = originY + Math.max(0, contentHeight - height)
                    const target = Math.max(originY, Math.min(end, contentY + travel))

                    stopWheelScroll()
                    cancelFlick()
                    root.scrollOffset = -1
                    if (target !== contentY) {
                        wheelAnimation.from = contentY
                        wheelAnimation.to = target
                        wheelAnimation.duration = Theme.ms(pixelDelta ? 75 : 180)
                        wheelAnimation.start()
                    } else {
                        Qt.callLater(prefetch)
                    }
                    return true
                }
                NumberAnimation {
                    id: wheelAnimation
                    target: grid
                    property: "contentY"
                    easing.type: Easing.OutCubic
                }
                WheelHandler {
                    id: wheelInput
                    target: null
                    acceptedDevices: PointerDevice.Mouse | PointerDevice.TouchPad
                    enabled: root.visible && !root.restoringView && !root.preview && !root.menu
                        && !root.confirming && !root.pickingFolder
                    onEnabledChanged: if (!enabled) grid.stopWheelScroll()
                    onWheel: event => { event.accepted = grid.scrollBy(event.pixelDelta.y, event.angleDelta.y) }
                }
                function prefetch() {
                    if (!root.browsing || root.restoringView || feed.emptyPages >= 3 || feed.dirty || !feed.more || feed.error || feed.loading || root.preview) return
                    // Don't burn a second request just because the first page nearly fills the screen.
                    if (!count || contentHeight <= height || (contentY > originY && contentHeight - (contentY - originY) - height < cellHeight * 2))
                        feed.nextPage()
                }
                onDraggingChanged: if (dragging) stopWheelScroll()
                onModelChanged: stopWheelScroll()
                onCellWidthChanged: stopWheelScroll()
                onMovementStarted: root.scrollOffset = -1
                onHeightChanged: {
                    stopWheelScroll()
                    if (root.scrollOffset >= 0) Qt.callLater(root.restoreScroll)
                }
                onContentYChanged: if (!root.restoringView && root.scrollOffset < 0) Qt.callLater(prefetch)
                delegate: Item {
                    id: card
                    required property var model
                    readonly property var modelData: model.entry || model.modelData
                    required property int index
                    width: grid.cellWidth
                    height: grid.cellHeight
                    readonly property bool software: GraphicsInfo.api === GraphicsInfo.Software
                    ClippingRectangle {
                        id: frame
                        visible: !card.software
                        anchors.fill: parent
                        anchors.margins: Theme.dp(5)
                        radius: Theme.rad(14)
                        color: Theme.surfaceHigh
                    }
                    Rectangle {
                        // QuickShell's rounded clip uses a shader unavailable on Qt's software renderer.
                        parent: card.software ? card : frame.contentItem
                        anchors.fill: parent
                        anchors.margins: card.software ? Theme.dp(5) : 0
                        color: card.software ? Theme.surfaceHigh : "transparent"
                        clip: card.software
                        Image {
                            id: photo
                            anchors.fill: parent
                            asynchronous: true
                            opacity: status === Image.Ready ? 1 : 0
                            Behavior on opacity { NumberAnimation { duration: Theme.durQuick } }
                            sourceSize.width: grid.thumbWidth
                            fillMode: Image.PreserveAspectCrop
                            source: root.thumbnailUrl(card.modelData)
                        }
                        Column {
                            anchors.centerIn: parent
                            width: parent.width - Theme.dp(20)
                            visible: photo.status !== Image.Ready
                            spacing: Theme.dp(6)
                            Icon { anchors.horizontalCenter: parent.horizontalCenter; name: card.modelData.path ? "image" : "cloud_download"; color: Theme.subtext; size: Theme.dp(28) }
                            LText { width: parent.width; horizontalAlignment: Text.AlignHCenter; textFormat: Text.PlainText; text: card.modelData.name; elide: Text.ElideMiddle }
                        }
                        Rectangle {
                            anchors.fill: parent
                            color: "transparent"
                            radius: Theme.rad(14)
                            border.color: grid.currentIndex === card.index ? Theme.accent : Theme.outline
                            border.width: grid.currentIndex === card.index ? Theme.dp(3) : hover.hovered ? Theme.dp(1) : 0
                        }
                        HoverHandler { id: hover; cursorShape: Qt.PointingHandCursor }
                        TapHandler { onTapped: root.chooseCard(card.index, "select") }
                        Row {
                            anchors { top: parent.top; right: parent.right; margins: Theme.dp(8) }
                            spacing: Theme.dp(4)
                            IconButton {
                                visible: !!card.modelData.path && card.modelData.path === root.appliedPath
                                variant: "filled"
                                icon: "check"
                                size: "xs"
                                tooltip: I18n.tr("Current wallpaper")
                            }
                            IconButton {
                                visible: root.history && !!card.modelData.historyKey
                                disabled: records.removing || root.busy
                                variant: "tonal"
                                icon: "delete"
                                size: "xs"
                                tooltip: I18n.tr("Remove from history")
                                onClicked: root.forgetHistory(card.modelData.historyKey)
                            }
                            IconButton {
                                visible: root.canTrash(card.modelData)
                                disabled: root.busy || card.modelData.path === root.appliedPath
                                variant: "tonal"
                                icon: "delete"
                                size: "xs"
                                tooltip: I18n.tr("Move to Trash")
                                onClicked: root.confirmTrash(card.modelData)
                            }
                        }
                        IconButton {
                            id: favoriteButton
                            anchors { top: parent.top; left: parent.left; margins: Theme.dp(8) }
                            readonly property bool marked: root.isLiked(card.modelData)
                            visible: (marked || (hover.hovered && !grid.moving && !grid.wheelScrolling))
                            icon: "favorite"
                            iconFill: marked ? 1 : 0
                            variant: "tonal"
                            size: "xs"
                            disabled: root.busy || likeList.running
                            tooltip: marked ? I18n.tr("Remove from Liked") : I18n.tr("Save to Liked")
                            onClicked: {
                                root.chooseCard(card.index, "select")
                                root.toggleFavorite()
                            }
                        }
                        IconButton {
                            anchors { top: favoriteButton.top; left: favoriteButton.right; leftMargin: Theme.dp(4) }
                            visible: root.liked && !!card.modelData.likeKey
                            icon: "shuffle"
                            variant: "filled"
                            size: "xs"
                            checkable: true
                            checked: card.modelData.shuffleEnabled !== false
                            disabled: root.busy || likeList.running
                            tooltip: checked ? I18n.tr("Exclude from shuffle") : I18n.tr("Include in shuffle")
                            onClicked: root.setShuffle(card.modelData, !checked)
                        }
                        Row {
                            anchors.horizontalCenter: parent.horizontalCenter
                            anchors.bottom: parent.bottom
                            anchors.bottomMargin: Theme.dp(10)
                            spacing: Theme.dp(6)
                            visible: hover.hovered && !grid.moving && !grid.wheelScrolling
                            Button { size: "xs"; text: I18n.tr("Preview"); variant: "tonal"; disabled: root.saving; onClicked: root.chooseCard(card.index, "preview") }
                            Button { size: "xs"; text: I18n.tr("Apply"); disabled: root.busy; onClicked: root.chooseCard(card.index, "apply") }
                        }
                    }
                }
            }
            Rectangle {
                anchors.right: parent.right
                width: Theme.dp(3)
                height: parent.height * grid.visibleArea.heightRatio
                y: parent.height * grid.visibleArea.yPosition
                visible: grid.contentHeight > grid.height
                radius: width / 2
                color: Theme.outline
            }
            LoadingIndicator { anchors.centerIn: parent; visible: (root.wall ? feed.loading : root.liked ? likeList.running : root.history ? records.loading : catalog.running) && !grid.count }
            LText {
                anchors.centerIn: parent
                width: parent.width
                wrapMode: Text.WordWrap
                horizontalAlignment: Text.AlignHCenter
                textFormat: Text.PlainText
                visible: !(root.wall ? feed.loading : root.liked ? likeList.running : root.history ? records.loading : catalog.running) && !grid.count
                text: root.wall && feed.error ? feed.error
                    : root.wall && !feed.submitted ? I18n.tr("Choose filters and press Search or Enter")
                    : root.history ? I18n.tr("No matching previews")
                    : root.liked && root.shuffleFilter !== "all" ? I18n.tr("No wallpapers match this shuffle filter")
                    : root.liked ? I18n.tr("No matching likes. Use the heart to save a wallpaper here.")
                    : root.savedOnline && !root.savedOnlineItems.length ? I18n.tr("Apply or download an online wallpaper to save it here")
                    : I18n.tr("No matches. Try another source or resolution.")
            }
        }
        Rectangle { Layout.fillWidth: true; implicitHeight: 1; color: Theme.divider }
        RowLayout {
            Layout.fillWidth: true
            Column {
                Layout.fillWidth: true
                LText { width: parent.width; textFormat: Text.PlainText; role: "titleMedium"; text: root.selected ? root.selected.name : I18n.tr("Wallpapers"); elide: Text.ElideMiddle }
                LText {
                    width: parent.width
                    textFormat: Text.PlainText
                    elide: Text.ElideRight
                    color: Theme.subtext
                    text: root.progress || (root.liked && root.shuffle.message) || (root.wall && feed.error) || root.message || (root.wall && feed.submitted && feed.dirty && I18n.tr("Press Search to update results")) || (root.selected ? root.selected.source + "  ·  " + (root.selected.width ? root.selected.width + " × " + root.selected.height : I18n.tr("Size unverified")) + "  ·  " : "") + grid.count + " " + (root.wall ? I18n.tr("loaded") : I18n.tr("wallpapers"))
                }
            }
            LText {
                visible: root.wall && feed.total >= 0 && !feed.dirty
                text: Number(feed.total).toLocaleString(Qt.locale(), "f", 0) + " " + I18n.tr("results")
                color: Theme.subtext
            }
            LoadingIndicator {
                visible: root.wall && feed.loading && grid.count > 0
                implicitWidth: Theme.dp(26)
                implicitHeight: Theme.dp(26)
            }
            Button {
                visible: root.wall && !feed.dirty && feed.more
                variant: "text"
                disabled: feed.loading
                text: feed.loading ? I18n.tr("Loading page") + " " + (feed.page + 1) : I18n.tr("Load more")
                onClicked: feed.nextPage()
            }
            IconButton { visible: !!root.message; icon: "close"; onClicked: root.message = "" }
            IconButton {
                visible: root.history
                icon: "delete"
                tooltip: I18n.tr("Remove from history")
                disabled: !root.selected || records.removing
                onClicked: if (root.selected?.historyKey) root.forgetHistory(root.selected.historyKey)
            }
            IconButton { icon: "favorite"; iconFill: root.saved ? 1 : 0; disabled: !root.selected || root.busy || likeList.running; tooltip: root.saved ? I18n.tr("Remove from Liked") : I18n.tr("Save to Liked"); onClicked: root.toggleFavorite() }
            IconButton { icon: "download"; visible: !!root.selected && !root.selected.path; disabled: root.busy; onClicked: root.run("download", root.selected.category, root.selected.remote, false) }
            Button { variant: "text"; icon: "visibility"; text: I18n.tr("Preview"); disabled: !root.selected || root.saving; onClicked: root.openPreview() }
            Button { text: I18n.tr("Apply wallpaper"); disabled: !root.selected || root.busy; onClicked: root.applySelection() }
        }
    }

    MouseArea {
        anchors.fill: parent
        visible: !!root.menu || root.preview || root.confirming
        onClicked: root.dismiss()
        onWheel: event => event.accepted = true
        Rectangle {
            anchors.fill: parent
            visible: root.preview || root.confirming
            color: Theme.alpha(Theme.surfaceLowest, 0.96)
            radius: Theme.rad(18)
        }
        Image {
            id: previewThumb
            anchors.fill: large
            visible: large.visible && !videoPreview.ready && large.status !== Image.Ready && previewSample.status !== Image.Ready
            asynchronous: true
            fillMode: Image.PreserveAspectFit
            sourceSize.width: grid.thumbWidth
            source: root.matchingPreview ? root.thumbnailUrl(root.selected) : ""
        }
        Image {
            id: previewSample
            anchors.fill: large
            visible: large.visible && large.status !== Image.Ready
            asynchronous: true
            cache: false
            fillMode: Image.PreserveAspectFit
            sourceSize.width: large.sourceSize.width
            source: root.matchingPreview && !root.previewingVideo ? root.fileUrl(records.samplePath) : ""
        }
        Image {
            id: large
            anchors { left: parent.left; right: parent.right; top: parent.top; bottom: previewBar.top; margins: Theme.dp(12) }
            visible: root.matchingPreview && !root.confirming
            asynchronous: true
            cache: false
            fillMode: Image.PreserveAspectFit
            sourceSize.width: Math.max(1, Math.round(width * Screen.devicePixelRatio))
            source: root.matchingPreview && !root.previewingVideo ? root.fileUrl(records.previewPath) : ""
        }
        Loader {
            id: videoPreview
            anchors.fill: large
            readonly property string path: root.previewingVideo ? root.availablePath || records.previewPath : ""
            readonly property bool ready: !!item && item.player.hasVideo && item.player.playbackState === MediaPlayer.PlayingState
            readonly property bool failed: !!item && item.player.error !== MediaPlayer.NoError
            property bool restarting: false
            active: large.visible && !!path && !root.pickingFolder && !restarting
            visible: ready
            function restart() {
                restarting = true
                Qt.callLater(() => restarting = false)
            }
            sourceComponent: VideoOutput {
                id: previewOutput
                readonly property alias player: previewPlayer
                fillMode: VideoOutput.PreserveAspectFit
                MediaPlayer {
                    id: previewPlayer
                    source: root.fileUrl(videoPreview.path)
                    videoOutput: previewOutput
                    autoPlay: true
                    loops: MediaPlayer.Infinite
                }
            }
        }
        LoadingIndicator {
            anchors.centerIn: parent
            visible: large.visible && previewBar.loading && previewThumb.status !== Image.Ready
                     && previewSample.status !== Image.Ready
        }
        Rectangle {
            anchors { left: previewBar.left; right: previewBar.right; bottom: previewBar.top; bottomMargin: Theme.dp(4) }
            height: Theme.dp(3)
            radius: height / 2
            color: Theme.surfaceHigh
            visible: previewBar.loading && records.total > 0
            Rectangle {
                height: parent.height
                radius: parent.radius
                width: parent.width * (records.total ? Math.min(1, records.received / records.total) : 0)
                color: Theme.accent
            }
        }
        IconButton { anchors.right: parent.right; visible: root.preview && !root.confirming; icon: "close"; variant: "tonal"; onClicked: root.dismiss() }
        RowLayout {
            id: previewBar
            readonly property string failure: large.status === Image.Error || videoPreview.failed ? I18n.tr("Preview unavailable") :
                root.previewingVideo && root.availablePath ? "" : records.previewError
            readonly property bool loading: visible && !failure && (root.previewingVideo ? !videoPreview.ready : large.status !== Image.Ready)
            readonly property bool actionBlocked: !root.matchingPreview || root.busy || !!root.pendingPreviewAction ||
                                                  (!!records.previewError && !root.previewOriginal && !root.previewingWaifu)
            readonly property string waitingLabel: ({
                apply: I18n.tr("Apply after download"),
                like: I18n.tr("Save to Liked after download"),
                download: I18n.tr("Choose folder after download")
            })[root.pendingPreviewAction] || ""
            visible: root.preview && !root.confirming
            anchors { left: parent.left; right: parent.right; bottom: parent.bottom; margins: Theme.dp(12) }
            spacing: Theme.dp(10)
            LText {
                Layout.fillWidth: true
                text: {
                    if (previewBar.failure) return previewBar.failure
                    const waiting = previewBar.waitingLabel
                    if (!previewBar.loading) return waiting || root.progress || root.message || root.selected?.name || ""
                    if (!records.received || records.previewPath) return waiting || I18n.tr("Loading preview…")
                    return (waiting ? waiting + "  ·  " : "") + root.transferProgress(records.received, records.total)
                }
                textFormat: Text.PlainText
                elide: Text.ElideMiddle
            }
            Button {
                icon: "refresh"
                text: I18n.tr("Retry")
                visible: !!previewBar.failure
                disabled: !root.matchingPreview || root.busy
                onClicked: root.openPreview(true)
            }
            Button {
                icon: "favorite"
                text: root.saved ? I18n.tr("Liked") : I18n.tr("Like")
                variant: root.saved ? "tonal" : "outlined"
                disabled: previewBar.actionBlocked || likeList.running
                onClicked: root.toggleFavorite()
            }
            Button {
                icon: "download"
                text: I18n.tr("Download…")
                variant: "tonal"
                disabled: previewBar.actionBlocked
                onClicked: root.openPreviewFolder()
            }
            Button {
                icon: "check"
                text: I18n.tr("Apply")
                disabled: previewBar.actionBlocked
                onClicked: root.applySelection()
            }
        }
        MouseArea {
            anchors.fill: parent
            visible: root.pickingFolder
            onClicked: root.dismiss()
            Rectangle { anchors.fill: parent; color: Theme.alpha(Theme.surfaceLowest, 0.75) }
            Loader {
                active: root.pickingFolder
                anchors.centerIn: parent
                width: Math.min(Theme.dp(580), parent.width - Theme.dp(24))
                height: Math.min(Theme.dp(530), parent.height - Theme.dp(24))
                sourceComponent: PreviewFolder {
                    folder: root.destination
                    folderUrl: root.fileUrl(root.destination)
                    saving: exportJob.running
                    error: root.exportError
                    onNavigate: path => { root.exportError = ""; root.destination = path }
                    onCancel: root.dismiss()
                    onSave: root.savePreview()
                }
            }
        }
        Column {
            visible: root.confirming
            anchors.centerIn: parent
            width: Math.min(parent.width, Theme.dp(500))
            spacing: Theme.dp(14)
            LText {
                role: "titleLarge"
                text: root.pendingTrash ? I18n.tr("Move wallpaper to Trash?") : root.clearingHistory ? I18n.tr("Clear preview history?") : root.pendingUnlike ? I18n.tr("Remove from Liked?") : I18n.tr("Remove downloaded wallpapers?")
            }
            LText {
                width: parent.width
                wrapMode: root.pendingTrash ? Text.Wrap : Text.WordWrap
                textFormat: Text.PlainText
                text: root.pendingTrash ? root.pendingTrash.path
                    : root.clearingHistory ? I18n.tr("Cached previews will be removed. Your wallpapers and likes will stay.") : root.pendingUnlike ? (root.pendingUnlike.legacy ? I18n.tr("The original file will stay in place.") : I18n.tr("Only the copy in Liked will be deleted. Other files stay in place.")) : root.provider + " · " + (root.category ? Gallery.packLabel(root.category) : I18n.tr("All packs")) + "\n" +
                    I18n.tr("All managed downloads in this group will be deleted, including hidden results. The current wallpaper and personal files stay. You can download these packs again.")
            }
            Row {
                spacing: Theme.dp(12)
                Button { text: I18n.tr("Cancel"); variant: "tonal"; onClicked: root.dismiss() }
                Button {
                    text: root.pendingTrash ? I18n.tr("Move to Trash") : root.clearingHistory ? I18n.tr("Clear history") : root.pendingUnlike ? I18n.tr("Remove like") : I18n.tr("Remove downloads")
                    danger: true
                    disabled: !!root.pendingTrash && root.pendingTrash.path === root.appliedPath
                    onClicked: {
                        if (root.pendingTrash) root.trashSelection()
                        else if (root.clearingHistory) root.forgetHistory("")
                        else if (root.pendingUnlike) root.removeLike()
                        else root.run("remove", root.category, "", false)
                    }
                }
            }
        }
        Rectangle {
            id: popup
            visible: !!root.menu
            readonly property bool isPack: root.menu === "pack"
            readonly property bool isSource: root.menu === "source"
            readonly property var choices: root.choices[root.menu] || []
            readonly property Item trigger: choices.length && root.filterTrigger ? root.filterTrigger : isPack ? packButton : isSource ? sourceButton : sizeButton
            x: Math.max(0, Math.min(parent.width - width, trigger.x - filters.contentX))
            y: filters.y + filters.height + Theme.dp(4)
            width: Math.min(parent.width, Theme.dp(isPack ? 340 : 250))
            height: Math.max(0, Math.min(parent.height - y, options.contentHeight + Theme.dp(16)))
            radius: Theme.rad(18)
            border.color: Theme.outline
            color: Theme.surfaceHighest
            ListView {
                id: options
                anchors.fill: parent
                anchors.margins: Theme.dp(8)
                clip: true
                model: popup.choices.length ? popup.choices : popup.isPack ? [{category:""}].concat(root.packs) : popup.isSource ? root.sources : root.resolutions
                delegate: Rectangle {
                    id: option
                    required property var modelData
                    required property int index
                    readonly property bool active: popup.choices.length ? feed[root.menu] === modelData[0] : popup.isPack ? root.category === modelData.category : index === (popup.isSource ? root.sourceIndex : root.resolution)
                    width: options.width
                    height: Theme.dp(popup.isPack && index ? 58 : 40)
                    radius: Theme.rad(10)
                    color: active || optionHover.hovered ? Theme.secondaryContainer : "transparent"
                    HoverHandler { id: optionHover; cursorShape: Qt.PointingHandCursor }
                    MouseArea {
                        anchors.fill: parent
                        onClicked: {
                            if (popup.choices.length) feed[root.menu] = option.modelData[0]
                            else if (popup.isSource) root.switchSource(option.index)
                            else if (popup.isPack) root.category = option.modelData.category
                            else root.resolution = option.index
                            root.menu = ""
                        }
                    }
                    Column {
                        x: Theme.dp(12)
                        anchors.verticalCenter: parent.verticalCenter
                        width: parent.width - Theme.dp(62)
                        LText {
                            width: parent.width
                            elide: Text.ElideRight
                            textFormat: Text.PlainText
                            text: popup.choices.length ? I18n.tr(option.modelData[1]) : popup.isPack ? (option.index ? Gallery.packLabel(option.modelData.category) : I18n.tr("All packs")) : String(option.modelData)
                        }
                        LText {
                            visible: popup.isPack && option.index > 0
                            role: "bodySmall"
                            text: visible ? option.modelData.count + " " + I18n.tr("wallpapers") + " · " + Math.ceil(option.modelData.bytes / 1000000) + " MB" : ""
                        }
                    }
                    IconButton {
                        anchors.right: parent.right
                        anchors.verticalCenter: parent.verticalCenter
                        visible: popup.isPack && root.online && option.index > 0
                        icon: option.modelData.saved === option.modelData.count ? "check" : "download"
                        disabled: root.busy || icon === "check"
                        tooltip: I18n.tr("Download pack")
                        onClicked: root.run("download", option.modelData.category, "", false)
                    }
                }
            }
        }
    }
}
