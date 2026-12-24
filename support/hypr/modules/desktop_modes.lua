local M = {}
local json = require("modules.json")
local stage_ok, stage = pcall(require, "modules.stage_manager")
if not stage_ok then
    stage = { is_active = function() return false end, leave = function() return true end,
        enter = function() return false end }
end
local path = (os.getenv("HOME") or "") .. "/.config/lucid/desktop-modes.json"
local window_tag = "lucid-desktop-floated"
local minimized = "special:minimized"
local transition_tag = "lucid-dock-window-transition"
local unhide_tag = "lucid-dock-window-no-anim"
local floating_desktops = {}

hl.window_rule({
    name = transition_tag,
    match = { tag = transition_tag },
    no_anim = true,
    opacity = 0,
})
hl.window_rule({ name = unhide_tag, match = { tag = unhide_tag }, no_anim = true })

local function desktop_id(workspace)
    local id = workspace and workspace.id
    if id and id > 0 and not workspace.special then return id end
end

do
    local file = io.open(path, "r")
    if file then
        local ok, ids = pcall(json.decode, file:read("*a"))
        file:close()
        if ok and type(ids) == "table" then
            for _, id in ipairs(ids) do
                if math.type(id) == "integer" and id > 0 then floating_desktops[id] = true end
            end
        end
    end
end

