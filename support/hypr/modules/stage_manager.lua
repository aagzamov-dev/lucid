-- Stage owns parked windows. Persist their origins before moving any window.
local M = {}
local json = require("modules.json")
local home = os.getenv("HOME") or ""
local runtime = os.getenv("XDG_RUNTIME_DIR") or ""
local signature = os.getenv("HYPRLAND_INSTANCE_SIGNATURE") or ""
local available = runtime:sub(1, 1) == "/" and signature:match("^[%w_.-]+$") ~= nil
local journal_path = runtime .. "/lucid-stage-" .. signature .. "-journal.json"
local state_path = runtime .. "/lucid-stage-" .. signature .. "-state.json"
local prefs_path = home .. "/.config/quickshell/lucidprefs/prefs.json"
local prefix = "special:lucid-stage-"
local tag_prefix = "lucid-stage-origin-"
local desktops, busy, lease, watchdog = {}, false, 0, nil
local last_error = ""
local heartbeat_seen = false
local last_heartbeat = 0
local published = ""

local function read(path)
    local file = io.open(path, "r")
    if not file then return nil end
    local text = file:read("*a")
    file:close()
    local ok, data = pcall(json.decode, text)
    return ok and type(data) == "table" and data or nil
end

local function write(path, data)
    if not available then return false end
    local ok, text = pcall(json.encode, data)
    if not ok then return false end
    local file = io.open(path .. ".tmp", "w")
    if not file then return false end
    local written = file:write(text, "\n")
    local closed = file:close()
    if not (written and closed and os.rename(path .. ".tmp", path)) then
        os.remove(path .. ".tmp")
        return false
    end
    return true
end

local function preferences()
    return read(prefs_path) or {}
end

function M.is_parking(name)
    return type(name) == "string" and name:match("^special:lucid%-stage%-%d+$") ~= nil
end

function M.is_active(id)
    return desktops[tonumber(id)] ~= nil
end

local function point(value, fallback)
    value = type(value) == "table" and value or {}
    return { tonumber(value[1] or value.x) or fallback[1], tonumber(value[2] or value.y) or fallback[2] }
end

local function windows()
    return hl.get_windows() or {}
end

local function identity(window)
    return tostring(window.stable_id or window.address) .. ":" .. tostring(window.pid or 0)
end

local function find(entry)
    for _, window in ipairs(windows()) do
        if window.address == entry.address and identity(window) == entry.identity and window.mapped then return window end
    end
end

local function owned(window, id)
    return window.workspace and (window.workspace.id == id or window.workspace.name == prefix .. id)
end

local function member(window)
    if not window then return nil end
    for _, desktop in pairs(desktops) do
        for _, entry in ipairs(desktop.windows) do
            if entry.address == window.address and find(entry) == window and owned(window, desktop.id) then return desktop, entry end
        end
    end
end

function M.manages(window)
    return member(window) ~= nil
end

function M.tiled_before_stage(window)
    local _, entry = member(window)
    return entry ~= nil and not entry.floating
end

local function dispatch(name, args)
    local result = hl.dispatch(hl.dsp.window[name](args))
    if type(result) == "table" and result.ok == false then error(result.error or ("Stage " .. name .. " failed")) end
end

