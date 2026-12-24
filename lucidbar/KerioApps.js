.pragma library

function fromJson(text) {
    let apps;
    try {
        apps = JSON.parse(text);
    } catch (_) {
        apps = null;
    }
    if (!Array.isArray(apps)) {
        return [
            {id: "kitty", enabled: true, scope: "saved"},
            {id: "rookery", enabled: true, scope: "saved"}
        ];
    }
    const seen = new Set();
    return apps.filter(app => {
        if (!app || typeof app.id !== "string" || !app.id || seen.has(app.id))
            return false;
        seen.add(app.id);
        return true;
    }).map(app => ({id: app.id, enabled: app.enabled !== false,
                   scope: app.scope === "saved" ? "saved" : "all"}));
}