local function save_mode(id, floating)
    local ids = {}
    for desktop in pairs(floating_desktops) do
        if desktop ~= id then ids[#ids + 1] = desktop end
    end
    if floating then ids[#ids + 1] = id end
    table.sort(ids)

    local pending = path .. ".tmp"
    local file = io.open(pending, "w")
    if not file then return false end
    local written = file:write(json.encode(ids), "\n")
    local closed = file:close()
    if not (written and closed and os.rename(pending, path)) then
        os.remove(pending)
        return false
    end
    floating_desktops[id] = floating or nil
    return true
end

local function eligible(window)
    if not window.mapped or window.hidden or window.pinned or (window.fullscreen or 0) ~= 0 then return false end
    if window.accepts_input == false then
        local workspace = window.workspace
        local covered = workspace and (workspace.has_fullscreen == true or (workspace.fullscreen_mode or 0) ~= 0 or workspace.fullscreen_window ~= nil)
        if not covered then return false end
    end
    if window.xwayland and window.title == "" then return false end
    local class = window.class or ""
    if class == "lucid.lumen" and (window.title or ""):match(" — Lumen$") then return false end
    return class ~= "xdg-desktop-portal-gtk" and class ~= "xdg-desktop-portal-gnome"
        and class ~= "zenity" and class ~= "kdialog" and class ~= "org.kde.kdialog"
end

local function set_mode(window, id, explicit)
    if floating_desktops[id] then
        if window.floating then return end
        hl.dispatch(hl.dsp.window.float({ window = window, action = "enable" }))
        if window.floating then
            hl.dispatch(hl.dsp.window.tag({ window = window, tag = "+" .. window_tag }))
        end
        return
    end

    -- Only a deliberate toggle overrides manual placement and app rules.
    local managed = false
    for _, tag in ipairs(window.tags or {}) do
        if tag == window_tag then managed = true; break end
    end
    if window.floating and (explicit or managed) then
        hl.dispatch(hl.dsp.window.float({ window = window, action = "disable" }))
    end
    if managed and not window.floating then
        hl.dispatch(hl.dsp.window.tag({ window = window, tag = "-" .. window_tag }))
    end
end

local function apply_mode(window, workspace)
    local id = desktop_id(workspace)
    if id and not stage.is_active(id) and eligible(window) then set_mode(window, id, false) end
end

local function address_of(value)
    return type(value) == "string" and value:match("^0x[%da-fA-F]+$")
end

local function minimizable(window)
    return window and window.mapped and not window.hidden and not window.pinned and not window.group
        and desktop_id(window.workspace) and address_of(window.address)
end

-- XWayland can send two restore requests for the second click.
local x11_restore = {}

function M.square(address, requested)
    if type(requested) ~= "boolean" then return false end
    local window = address_of(address) and hl.get_window("address:" .. address)
    if not minimizable(window) then return false end
    local paired = x11_restore[address]
    x11_restore[address] = nil
    local internal, client = window.fullscreen or 0, window.fullscreen_client or 0
    if internal >= 2 or client >= 2 then return false end

    local on_stage = stage.is_active(window.workspace.id)
    if on_stage and stage.manages and not stage.manages(window) then return false end
    if on_stage and requested and stage.is_maximized and stage.is_maximized(window) then
        return stage.toggle_maximize(window)
    end
    if on_stage or internal == 1 or client == 1 then
        local mode = requested and 1 or 0
        if internal == mode and client == mode then return false end
        local result = hl.dispatch(hl.dsp.window.fullscreen_state({
            window = window, internal = mode, client = mode, action = "set",
        }))
        return type(result) ~= "table" or result.ok ~= false
    end
    if not requested and not paired then return false end

    local floating = not window.floating
    hl.dispatch(hl.dsp.window.float({ window = window, action = floating and "enable" or "disable" }))
    if window.floating ~= floating then return false end
    if requested and window.xwayland then x11_restore[address] = true end
    if floating then
        hl.dispatch(hl.dsp.window.resize({ window = window, x = 1366, y = 768 }))
        hl.dispatch(hl.dsp.window.center({ window = window }))
    end
    return true
end

local function window_geometry(window)
    local name = window.monitor and window.monitor.name
    if not name or not name:match("^[%w_.-]+$") then return end
    local at, size = window.at or {}, window.size or {}
    local x, y = at.x or at[1], at.y or at[2]
    local w, h = size.x or size[1], size.y or size[2]
    if type(x) ~= "number" or type(y) ~= "number" or type(w) ~= "number" or type(h) ~= "number" or w < 1 or h < 1 then return end
    return ("%s %s %.0f %.0f %.0f %.0f"):format(window.address, name, x, y, w, h)
end

local function request_dock_minimize(window)
    if minimizable(window) then
        local geometry = window_geometry(window)
        local action = geometry and "minimizeAt " .. geometry or "minimize " .. window.address
        hl.dispatch(hl.dsp.exec_cmd("qs ipc call -- dock " .. action))
    end
end

function M.request_minimize()
    request_dock_minimize(hl.get_active_window())
end

-- Some clients repeat the request while the dock is capturing the window.
local pending_minimize = {}
hl.on("window.minimize", function(window, requested)
    if not requested or not minimizable(window) then return end
    local address = window.address
    if pending_minimize[address] then return end
    pending_minimize[address] = hl.timer(function() pending_minimize[address] = nil end,
        { timeout = 150, type = "oneshot" })
    request_dock_minimize(window)
end)

local held_windows = {}

local function mark_transition(window, prefix, tag)
    hl.dispatch(hl.dsp.window.tag({ window = window, tag = prefix .. (tag or transition_tag) }))
end

local function clear_restore(address, window)
    local hold = held_windows[address]
    if not hold then return end
    held_windows[address] = nil
    hold.timer:set_enabled(false)
    window = window or hl.get_window("address:" .. address)
    if window then mark_transition(window, "-", hold.tag) end
end

local function hold_restore(address, tag, timeout, callback)
    local hold = { tag = tag }
    hold.timer = hl.timer(function()
        if held_windows[address] == hold then callback(address) end
    end, { timeout = timeout, type = "oneshot" })
    held_windows[address] = hold
end

function M.finish_restore_animation(address)
    local hold = held_windows[address]
    if not hold or hold.tag ~= transition_tag then return end
    local window = hl.get_window("address:" .. address)
    -- Keep compositor animations suppressed through the frame that unhides
    -- the real window, or Hyprland can animate its opacity from zero again.
    if window then mark_transition(window, "+", unhide_tag) end
    clear_restore(address, window)
    if window then hold_restore(address, unhide_tag, 65, clear_restore) end
end

hl.on("config.unload", function()
    for address in pairs(held_windows) do clear_restore(address) end
end)
hl.on("window.close", function(window)
    x11_restore[window.address] = nil
    clear_restore(window.address, window)
end)

function M.minimize(address, animate)
    local window = address_of(address) and hl.get_window("address:" .. address)
    if not minimizable(window) then return false end
    local stage_floated = stage.tiled_before_stage and stage.tiled_before_stage(window)
    clear_restore(address, window)
    local move = hl.dsp.window.move({ window = window, workspace = minimized, follow = false })
    if animate then mark_transition(window, "+") end
    local ok, result = pcall(hl.dispatch, move)
    if animate then mark_transition(window, "-") end
    if not ok then error(result, 0) end
    if not window.workspace or window.workspace.name ~= minimized then return false end
    -- Stage transferred ownership on the move. Treat its temporary float the
    -- same as a window floated by the desktop mode when restoring to Tiling.
    if stage_floated then
        hl.dispatch(hl.dsp.window.tag({ window = window, tag = "+" .. window_tag }))
    end
    return true
end

function M.restore_minimized(address, output, duration)
    local window = address_of(address) and hl.get_window("address:" .. address)
    if not window or not window.mapped or not window.workspace or window.workspace.name ~= minimized then return false end
    local monitor = output and output ~= "" and hl.get_monitor(output) or hl.get_active_monitor()
    local id = desktop_id(monitor and monitor.active_workspace)
    if not id then return false end
    local animate = type(duration) == "number" and duration > 0
    if animate then
        clear_restore(address, window)
        hold_restore(address, transition_tag, math.min(2500, math.ceil(duration + 450)), M.finish_restore_animation)
        mark_transition(window, "+")
    end
    hl.dispatch(hl.dsp.window.move({ window = window, workspace = id, follow = false }))
    if not window.workspace or window.workspace.id ~= id then
        clear_restore(address, window)
        return false
    end
    local active = hl.get_active_window()
    if not active or active.address ~= address then hl.dispatch(hl.dsp.focus({ window = window })) end
    if animate then
        local geometry = window_geometry(window)
        if geometry then
            hl.dispatch(hl.dsp.event("lucid-dock-restored:" .. geometry))
        else
            M.finish_restore_animation(address)
        end
    end
    return true
end

function M.select(mode)
    if mode ~= "tiling" and mode ~= "floating" and mode ~= "stage" then return false end
    local monitor = hl.get_active_monitor()
    local workspace = monitor and monitor.active_workspace
    local id = desktop_id(workspace)
    if not id then return false end
    if mode == "stage" then
        if not stage.enter(workspace, floating_desktops[id] and "floating" or "tiling") then
            hl.notification.create({ text = "Stage is unavailable. Enable Stage Manager in Settings > Windows.", timeout = 3000 })
            return false
        end
        if monitor.name:match("^[%w_.-]+$") then
            local number = require("modules.desktop_workspaces").display_number(monitor, id)
            hl.dispatch(hl.dsp.exec_cmd(("qs ipc call -- osd desktopMode %s %d stage"):format(monitor.name, number)))
        end
        return true
    end
    if not save_mode(id, mode == "floating") then
        hl.notification.create({ text = "Could not save the desktop mode.", timeout = 2300 })
        return false
    end
    if not stage.leave(workspace, mode) then return false end
    for _, window in ipairs(workspace:get_windows()) do
        if eligible(window) then set_mode(window, id, true) end
    end
    if monitor.name:match("^[%w_.-]+$") then
        local number = require("modules.desktop_workspaces").display_number(monitor, id)
        hl.dispatch(hl.dsp.exec_cmd(("qs ipc call -- osd desktopMode %s %d %s"):format(monitor.name, number, mode)))
    end
    return true
end

function M.toggle()
    local monitor = hl.get_active_monitor()
    local workspace = monitor and monitor.active_workspace
    local id = desktop_id(workspace)
    if not id then return end

    if stage.is_active(id) then return M.select(floating_desktops[id] and "tiling" or "floating") end

    local windows = {}
    local has_tiled, has_floating = false, false
    for _, window in ipairs(workspace:get_windows()) do
        if eligible(window) then
            windows[#windows + 1] = window
            if window.floating then has_floating = true else has_tiled = true end
        end
    end
    -- App rules can leave every window opposite to the saved desktop mode.
    local floating = not floating_desktops[id]
    if has_tiled ~= has_floating then floating = has_tiled end
    if not save_mode(id, floating) then
        hl.notification.create({ text = "Could not save the desktop mode.", timeout = 2300 })
        return
    end
    for _, window in ipairs(windows) do set_mode(window, id, true) end

    if monitor.name:match("^[%w_.-]+$") then
        local mode = floating and "floating" or "tiling"
        local number = require("modules.desktop_workspaces").display_number(monitor, id)
        hl.dispatch(hl.dsp.exec_cmd(("qs ipc call -- osd desktopMode %s %d %s"):format(monitor.name, number, mode)))
    end
end

-- Use the destination selected by Hyprland and any app-specific rules.
-- Handle the open event synchronously, before yielding to another frame.
hl.on("window.open", function(window) apply_mode(window, window.workspace) end)
hl.on("window.move_to_workspace", apply_mode)
hl.on("window.fullscreen", function(window) apply_mode(window, window.workspace) end)
hl.on("window.pin", function(window) apply_mode(window, window.workspace) end)

return M
