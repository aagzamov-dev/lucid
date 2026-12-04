local M = {}
local first = { ["DP-4"] = 1, ["HDMI-A-2"] = 11 }
local order = {}

function M.set_order(output, ids)
    local start = first[output]
    if not start or type(ids) ~= "table" or #ids == 0 then return end
    local seen = {}
    for _, id in ipairs(ids) do
        if math.type(id) ~= "integer" or id < start or id >= start + 10 or seen[id] then return end
        seen[id] = true
    end
    order[output] = ids
end

do
    local path = os.getenv("HOME") .. "/.config/quickshell/lucidprefs/prefs.json"
    local file = io.open(path, "r")
    if file then
        local contents = file:read("*a")
        file:close()
        local ok, settings = pcall(function()
            local json = require("modules.json")
            return json.decode(json.decode(contents).desktopOrder or "{}")
        end)
        if ok and type(settings) == "table" then
            for output, ids in pairs(settings) do M.set_order(output, ids) end
        end
    end
end

local function desktops(monitor)
    local start = first[monitor.name]
    if not start then return {} end
    local ids = {}
    local present = {}
    local function append(id)
        if not present[id] then
            ids[#ids + 1] = id
            present[id] = true
        end
    end
    for _, id in ipairs(order[monitor.name] or {start, start + 1, start + 2, start + 3}) do append(id) end
    local active = monitor.active_workspace
    for id = start, start + 9 do
        local workspace = hl.get_workspace(id)
        if (active and active.id == id) or (workspace and workspace.monitor == monitor and workspace.windows > 0) then
            append(id)
        end
    end
    table.sort(ids)
    return ids, present
end

function M.number(number)
    local monitor = hl.get_active_monitor()
    local start = monitor and first[monitor.name]
    if not start then return number end
    local ids, present = desktops(monitor)
    if ids[number] then return ids[number] end
    local ordinal = #ids
    for id = start, start + 9 do
        if not present[id] then
            ordinal = ordinal + 1
            if ordinal == number then return id end
        end
    end
    return start
end

function M.step(output, direction)
    local monitor = hl.get_monitor(output)
    if not monitor or not monitor.enabled or monitor.is_mirror or not monitor.active_workspace then return end
    local ids = desktops(monitor)
    local current = monitor.active_workspace.id
    local destination = ids[1]
    for index, id in ipairs(ids) do
        if id == current then
            destination = ids[index + direction]
            break
        end
    end
    if destination and destination ~= current then monitor:set_workspace(destination) end
end

function M.step_active(direction)
    local monitor = hl.get_active_monitor()
    if monitor then M.step(monitor.name, direction) end
end

local function visible_windows(monitor)
    local workspace = monitor.active_special_workspace or monitor.active_workspace
    local windows = {}
    for _, window in ipairs(hl.get_windows()) do
        if window.mapped and not window.hidden and window.accepts_input and window.monitor == monitor
            and (window.workspace == workspace or window.pinned) then
            windows[#windows + 1] = window
        end
    end
    table.sort(windows, function(a, b)
        local pa, pb = a.at, b.at
        if pa.x ~= pb.x then return pa.x < pb.x end
        if pa.y ~= pb.y then return pa.y < pb.y end
        return a.stable_id < b.stable_id
    end)
    return windows
end

function M.focus_other_monitor()
    local active = hl.get_active_monitor()
    if not active then return end

    local target_output = active.name == "DP-4" and "HDMI-A-2" or "DP-4"
    local target = hl.get_monitor(target_output)
    if not target or not target.enabled or target.is_mirror then return end

    local window = visible_windows(target)[1]
    if window then
        hl.dispatch(hl.dsp.focus({ window = window }))
    else
        hl.dispatch(hl.dsp.focus({ monitor = target.name }))
    end
end

function M.focus_next_window()
    local monitor = hl.get_active_monitor()
    if not monitor then return end

    local windows = visible_windows(monitor)
    local active = hl.get_active_window()
    local target = windows[1]
    for i, window in ipairs(windows) do
        if window == active then
            target = windows[i + 1] or windows[1]
            break
        end
    end
    if target and target ~= active then hl.dispatch(hl.dsp.focus({ window = target })) end
end

function M.activate_on(output, id)
    local monitor = hl.get_monitor(output)
    if not monitor or not monitor.enabled or monitor.is_mirror or math.type(id) ~= "integer" or id < 1 then return false end
    local workspace = hl.get_workspace(id)
    if workspace and workspace.monitor and workspace.monitor.name ~= output then return false end

    hl.dispatch(hl.dsp.focus({monitor = output}))
    local special = monitor.active_special_workspace
    if special then
        local name = special.name:gsub("^special:", "")
        hl.dispatch(hl.dsp.workspace.toggle_special(name))
    end
    if not monitor.active_workspace or monitor.active_workspace.id ~= id then
        monitor:set_workspace(id)
    end
    return true
end

function M.open_at_cursor(surface, open_only, mode)
    if surface ~= "launcher" and surface ~= "workspaces" and surface ~= "moji" and surface ~= "desktoppicker" then return end
    if mode ~= nil and (surface ~= "launcher" or not ({
        clipboard = true, wallpaper = true, live = true, theme = true, commands = true, emoji = true
    })[mode]) then return end
    local monitor = hl.get_monitor_at_cursor() or hl.get_active_monitor()
    if monitor and monitor.name:match("^[%w_.-]+$") then
        local method = mode and "showOn" or (open_only and surface == "workspaces" and "openOn" or "toggleOn")
        local args = monitor.name .. (mode and (" " .. mode) or "")
        hl.dispatch(hl.dsp.exec_cmd("qs ipc call -- " .. surface .. " " .. method .. " " .. args))
    end
end

function M.leave_empty(output, current, next_workspace)
    local monitor = hl.get_monitor(output)
    local start = first[output]
    if not monitor or not start or current == next_workspace or current < start
        or current >= start + 10 or next_workspace < start or next_workspace >= start + 10 then
        return
    end
    local workspace = hl.get_workspace(current)
    if workspace and workspace.windows == 0 and monitor.active_workspace
        and monitor.active_workspace.id == current then
        monitor:set_workspace(next_workspace)
    end
end

return M
