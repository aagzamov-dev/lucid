.pragma library

function address(value) {
    const a = String(value || "").toLowerCase();
    return /^(0x)?[0-9a-f]+$/.test(a) ? (a.indexOf("0x") === 0 ? a : "0x" + a) : "";
}

function pair(value, positive) {
    return Array.isArray(value) && value.length === 2
        && value.every(n => typeof n === "number" && isFinite(n) && (!positive || n > 0));
}

function validState(state) {
    return state && state.version === 1 && Array.isArray(state.desktops)
        && state.desktops.every(d => Number.isInteger(d.id) && d.id > 0 && typeof d.monitor === "string"
            && Array.isArray(d.windows) && d.windows.every(w => address(w.address) !== ""
                && pair(w.at, false) && pair(w.size, true)));
}

function previewSize(width, height, maxWidth, maxHeight) {
    width = Number(width) > 0 ? Number(width) : 800;
    height = Number(height) > 0 ? Number(height) : 600;
    const scale = Math.min(0.18, maxWidth / width, maxHeight / height);
    return { width: width * scale, height: height * scale };
}

function fitPicture(width, height, sourceWidth, sourceHeight) {
    const scale = Math.min(1, width / sourceWidth, height / sourceHeight);
    return { width: sourceWidth * scale, height: sourceHeight * scale };
}

// Keep capture delegates alive while metadata or focus order changes.
function syncPreviews(model, windows) {
    const wanted = windows.map(w => ({
        appAddress: address(w.address), appClass: String(w.class || ""), appTitle: String(w.title || ""),
        sourceWidth: pair(w.size, true) ? w.size[0] : 800,
        sourceHeight: pair(w.size, true) ? w.size[1] : 600
    }));
    const addresses = wanted.map(w => w.appAddress);
    for (let i = model.count - 1; i >= 0; --i) {
        if (addresses.indexOf(model.get(i).appAddress) < 0) model.remove(i);
    }
    for (let i = 0; i < wanted.length; ++i) {
        let existing = -1;
        for (let j = i; j < model.count; ++j) {
            if (model.get(j).appAddress === wanted[i].appAddress) { existing = j; break; }
        }
        if (existing < 0) model.insert(i, wanted[i]);
        else {
            if (existing !== i) model.move(existing, i, 1);
            for (const key of ["appClass", "appTitle", "sourceWidth", "sourceHeight"]) {
                if (model.get(i)[key] !== wanted[i][key]) model.setProperty(i, key, wanted[i][key]);
            }
        }
    }
}