local function persist()
    local rows = {}
    for _, desktop in pairs(desktops) do rows[#rows + 1] = desktop end
    return write(journal_path, { version = 1, signature = signature, desktops = rows })
end

local function usable_area(monitor)
    local scale = tonumber(monitor.scale) or 1
    if scale <= 0 then scale = 1 end
    local reserved = type(monitor.reserved) == "table" and monitor.reserved or {}
    local left = tonumber(reserved.left or reserved[1]) or 0
    local top = tonumber(reserved.top or reserved[2]) or 0
    local right = tonumber(reserved.right or reserved[3]) or 0
    local bottom = tonumber(reserved.bottom or reserved[4]) or 0
    -- Lua exposes physical monitor dimensions, logical window geometry and
    -- logical reserved space. Round the scaled resolution before centering.
    local width = math.floor((tonumber(monitor.width) or 1280) / scale + 0.5)
    local height = math.floor((tonumber(monitor.height) or 720) / scale + 0.5)
    return { x = math.floor((monitor.x or 0) + left + 0.5), y = math.floor((monitor.y or 0) + top + 0.5),
        width = math.max(1, math.floor(width - left - right)), height = math.max(1, math.floor(height - top - bottom)) }
end

local function placement(entry, desktop)
    local monitor = hl.get_monitor(desktop.monitor)
    if not monitor then return nil end
    local area = usable_area(monitor)
    if entry.maximized then return { at = {area.x, area.y}, size = {area.width, area.height} } end
    local preferred = entry.stageSize or entry.size
    local width = math.max(1, math.floor(math.min(preferred[1], entry.stageAt and area.width or area.width * 0.75)))
    local height = math.max(1, math.floor(math.min(preferred[2], entry.stageAt and area.height or area.height * 0.80)))
    local x, y = area.x + math.floor((area.width - width) / 2), area.y + math.floor((area.height - height) / 2)
    if entry.stageAt then
        x = math.max(area.x, math.min(math.floor(entry.stageAt[1]), area.x + area.width - width))
        y = math.max(area.y, math.min(math.floor(entry.stageAt[2]), area.y + area.height - height))
    end
    return { at = {x, y}, size = {width, height} }
end

local function publish()
    local rows = {}
    for _, desktop in pairs(desktops) do
        local row = { id = desktop.id, monitor = desktop.monitor, active = desktop.active or "", showDesktop = desktop.showDesktop or false, fullscreen = false, windows = {} }
        for _, entry in ipairs(desktop.windows) do
            local window = find(entry)
            if window then
                row.windows[#row.windows + 1] = { address = entry.address, class = window.class or "", title = window.title or "", pid = window.pid or 0, active = entry.address == desktop.active, maximized = entry.maximized == true, at = point(window.at, entry.at), size = point(window.size, entry.size), parent = entry.parent or "" }
                if entry.address == desktop.active then row.fullscreen = (window.fullscreen or 0) ~= 0 end
            end
        end
        rows[#rows + 1] = row
    end
    local state = { version = 1, enabled = available and preferences().stageEnabled == true, desktops = rows, error = last_error }
    local encoded = json.encode(state)
    if encoded == published then return true end
    if write(state_path, state) then published = encoded; return true end
    last_error = "Could not publish Stage state. Windows were restored."
    return false
end

local function focused(desktop)
    local monitor = hl.get_active_monitor()
    return monitor and monitor.name == desktop.monitor and monitor.active_workspace
        and monitor.active_workspace.id == desktop.id
end

local function surviving_monitor(desktop, window)
    local original = hl.get_monitor(desktop.monitor)
    if original and original.enabled ~= false then return original end
    local current = window and window.monitor
    if current and current.enabled ~= false and hl.get_monitor(current.name) then return current end
    local active = hl.get_active_monitor()
    if active and active.enabled ~= false and hl.get_monitor(active.name) then return active end
    for _, monitor in ipairs(hl.get_monitors and hl.get_monitors() or {}) do
        if monitor.enabled ~= false and not monitor.is_mirror then return monitor end
    end
end

local function restore_entry(entry, desktop, mode)
    local window = find(entry)
    if not window then return true end
    -- A user moving a window elsewhere has taken ownership of its placement.
    if not owned(window, desktop.id) then
        dispatch("tag", { window = window, tag = "-" .. tag_prefix .. desktop.id })
        return true
    end
    if window.fullscreen == 1 or window.fullscreen_client == 1 then
        dispatch("fullscreen_state", { window = window, internal = 0, client = 0, action = "set" })
    end
    local destination = surviving_monitor(desktop, window)
    local origin_monitor = hl.get_monitor(desktop.monitor)
    if destination and (not origin_monitor or origin_monitor.enabled == false) then
        local result = hl.dispatch(hl.dsp.workspace.move({ workspace = desktop.id, monitor = destination.name }))
        if type(result) == "table" and result.ok == false then return false end
    end
    if window.workspace.name == prefix .. desktop.id then
        dispatch("move", { window = window, workspace = desktop.id, follow = false })
        if not window.workspace or window.workspace.id ~= desktop.id then return false end
    end
    if (window.fullscreen or 0) == 0 then
        local floating = mode == "floating" or (mode ~= "tiling" and entry.floating)
        dispatch("float", { window = window, action = floating and "enable" or "disable" })
        if floating then
            local at, size = entry.at, entry.size
            local monitor = destination or window.monitor or (window.workspace and window.workspace.monitor)
            if monitor and monitor.name ~= desktop.monitor then
                local scale = tonumber(monitor.scale) or 1
                local width, height = (monitor.width or 1280) / scale, (monitor.height or 720) / scale
                size = { math.min(size[1], width - 32), math.min(size[2], height - 32) }
                at = { math.max(monitor.x or 0, math.min(at[1], (monitor.x or 0) + width - size[1])), math.max(monitor.y or 0, math.min(at[2], (monitor.y or 0) + height - size[2])) }
            end
            dispatch("resize", { window = window, x = size[1], y = size[2], relative = false })
            dispatch("move", { window = window, x = at[1], y = at[2], relative = false })
        end
    end
    dispatch("tag", { window = window, tag = "-" .. tag_prefix .. desktop.id })
    return true
end

local function recover_all()
    -- Recover orphan parking windows even when the journal is missing/corrupt.
    for _, window in ipairs(windows()) do
        local origin = window.workspace and tonumber((window.workspace.name or ""):match("^special:lucid%-stage%-(%d+)$"))
        if origin then
            local desktop = desktops[origin]
            if not desktop then
                desktop = { id = origin, monitor = window.monitor and window.monitor.name or "", windows = {}, active = "" }
                desktops[origin] = desktop
            end
            local known = false
            local current = {}
            for _, entry in ipairs(desktop.windows) do
                if entry.address ~= window.address then current[#current + 1] = entry
                elseif entry.identity == identity(window) then known = true; current[#current + 1] = entry end
            end
            desktop.windows = current
            if not known then
                desktop.windows[#desktop.windows + 1] = { address = window.address, identity = identity(window), at = point(window.at, {0, 0}), size = point(window.size, {800, 600}), floating = true }
            end
        end
    end
    local remaining = {}
    for id, desktop in pairs(desktops) do
        local pending = {}
        for _, entry in ipairs(desktop.windows) do
            local ok, restored = pcall(restore_entry, entry, desktop)
            if not ok or not restored then pending[#pending + 1] = entry end
        end
        if #pending > 0 then
            desktop.windows = pending
            remaining[id] = desktop
        end
    end
    desktops = remaining
    -- Success means no mapped window remains in Stage parking, including a
    -- window that reused an address belonging to an obsolete journal entry.
    for _, window in ipairs(windows()) do
        local origin = window.workspace and tonumber((window.workspace.name or ""):match("^special:lucid%-stage%-(%d+)$"))
        if window.mapped and origin then
            local desktop = desktops[origin] or { id = origin, monitor = window.monitor and window.monitor.name or "", windows = {}, active = "" }
            desktops[origin] = desktop
            local known = false
            for _, entry in ipairs(desktop.windows) do if entry.address == window.address and entry.identity == identity(window) then known = true end end
            if not known then desktop.windows[#desktop.windows + 1] = { address = window.address, identity = identity(window), at = point(window.at, {0, 0}), size = point(window.size, {800, 600}), floating = true } end
        end
    end
    if next(desktops) then
        last_error = "Stage recovery is incomplete. See STAGE-RECOVERY.md for recovery commands."
        persist()
    else
        os.remove(journal_path)
        last_error = ""
    end
    publish()
    return next(desktops) == nil
end

local function without_warp(action)
    local previous = hl.get_config("cursor.no_warps")
    if type(previous) ~= "boolean" then error("Could not read the cursor warp setting.") end
    local ok, result = pcall(function()
        if not previous then hl.config({ ["cursor.no_warps"] = true }) end
        return action()
    end)
    -- Restoration also runs if the dispatcher or enabling the temporary
    -- setting throws. The scope includes implicit refocus during parking.
    local restored, restore_error = true, nil
    if not previous then restored, restore_error = pcall(hl.config, { ["cursor.no_warps"] = previous }) end
    if not restored then error("Could not restore the cursor warp setting: " .. tostring(restore_error)) end
    if not ok then error(result, 0) end
    return result
end

local function guarded(action, preserve_pointer)
    if preserve_pointer then
        local ok, result = pcall(without_warp, function() return guarded(action, false) end)
        if not ok then last_error = tostring(result); publish(); return false end
        return result
    end
    if busy then return false end
    busy = true
    local ok, result = pcall(action)
    if not ok then
        local reason = tostring(result)
        pcall(recover_all)
        last_error = reason
        publish()
    end
    busy = false
    return ok and result ~= false
end

function M.recover()
    return guarded(recover_all)
end

local function eligible(window)
    if not window.mapped or window.hidden or window.pinned then return false end
    if window.accepts_input == false then
        local workspace = window.workspace
        local covered = workspace and (workspace.has_fullscreen == true or (workspace.fullscreen_mode or 0) ~= 0 or workspace.fullscreen_window ~= nil)
        if not covered then return false end
    end
    if window.group then return false end -- Existing Hyprland groups retain their own management.
    local class, title = window.class or "", window.title or ""
    if class == "" or (window.xwayland and title == "") then return false end
    return class ~= "zenity" and class ~= "kdialog" and class ~= "org.kde.kdialog"
        and not class:match("^xdg%-desktop%-portal")
        and not (class == "lucid.lumen" and title:match(" — Lumen$"))
end

local function snapshot(window)
    return { address = window.address, identity = identity(window), at = point(window.at, { 0, 0 }), size = point(window.size, { 800, 600 }), floating = window.floating == true }
end

local function windowed(window)
    if (window.fullscreen or 0) ~= 0 or (window.fullscreen_client or 0) ~= 0 then
        dispatch("fullscreen_state", { window = window, internal = 0, client = 0, action = "set" })
    end
end

local function remember_size(entry, desktop)
    local window = find(entry)
    if not window then return end
    -- Only the visible active window can provide a user-chosen size. Parked
    -- windows and tiled/fullscreen reflow must never replace that preference.
    if entry.presented and not entry.maximized and desktop.active == entry.address and not desktop.showDesktop and window.workspace
        and window.workspace.id == desktop.id and window.floating
        and (window.fullscreen or 0) == 0 and (window.fullscreen_client or 0) == 0 then
        entry.stageSize = point(window.size, entry.stageSize or entry.size)
        if entry.presented then entry.stageAt = point(window.at, entry.stageAt or entry.at) end
    end
end

local function park(entry, desktop)
    local window = find(entry)
    if not window then return end
    remember_size(entry, desktop)
    windowed(window)
    dispatch("float", { window = window, action = "enable" })
    dispatch("tag", { window = window, tag = "+" .. tag_prefix .. desktop.id })
    dispatch("move", { window = window, workspace = prefix .. desktop.id, follow = false })
    if not window.workspace or window.workspace.name ~= prefix .. desktop.id then error("Could not park Stage window.") end
end

local function show(entry, desktop, preserve_native_maximize)
    local window = find(entry)
    if not window then return end
    -- Selecting the already presented window keeps its native maximize.
    if preserve_native_maximize and entry.presented and window.workspace
        and window.workspace.id == desktop.id and window.fullscreen == 1 then
        return
    end
    local target = placement(entry, desktop)
    if not target then error("Stage monitor is unavailable.") end
    windowed(window)
    -- Float before restoring its workspace so a lone tiled window cannot
    -- briefly occupy the whole display during the handoff.
    dispatch("float", { window = window, action = "enable" })
    if not window.workspace or window.workspace.id ~= desktop.id then
        dispatch("move", { window = window, workspace = desktop.id, follow = false })
    end
    if not window.workspace or window.workspace.id ~= desktop.id then error("Could not restore Stage window.") end
    dispatch("resize", { window = window, x = target.size[1], y = target.size[2], relative = false })
    dispatch("move", { window = window, x = target.at[1], y = target.at[2], relative = false })
    entry.presented = true
end

local function choose(desktop, address, focus)
    local target
    for _, entry in ipairs(desktop.windows) do
        if entry.address == address and find(entry) then target = entry end
    end
    if not target then return false end
    for _, entry in ipairs(desktop.windows) do remember_size(entry, desktop) end
    if target.parent then address = target.parent end
    for _, entry in ipairs(desktop.windows) do
        local active = entry.address == address or entry.parent == address
        if active then show(entry, desktop, true) else park(entry, desktop) end
    end
    desktop.active, desktop.showDesktop = address, false
    local ordered = {}
    for _, entry in ipairs(desktop.windows) do if entry.address == address then ordered[#ordered + 1] = entry end end
    for _, entry in ipairs(desktop.windows) do if entry.address ~= address then ordered[#ordered + 1] = entry end end
    desktop.windows = ordered
    if not persist() then error("Could not update Stage recovery journal.") end
    local window = find(target)
    if window and focus ~= false then
        local result = hl.dispatch(hl.dsp.focus({ window = window }))
        if type(result) == "table" and result.ok == false then error(result.error or "Stage focus failed.") end
    end
    if not publish() then error("Could not publish Stage transition.") end
    return true
end

function M.activate(address)
    if type(address) ~= "string" then return false end
    return guarded(function()
        for _, desktop in pairs(desktops) do
            for _, entry in ipairs(desktop.windows) do
                if entry.address == address then return choose(desktop, address) end
            end
        end
        return false
    end, true)
end

function M.is_maximized(window)
    local _, entry = member(window)
    return entry ~= nil and entry.maximized == true
end

function M.toggle_maximize(window)
    window = window or hl.get_active_window()
    local desktop, entry = member(window)
    if not desktop then return false end
    return guarded(function()
        -- Restore native title-bar maximize before taking a geometry snapshot.
        if window.fullscreen == 1 and not entry.maximized then
            windowed(window)
            publish()
            return true
        end
        if not entry.maximized then
            entry.restoreGeometry = { at = point(window.at, entry.at), size = point(window.size, entry.stageSize or entry.size) }
            entry.maximized = true
        else
            local previous = entry.restoreGeometry
            entry.maximized = false
            if previous then entry.stageAt, entry.stageSize = previous.at, previous.size end
            entry.restoreGeometry = nil
        end
        if not persist() then error("Could not save Stage maximize restoration state.") end
        show(entry, desktop)
        persist()
        publish()
        return true
    end, true)
end

function M.desktop(id)
    return guarded(function()
        local desktop = desktops[tonumber(id)]
        if not desktop then return false end
        if desktop.showDesktop then return choose(desktop, desktop.active) end
        for _, entry in ipairs(desktop.windows) do park(entry, desktop) end
        desktop.showDesktop = true
        persist()
        publish()
        return true
    end, true)
end

local function ensure_watchdog()
    if watchdog then return end
    watchdog = hl.timer(function()
        lease = lease + 1
        if lease > 5 or preferences().stageEnabled ~= true then
            M.recover()
        else
            guarded(function()
                for _, desktop in pairs(desktops) do
                    if not hl.get_monitor(desktop.monitor) then return recover_all() end
                end
                publish()
            end)
        end
        if not next(desktops) and watchdog then watchdog:set_enabled(false); watchdog = nil end
    end, { timeout = 1000, type = "repeat" })
end

function M.heartbeat()
    heartbeat_seen = true
    last_heartbeat = os.time()
    lease = 0
    M.configure()
end

function M.configure()
    if preferences().stageEnabled ~= true and next(desktops) then return M.recover() end
    if not publish() and next(desktops) then return M.recover() end
    return true
end

function M.status()
    return { enabled = available and preferences().stageEnabled == true,
        uiReady = heartbeat_seen and os.time() - last_heartbeat <= 3,
        heartbeatAge = heartbeat_seen and math.max(0, os.time() - last_heartbeat) or -1,
        activeDesktops = next(desktops) ~= nil, error = last_error }
end

function M.enter(workspace, previous_mode, options)
    return guarded(function()
        local id = workspace and workspace.id
        if not id or id <= 0 or workspace.special then return false end
        if desktops[id] then return last_error == "" end
        if not available or preferences().stageEnabled ~= true or not heartbeat_seen or os.time() - last_heartbeat > 3 or lease > 3 then
            last_error = not available and "Stage session environment is unavailable."
                or preferences().stageEnabled ~= true and "Stage Manager is disabled."
                or "Stage shell heartbeat is unavailable."
            publish()
            return false
        end
        local monitor = workspace.monitor or hl.get_active_monitor()
        if not monitor then return false end
        local desktop = { id = id, monitor = monitor.name, previousMode = previous_mode, windows = {}, active = "", showDesktop = false }
        options = type(options) == "table" and options or {}
        local focused = hl.get_active_window()
        for _, window in ipairs(workspace:get_windows()) do
            if eligible(window) then
                local entry = snapshot(window)
                local saved = type(options.layout) == "table" and options.layout[window.address]
                if type(saved) == "table" and saved.identity == entry.identity then
                    local size = point(saved.size, entry.size)
                    if size[1] > 0 and size[2] > 0 then
                        entry.stageSize, entry.stageAt = size, point(saved.at, entry.at)
                        entry.maximized = saved.maximized == true
                        if entry.maximized and type(saved.restoreGeometry) == "table" then
                            entry.restoreGeometry = { at = point(saved.restoreGeometry.at, entry.at), size = point(saved.restoreGeometry.size, entry.size) }
                        end
                    end
                end
                desktop.windows[#desktop.windows + 1] = entry
                if window.address == options.active or (not options.active and focused == window) then desktop.active = window.address end
            end
        end
        if type(options.order) == "table" then
            local ordered, used = {}, {}
            for _, address in ipairs(options.order) do
                for _, entry in ipairs(desktop.windows) do
                    if entry.address == address and not used[address] then ordered[#ordered + 1] = entry; used[address] = true end
                end
            end
            for _, entry in ipairs(desktop.windows) do if not used[entry.address] then ordered[#ordered + 1] = entry end end
            desktop.windows = ordered
        end
        desktops[id] = desktop
        if desktop.active == "" and desktop.windows[1] then desktop.active = desktop.windows[1].address end
        if not persist() then desktops[id] = nil; last_error = "Could not save Stage recovery journal."; publish(); return false end
        last_error = ""
        ensure_watchdog()
        if options.showDesktop == true then
            for _, entry in ipairs(desktop.windows) do park(entry, desktop) end
            desktop.showDesktop = true
            persist()
            publish()
            return true
        end
        if desktop.active ~= "" then return choose(desktop, desktop.active, options.focus ~= false) end
        publish()
        return true
    end, true)
end

function M.leave(workspace, mode)
    local id = type(workspace) == "number" and workspace or (workspace and workspace.id)
    return guarded(function()
        local desktop = desktops[id]
        if not desktop then return true end
        for _, entry in ipairs(desktop.windows) do
            if not restore_entry(entry, desktop, mode) then error("Could not restore Stage window.") end
        end
        desktops[id] = nil
        if next(desktops) then persist() else os.remove(journal_path) end
        publish()
        return true
    end)
end

-- Recover from a prior shell/config failure before accepting Stage commands.
local saved = read(journal_path)
if saved and saved.version == 1 and saved.signature == signature and type(saved.desktops) == "table" then
    for _, desktop in ipairs(saved.desktops) do
        if type(desktop) == "table" and math.type(desktop.id) == "integer" and desktop.id > 0 and type(desktop.monitor) == "string" and type(desktop.windows) == "table" then
            local valid = {}
            for _, entry in ipairs(desktop.windows) do
                if type(entry) == "table" and type(entry.address) == "string" and type(entry.identity) == "string"
                    and type(entry.at) == "table" and type(entry.size) == "table"
                    and type(entry.at[1]) == "number" and type(entry.at[2]) == "number"
                    and type(entry.size[1]) == "number" and type(entry.size[2]) == "number" then valid[#valid + 1] = entry end
            end
            desktop.windows = valid
            desktops[desktop.id] = desktop
        end
    end
end
if available then M.recover() end
publish()

hl.on("config.unload", M.recover)
hl.on("monitor.removed", function() if next(desktops) then M.recover() end end)
hl.on("window.active", function(window)
    if busy or not window then return end
    for _, desktop in pairs(desktops) do
        for _, entry in ipairs(desktop.windows) do
            if entry.address == window.address and desktop.active ~= entry.address then M.activate(entry.address); return end
        end
    end
end)
local function adopt(window, desktop)
    if not desktop or not eligible(window) then return false end
    for _, entry in ipairs(desktop.windows) do if entry.address == window.address then return false end end
    local entry = snapshot(window)
    -- Keep ambiguous windows independently accessible. Parent relationships
    -- are not exposed by the installed compositor API.
    desktop.windows[#desktop.windows + 1] = entry
    if not persist() then desktop.windows[#desktop.windows] = nil; error("Could not save new Stage window.") end
    return choose(desktop, entry.address, focused(desktop))
end
hl.on("window.open", function(window)
    if busy or not window.workspace then return end
    local desktop = desktops[window.workspace.id]
    if not desktop or not eligible(window) then return end
    guarded(function()
        return adopt(window, desktop)
    end)
end)
hl.on("window.close", function(window)
    if busy or not next(desktops) then return end
    guarded(function()
        for _, desktop in pairs(desktops) do
            local remaining = {}
            for _, entry in ipairs(desktop.windows) do if entry.address ~= window.address and find(entry) then remaining[#remaining + 1] = entry end end
            desktop.windows = remaining
            if desktop.active == window.address then
                if remaining[1] then choose(desktop, remaining[1].address, focused(desktop)) else desktop.active = "" end
            end
        end
        persist()
        publish()
    end)
end)
hl.on("window.move_to_workspace", function(window)
    if busy or not next(desktops) then return end
    guarded(function()
        for _, desktop in pairs(desktops) do
            local remaining = {}
            for _, entry in ipairs(desktop.windows) do
                if entry.address ~= window.address or owned(window, desktop.id) then remaining[#remaining + 1] = entry
                else dispatch("tag", { window = window, tag = "-" .. tag_prefix .. desktop.id }) end
            end
            desktop.windows = remaining
            if desktop.active == window.address and not owned(window, desktop.id) then
                if remaining[1] then choose(desktop, remaining[1].address, focused(desktop)) else desktop.active = "" end
            end
        end
        local destination = window.workspace and desktops[window.workspace.id]
        if destination then adopt(window, destination) end
        persist()
        publish()
    end)
end)
hl.on("workspace.move_to_monitor", function(workspace)
    if not busy and workspace and desktops[workspace.id] then M.leave(workspace.id) end
end)
hl.on("window.fullscreen", function(window)
    if busy or not window then return end
    for _, desktop in pairs(desktops) do
        for _, entry in ipairs(desktop.windows) do
            if entry.address == window.address and find(entry) == window and owned(window, desktop.id) then
                guarded(function()
                    if window.workspace.id ~= desktop.id then
                        windowed(window)
                    elseif (window.fullscreen or 0) >= 2 or (window.fullscreen_client or 0) >= 2 then
                        show(entry, desktop)
                    else
                        -- Hyprland owns native maximize and the geometry it
                        -- restores. Stage only records the windowed result.
                        remember_size(entry, desktop)
                    end
                    persist()
                    publish()
                end)
                return
            end
        end
    end
end)
hl.on("window.update_state", function(window, changes)
    if busy or not window or window.floating or not changes or changes.float == nil then return end
    local desktop, entry = member(window)
    if not desktop then return end
    guarded(function()
        if desktop.active == entry.address and window.workspace.id == desktop.id then
            show(entry, desktop)
        else
            windowed(window)
            dispatch("float", { window = window, action = "enable" })
        end
        publish()
    end, true)
end)
hl.on("window.pin", function(window)
    if busy or not window.pinned then return end
    for _, desktop in pairs(desktops) do
        for _, entry in ipairs(desktop.windows) do
            if entry.address == window.address then M.leave(desktop.id); return end
        end
    end
end)
return M
