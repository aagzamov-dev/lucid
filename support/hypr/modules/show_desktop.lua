-- Fade in place so tiled layouts, floating geometry and stacking stay intact.
local tag = "lucid-show-desktop"
local output, desktop

hl.window_rule({
    name = tag,
    match = { tag = tag },
    opacity = 0,
    no_focus = true,
    no_blur = true,
    no_shadow = true,
    no_dim = true,
})

local function mark(window, prefix)
    hl.dispatch(hl.dsp.window.tag({ window = window, tag = prefix .. tag }))
end

local function sync()
    hl.dispatch(hl.dsp.event(tag .. ":" .. (output or "")))
end

local function restore()
    if not output then return end
    output, desktop = nil, nil
    for _, window in ipairs(hl.get_windows({ tag = tag })) do
        mark(window, "-")
    end
    sync()
end

local function toggle()
    if output then return restore() end
    local monitor = hl.get_active_monitor()
    if not monitor or not monitor.active_workspace then return end
    local function hide(workspace)
        if not workspace then return end
        for _, window in ipairs(workspace:get_windows()) do
            if window.mapped and not window.hidden then
                output, desktop = monitor.name, monitor.active_workspace.id
                mark(window, "+")
            end
        end
    end
    hide(monitor.active_workspace)
    hide(monitor.active_special_workspace)
    if output then sync() end
end

local function check_desktop()
    if not output then return end
    for _, monitor in ipairs(hl.get_monitors()) do
        if monitor.name == output and monitor.active_workspace and monitor.active_workspace.id == desktop then
            return
        end
    end
    restore()
end

hl.on("workspace.active", check_desktop)
hl.on("monitor.removed", check_desktop)
hl.on("window.open", function(window)
    if output and window.monitor and window.monitor.name == output and window.workspace and window.workspace.visible then
        mark(window, "+")
    end
end)

-- Palette changes reload Hyprland. The tags survive the Lua module reload.
hl.on("config.reloaded", function()
    for _, window in ipairs(hl.get_windows({ tag = tag })) do
        local monitor = window.monitor
        if monitor and monitor.active_workspace and window.workspace and window.workspace.visible then
            output, desktop = monitor.name, monitor.active_workspace.id
        else
            mark(window, "-")
        end
    end
    sync()
end)

return { toggle = toggle, sync = sync }
