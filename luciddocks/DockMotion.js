.pragma library

function panelRect(windowRect, screen, panelWidth, panelHeight, bottomMargin) {
    const {x, y, width, height} = windowRect;
    if (![x, y, width, height].every(Number.isFinite) || width <= 0 || height <= 0)
        return null;
    if (x >= screen.x + screen.width || y >= screen.y + screen.height
        || x + width <= screen.x || y + height <= screen.y)
        return null;
    return {
        x: x - screen.x + (panelWidth - screen.width) / 2,
        y: y - screen.y - screen.height + panelHeight + bottomMargin,
        width,
        height
    };
}

function interpolateRect(from, to, progress) {
    // Let the bottom edge clear the dock early, then land on the tile.
    // Limit the bend so the window's center always travels toward its target.
    const travel = Math.abs(to.y + to.height / 2 - from.y - from.height / 2);
    const lift = Math.min(320, travel * 0.8) * progress * (1 - progress);
    return {
        x: from.x + (to.x - from.x) * progress,
        y: from.y + (to.y - from.y) * progress - lift,
        width: from.width + (to.width - from.width) * progress,
        height: from.height + (to.height - from.height) * progress
    };
}
