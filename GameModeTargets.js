.pragma library

function defaults() {
    return ["@steam", "@stellar"];
}

function areDefaults(targets) {
    const preset = defaults();
    return targets.length === preset.length && preset.every(target => targets.includes(target));
}

function normalizeInput(value) {
    if (typeof value !== "string")
        return "";
    return /[\x00-\x1f\x7f]/.test(value) ? "" : value.trim().toLowerCase();
}

function windowClass(value) {
    const target = normalizeInput(value);
    return target.startsWith("@") || target === "org.freedesktop.xwayland" ? "" : target;
}

function gameFolder(value) {
    const folder = normalizeInput(value);
    if (!folder || folder === "." || folder === ".." || /[\\/]/.test(folder))
        return "";
    return folder === "stellar blade" ? "@stellar" : "@lexar:" + folder;
}

function normalizeList(targets) {
    if (!Array.isArray(targets))
        return defaults();

    const normalized = new Set();
    for (const target of targets) {
        const value = normalizeInput(target);
        const rule = value === "@steam" || value === "@stellar" ? value
            : (value.startsWith("@lexar:") ? gameFolder(value.slice(7)) : windowClass(value));
        if (rule)
            normalized.add(rule);
    }
    return Array.from(normalized);
}

function runningChoices(windows, existing) {
    const seen = new Set(existing);
    const result = [];
    for (const window of windows) {
        const info = window.lastIpcObject || {};
        const classes = [info.initialClass, info.class, window.wayland?.appId].map(windowClass).filter(Boolean);
        const target = classes[0];
        if (!target || classes.some(value => seen.has(value)))
            continue;
        if (classes.some(value => ["steam", "steam.exe", "steamwebhelper", "steamwebhelper.exe", "com.valvesoftware.steam"].includes(value)))
            continue;
        if (seen.has("@steam") && classes.some(value => /^steam_app_[1-9][0-9]*$/.test(value)))
            continue;
        if (seen.has("@stellar") && classes.some(value => ["sb.exe", "sb-win64-shipping.exe", "stellarblade.exe"].includes(value)))
            continue;
        result.push({ target, title: window.title || target });
        seen.add(target);
    }
    return result;
}
