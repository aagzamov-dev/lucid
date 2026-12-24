import QtQuick
import Quickshell.Io
import qs
import "Gallery.js" as Gallery

// Search owns its page cursor and model. Appending a page never rebuilds the
// visible delegates or moves the current selection.
Item {
    id: feed
    required property bool active
    required property string script
    required property string query
    required property var minimum
    property string provider: "Wallhaven"
    readonly property bool konachan: provider === "Konachan"
    readonly property bool waifu: provider === "WallpaperWaifu"
    readonly property bool wallhaven: provider === "Wallhaven"
    // Each preset supplies this provider's tags and, on Wallhaven, its category mask.
    readonly property var topics: waifu ? [
        ["", "All categories"], ["abstract", "Abstract"], ["animals", "Animals"],
        ["anime", "Anime"], ["fantasy", "Fantasy"], ["games", "Games"],
        ["landscape", "Landscape"], ["lifestyle", "Lifestyle"], ["movies", "Movies"],
        ["others", "Others"], ["pixel-art", "Pixel Art"], ["sci-fi", "Sci-fi"], ["vehicles", "Vehicles"]
    ] : konachan ? [
        ["", "All categories"], ["scenic", "Anime Scenery"], ["car", "Anime Cars"],
        ["original", "Original"], ["city", "City"], ["night", "Night"], ["forest", "Forest"],
        ["moon", "Moon"], ["space", "Cosmos"], ["stars", "Stars"], ["japanese_clothes", "Japanese Clothing"]
    ] : [
        ["", "All categories", "111"], ["anime girls", "Anime Girls", "010"],
        ["car", "Anime Cars", "010"], ["landscape", "Anime Scenery", "010"],
        ["cars", "Cars", "100"], ["JDM", "JDM", "110"], ["cyberpunk", "Cyberpunk", "110"],
        ["nature", "Nature", "110"], ["moon", "Moon", "110"], ["space", "Cosmos", "110"],
        ["Japan", "Japan", "110"], ["minimalism", "Minimal", "110"]
    ]
    property string topic: ""
    onTopicChanged: if (wallhaven) categories = topics.find(row => row[0] === topic)?.[2] || "111"
    property int total: -1
    property string categories: "111"
    property string sorting: "date_added"
    property string order: "desc"
    property string ratio: "16x9"
    property string colorCode: ""
    property string range: "1M"
    property int page: 0
    property int emptyPages: 0
    property int lastPage: 0
    property string seed: ""
    property string error: ""
    property int generation: 0
    property var seen: new Set()
    readonly property alias model: items
    property var submitted: null
    property var pageCache: new Map()
    readonly property bool loading: request.running
    readonly property bool dirty: !submitted || JSON.stringify(parameters) !== JSON.stringify(submitted)
    readonly property bool more: page > 0 && page < lastPage
    readonly property bool collection: parameters.collection !== undefined
    readonly property var parameters: {
        if (waifu) {
            const search = {provider, q: query.trim(), category: topic}
            if (minimum[0] && minimum[1]) search.atleast = minimum.join("x")
            return search
        }
        const text = [topic, query.trim()].filter(Boolean).join(" ")
        if (konachan) {
            const search = {provider, q: text, sorting, purity: "100"}
            if (minimum[0] && minimum[1]) search.atleast = minimum.join("x")
            if (ratio) search.ratios = ratio
            return search
        }
        const p = Gallery.wallQuery(query, minimum, categories)
        if (!p.collection) {
            p.q = text
            p.sorting = sorting
            p.order = order
            if (sorting === "toplist") p.topRange = range
            if (ratio) p.ratios = ratio
            if (colorCode) p.colors = colorCode
        }
        return p
    }
    signal resetView()
    signal pageReady()

    ListModel { id: items; dynamicRoles: true }

    function cancelSearch() {
        if (!request.running) return
        generation++
        request.running = false
    }

    function reset() {
        generation++
        if (request.running) request.running = false
        submitted = null
        error = ""
        total = -1
        page = lastPage = emptyPages = 0
        seed = ""
        seen = new Set()
        items.clear()
        resetView()
    }

    // Editing filters is local. Only Search/Enter (or explicit Refresh) commits them.
    function submit(force) {
        if (!active) return
        reset()
        submitted = parameters
        if (force) pageCache.clear()
        if (!request.running) nextPage()
    }

    function nextPage() {
        if (!active || !submitted || dirty || request.running || (!more && page)) return
        const params = Object.assign({}, submitted, {page: page + 1})
        if (seed) params.seed = seed
        error = ""
        const key = JSON.stringify(params)
        const hit = pageCache.get(key)
        if (hit && Date.now() - hit.time < 300000) {
            acceptPage(hit.reply)
            return
        }
        request.token = generation
        request.cacheKey = key
        request.command = ["python3", script, "search", key]
        request.running = true
    }

    function rememberPage(key, reply) {
        if (!key || reply.error || !Array.isArray(reply.items)) return
        pageCache.delete(key)
        if (pageCache.size >= 12) pageCache.delete(pageCache.keys().next().value)
        pageCache.set(key, {time: Date.now(), reply})
    }

    function clearDownloads(source, category) {
        if (source !== provider && source !== "Downloaded") return
        for (let i = 0; i < items.count; ++i) {
            const row = items.get(i).entry
            if (row.path && (!category || row.category === category))
                items.setProperty(i, "entry", Object.assign({}, row, {path: ""}))
        }
    }

    function markSaved(remote, path) {
        pageCache.forEach(hit => {
            const item = hit.reply.items.find(row => row.remote === remote)
            if (item) item.path = path
        })
        for (let i = 0; i < items.count; ++i) {
            const row = items.get(i).entry
            if (row.remote === remote) {
                items.setProperty(i, "entry", Object.assign({}, row, {path}))
                return
            }
        }
    }

    function acceptPage(reply) {
        if (reply.error) {
            error = reply.error
            return
        }
        if (!Array.isArray(reply.items) || Number(reply.page) !== page + 1) {
            error = I18n.tr("Unexpected search response")
            return
        }
        const before = items.count
        const size = (submitted.atleast || "0x0").split("x")
        for (const row of reply.items) {
            if (row.source !== provider || seen.has(row.remote) || row.width < Number(size[0]) || row.height < Number(size[1])) continue
            if (!waifu && row.purity !== "sfw") continue
            seen.add(row.remote)
            items.append({entry: row})
        }
        total = Number.isInteger(reply.total) && reply.total >= 0 ? reply.total : -1
        emptyPages = items.count === before ? emptyPages + 1 : 0
        page = reply.page
        lastPage = reply.lastPage
        seed = reply.seed || ""
        pageReady()
    }

    Process {
        id: request
        property int token: -1
        property string cacheKey: ""
        onExited: if (token !== feed.generation && feed.submitted) Qt.callLater(feed.nextPage)
        stdout: StdioCollector {
            onStreamFinished: {
                if (request.token !== feed.generation) return
                try {
                    const reply = JSON.parse(text)
                    feed.rememberPage(request.cacheKey, reply)
                    feed.acceptPage(reply)
                }
                catch (_) { feed.error = I18n.tr("Search failed. Try refreshing.") }
            }
        }
    }
}
