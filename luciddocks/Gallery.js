function label(category) {
    if (category === "Landscapes") return "Nature"
    if (category === "Animes" || category === "@anime") return "Anime"
    return category.replace(/_/g, " ").replace(/\b[a-z]/g, c => c.toUpperCase())
}

// Qt can round the Wayland buffer scale up to 2 on a fractional-scale display.
function screenSize(outputs, name, width, height, scale) {
    const output = outputs.find(o => o.name === name && o.width && o.height)
    return output ? [output.width, output.height] : [Math.round(width * scale), Math.round(height * scale)]
}

function isAnime(category) {
    return ["anime", "Animes", "anime_girls", "Anime"].includes(category)
}

function localTabs(packs) {
    if (!packs.some(p => isAnime(p.category))) return packs
    return [{category:"@anime"}].concat(packs.filter(p => !isAnime(p.category)))
}

function packLabel(category) {
    if (["General", "Anime", "People"].includes(category)) return "Wallhaven · " + category
    if (category === "anime") return "OS Wallpapers · Anime"
    if (category === "Animes") return "Joao · Anime"
    return label(category)
}

function packs(rows) {
    const groups = new Map()
    for (const row of rows) {
        if (!row.category) continue
        if (!groups.has(row.category))
            groups.set(row.category, {category: row.category, count: 0, bytes: 0, saved: 0})
        const pack = groups.get(row.category)
        pack.count++
        pack.bytes += row.size || 0
        if (row.path) pack.saved++
    }
    return Array.from(groups.values()).sort((a,b) => label(a.category).localeCompare(label(b.category)))
}

function filterRows(rows, category, query, w, h, favorites) {
    const words = query.trim().toLowerCase()
    return rows.filter(row => (!category || row.category === category || (category === "@anime" && isAnime(row.category)))
        && (!words || (row.name + " " + label(row.category || "")).toLowerCase().includes(words))
        && (!favorites || favorites.includes(row.path))
        && (!row.width || !row.height || (row.width >= w && row.height >= h)))
}

// Wallhaven encodes categories as three independent bits.
function toggleBit(bits, index) {
    const next = bits.slice(0, index) + (bits[index] === "1" ? "0" : "1") + bits.slice(index + 1)
    return next === "000" ? bits : next
}

function wallQuery(text, minimum, categories) {
    const query = {categories, purity: "100"}
    const collection = /^collection:([\w-]+\/\d+)$/i.exec(text.trim())
    if (collection) query.collection = collection[1]
    else query.q = text.trim()
    if (minimum[0] && minimum[1]) query.atleast = minimum.join("x")
    return query
}
