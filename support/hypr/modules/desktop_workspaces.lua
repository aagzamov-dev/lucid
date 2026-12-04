-- Preserve End-4's per-monitor order and its single empty workspace at the end.
local M = {}
local first = { ["DP-4"] = 1, ["HDMI-A-2"] = 11 }
local state = os.getenv("XDG_STATE_HOME") or os.getenv("HOME") .. "/.local/state"
local saved_order = {}

local file = io.open(state .. "/ii-mission-workspaces", "r")
if file then
    for line in file:lines() do
        local output, values = line:match("^([%w_.-]+) ([%d,]+)$")
        if output and first[output] then
            local ids = {}
            for id in values:gmatch("%d+") do ids[#ids + 1] = tonumber(id) end
            saved_order[output] = ids
        end
    end
    file:close()
end

function M.number(number)
    local monitor = hl.get_active_monitor()
    return (monitor and first[monitor.name] or 1) + number - 1
end

local function step_numbered(monitor, direction)
    local start = first[monitor.name]
    local active = monitor.active_workspace
    if not start or not active or monitor.is_mirror then return end

    local current = active.id
    local target = current + direction
    if current < start or current >= start + 10 then
        target = start
    end
    if target >= start and target < start + 10 then monitor:set_workspace(target) end
end

function M.step_active(direction)
    local monitor = hl.get_active_monitor()
    if monitor then step_numbered(monitor, direction) end
end

function M.step(output, direction)
    local monitor = hl.get_monitor(output)
    if not monitor or not monitor.enabled or monitor.is_mirror or not monitor.active_workspace then return end

    local current = monitor.active_workspace.id
    local start = first[output]
    local available, empty = {}, nil
    for offset = 0, 9 do
        local id = start + ((current - start + offset) % 10)
        local workspace = hl.get_workspace(id)
        if workspace and workspace.monitor and workspace.monitor.name == output and workspace.windows > 0 then
            available[id] = true
        elseif not empty and (not workspace or (workspace.monitor and workspace.monitor.name == output)) then
            empty = id
        end
    end

    local order = {}
    local function append(id)
        if available[id] then
            order[#order + 1] = id
            available[id] = nil
        end
    end
    for _, id in ipairs(saved_order[output] or {}) do append(id) end
    for id = start, start + 9 do append(id) end
    if #order == 0 then
        step_numbered(monitor, direction)
        return
    end
    if empty then order[#order + 1] = empty end

    local destination = order[1]
    for index, id in ipairs(order) do
        if id == current then
            destination = order[index + direction]
            break
        end
    end
    if destination and destination ~= current then monitor:set_workspace(destination) end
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

return M
