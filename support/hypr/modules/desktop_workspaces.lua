local M = {}
local json = require("modules.json")
local workspace_animation = require("modules.workspace_animation")
local config_home = os.getenv("HOME") .. "/.config"
local layout_path = config_home .. "/lucid/desktop-layout.json"
local capacity = 20

local function read_json(path)
    local file = io.open(path, "r")
    if not file then return nil end
    local content = file:read("*a")
    file:close()
    local ok, result = pcall(json.decode, content)
    return ok and type(result) == "table" and result or nil, true
end

local function nested_json(text)
    local ok, result = pcall(json.decode, text or "{}")
    return ok and type(result) == "table" and result or {}
end

local function write_json(path, data)
    local temporary = path .. ".tmp"
    local file = io.open(temporary, "w")
    if not file then return false end
    local written = file:write(json.encode(data))
    local closed = file:close()
    if written and closed and os.rename(temporary, path) then return true end
    os.remove(temporary)
    return false
end

local function valid_id(id)
    return math.type(id) == "integer" and id > 0
end

local settings = read_json(config_home .. "/quickshell/lucidprefs/prefs.json") or {}
local legacy_order = nested_json(settings.desktopOrder)
local legacy_plan = nested_json(settings.monitorWorkspaces)
local saved, saved_exists = read_json(layout_path)
local loaded_saved = saved and saved.version == 1 and type(saved.groups) == "table"
local read_only = saved_exists and not loaded_saved
local physical_imported = loaded_saved and saved.physicalImported == true
local groups, remote_ids, remote_owned, fallback_orders = {}, {}, {}, {}
local function clean_ids(source, used)
    local result = {}
    for _, id in ipairs(type(source) == "table" and source or {}) do
        if valid_id(id) and not used[id] then
            result[#result + 1] = id
            used[id] = true
        end
    end
    return result
end

if loaded_saved then
    local used, keys = {}, {}
    for _, group in ipairs(saved.groups) do
        if type(group) == "table" and type(group.key) == "string" and not keys[group.key] then
            keys[group.key] = true
            groups[#groups + 1] = {
                key = group.key, ids = clean_ids(group.ids, used),
                active = valid_id(group.active) and group.active or nil,
            }
        end
    end
    remote_ids = clean_ids(saved.remote, {})
    remote_owned = clean_ids(saved.remoteOwned, {})
    for key, ids in pairs(type(saved.fallback) == "table" and saved.fallback or {}) do
        if type(key) == "string" then fallback_orders[key] = clean_ids(ids, {}) end
    end
end
local dirty = false
local layout_error
local managed = not read_only and legacy_plan.mode == "split" and settings.workspacesByDisplay ~= false
local previous_topology = nil

local function persist()
    if read_only then return false end
    if not dirty then return true end
    if not loaded_saved and (next(legacy_order) or next(legacy_plan)) then
        -- Older Lucid versions still read the original preferences. The sidecar
        -- backup also records the exact input used by the migration.
        local backup = layout_path .. ".legacy"
        if not read_json(backup) and not write_json(backup, {
            desktopOrder = settings.desktopOrder, monitorWorkspaces = settings.monitorWorkspaces,
        }) then return false end
    end
    if not write_json(layout_path, {version = 1, groups = groups, physicalImported = physical_imported == true,
        remote = remote_ids, remoteOwned = remote_owned, fallback = fallback_orders}) then
        return false
    end
    loaded_saved, dirty = true, false
    return true
end

local function output_list()
    local all = hl.get_monitors() or {}
    local outputs, descriptions, serials = {}, {}, {}
    for _, monitor in ipairs(all) do
        if monitor.enabled and not monitor.is_mirror then
            local desc = (monitor.description or ""):match("^%s*(.-)%s*$")
            local serial = (monitor.serial or ""):match("^%s*(.-)%s*$")
            local output = {
                monitor = monitor, name = monitor.name, remote = monitor.name:match("^hypr%-rdp") ~= nil,
                desc = desc, serial = serial:match("^0+$") and "" or serial,
                x = monitor.x or 0, y = monitor.y or 0,
            }
            outputs[#outputs + 1] = output
            descriptions[desc] = (descriptions[desc] or 0) + 1
            serials[output.serial] = (serials[output.serial] or 0) + 1
        end
    end
    for _, output in ipairs(outputs) do
        if output.remote then
            output.key = "rdp"
        elseif output.serial ~= "" and serials[output.serial] == 1 then
            output.key = "serial:" .. output.serial
        elseif output.desc ~= "" and descriptions[output.desc] == 1 then
            output.key = "desc:" .. output.desc
        else
            output.key = "port:" .. output.name
        end
        output.unique_description = output.desc ~= "" and descriptions[output.desc] == 1
    end
    table.sort(outputs, function(a, b)
        if a.x ~= b.x then return a.x < b.x end
        if a.y ~= b.y then return a.y < b.y end
        return a.name < b.name
    end)
    return outputs
end

local function live_workspaces()
    local by_id, active, ids = {}, {}, {}
    for _, ws in ipairs(hl.get_workspaces() or {}) do
        if valid_id(ws.id) then
            by_id[ws.id] = ws
            ids[#ids + 1] = ws.id
        end
    end
    table.sort(ids)
    return by_id, active, ids
end

local function index_of(ids, id)
    for i, value in ipairs(ids) do
        if value == id then return i end
    end
end

local function visible_direction(output, id)
    local active = output.monitor.active_workspace
    local from = active and index_of(output.ids, active.id)
    local to = index_of(output.ids, id)
    if from and to and from ~= to then return to - from end
end

local function with_visible_direction(monitor, id, direction, action, ...)
    local active = monitor.active_workspace
    if direction and active and valid_id(active.id) and active.id ~= id then
        if (direction > 0) ~= (id > active.id) then
            return workspace_animation.with_direction(direction, action, ...)
        end
    end
    return action(...)
end

local function owner_of(id)
    for _, group in ipairs(groups) do
        if index_of(group.ids, id) then return group end
    end
end

local function group_for(key)
    for _, group in ipairs(groups) do
        if group.key == key then return group end
    end
end

local function establish_groups(outputs, active)
    if not physical_imported then
        local assign = type(legacy_plan.assign) == "table" and legacy_plan.assign or {}
        local used = {}
        for _, id in ipairs(remote_owned) do used[id] = true end
        for _, group in ipairs(groups) do
            for _, id in ipairs(group.ids) do used[id] = true end
        end
        -- Use the saved split to identify a legacy connector even if that
        -- connector disappeared before the upgrade.
        local names = {}
        for name in pairs(legacy_order) do
            if type(name) == "string" then names[#names + 1] = name end
        end
        table.sort(names)
        for _, name in ipairs(names) do
            local ids = clean_ids(legacy_order[name], used)
            local key = name:match("^desc:") and name
            for _, id in ipairs(ids) do
                local planned = assign[tostring(id)]
                if not key and type(planned) == "string" and planned:match("^desc:") then
                    key = planned
                    break
                end
            end
            for _, output in ipairs(outputs) do
                if not output.remote and (not key and output.name == name
                    or output.unique_description and key == "desc:" .. output.desc) then
                    key = output.key
                    break
                end
            end
            key = key or ("port:" .. name)
            if #ids > 0 then
                local group = group_for(key)
                if group then
                    for _, id in ipairs(ids) do group.ids[#group.ids + 1] = id end
                else
                    groups[#groups + 1] = {key = key, ids = ids}
                end
                dirty = true
            end
        end
        local seeded = {}
        for id = 1, capacity do
            local key = assign[tostring(id)]
            if type(key) == "string" and key ~= "" then
                for _, output in ipairs(outputs) do
                    if not output.remote and (key == output.name
                        or output.unique_description and key == "desc:" .. output.desc) then
                        key = output.key
                        break
                    end
                end
                if not group_for(key) or seeded[key] then
                    if not group_for(key) then groups[#groups + 1] = {key = key, ids = {}} end
                    local ids = group_for(key).ids
                    if #ids < 4 and not used[id] then
                        ids[#ids + 1], used[id], dirty = id, true, true
                    end
                    seeded[key] = true
                end
            end
        end
        physical_imported, dirty = true, true
    end

    for _, output in ipairs(outputs) do
        if not output.remote and not group_for(output.key) then
            local group = output.unique_description and group_for("desc:" .. output.desc)
            if group then
                fallback_orders[output.key], fallback_orders[group.key] = fallback_orders[group.key], nil
                group.key, dirty = output.key, true
            else
                local id = active[output.name]
                if id and not owner_of(id) then
                    groups[#groups + 1] = {key = output.key, ids = {id}, active = id}
                    dirty = true
                end
            end
        end
    end
end

local function collect()
    local outputs = output_list()
    local by_id, active, ids = live_workspaces()
    local displayed, by_name, remote = {}, {}, false
    for _, output in ipairs(outputs) do
        local current = output.monitor.active_workspace
        if current and valid_id(current.id) then active[output.name] = current.id end
        by_name[output.name] = output
        output.ids = {}
        remote = remote or output.remote
    end
    if managed and not remote and #outputs > 0 then
        establish_groups(outputs, active)
        for _, id in ipairs(ids) do
            local ws = by_id[id]
            local output = ws.monitor and by_name[ws.monitor.name]
            local group = output and group_for(output.key)
            if group and ((ws.windows or 0) > 0 or active[output.name] == id) then
                if not owner_of(id) then group.ids[#group.ids + 1], dirty = id, true end
                local remote_index = index_of(remote_owned, id)
                if remote_index then
                    table.remove(remote_owned, remote_index)
                    dirty = true
                end
            end
        end
    end

    local function append(output, id)
        if output and not displayed[id] then
            output.ids[#output.ids + 1] = id
            displayed[id] = output
        end
    end
    local preferred = {}
    for _, output in ipairs(outputs) do
        if not output.remote then preferred[output.key] = output end
    end
    if managed then
        for _, output in ipairs(outputs) do
            local group = not output.remote and group_for(output.key)
            local ordered = output.remote and remote_ids or (group and group.ids or {})
            for _, id in ipairs(ordered) do
                local ws = by_id[id]
                local actual = ws and ws.monitor and by_name[ws.monitor.name]
                if actual == output or not ws and (not output.remote or index_of(remote_owned, id)) then
                    append(output, id)
                end
            end
        end
        if not remote then
            local fallback = outputs[1]
            for _, group in ipairs(groups) do
                for _, id in ipairs(group.ids) do
                    local ws = by_id[id]
                    local actual = ws and ws.monitor and by_name[ws.monitor.name]
                    append(actual or preferred[group.key] or fallback, id)
                end
            end
        end
    end
    for _, id in ipairs(ids) do
        local ws = by_id[id]
        local output = ws.monitor and by_name[ws.monitor.name]
        if output and (not managed or (ws.windows or 0) > 0 or active[output.name] == id
            or output.remote and owner_of(id)) then
            append(output, id)
        end
    end
    for _, output in ipairs(outputs) do
        local id = active[output.name]
        if id then append(output, id) end
    end
    for _, output in ipairs(outputs) do
        local remembered = fallback_orders[output.key]
        if remembered then
            local has_guest = false
            for _, id in ipairs(output.ids) do
                local group = owner_of(id)
                has_guest = has_guest or group ~= nil and group.key ~= output.key
            end
            if has_guest then
                local ordered, used = {}, {}
                for _, id in ipairs(remembered) do
                    if displayed[id] == output then ordered[#ordered + 1], used[id] = id, true end
                end
                for _, id in ipairs(output.ids) do
                    if not used[id] then ordered[#ordered + 1] = id end
                end
                output.ids = ordered
            end
        end
    end
    return {outputs = outputs, by_name = by_name, by_id = by_id, displayed = displayed, active = active,
        remote = remote, preferred = preferred}
end

local function available_id(layout)
    local reserved = {}
    if not physical_imported then
        for _, ids in pairs(legacy_order) do
            for _, id in ipairs(type(ids) == "table" and ids or {}) do
                if valid_id(id) then reserved[id] = true end
            end
        end
    end
    for id = 1, capacity do
        if not reserved[id] and not owner_of(id) and not layout.displayed[id] and not index_of(remote_owned, id) then
            local ws = layout.by_id[id]
            if not ws or (ws.windows == 0 and ws.monitor and layout.by_name[ws.monitor.name]) then return id end
        end
    end
end

function M.is_managed()
    return managed
end

function M.configure(split)
    local enabled = split == true and not read_only
    if managed ~= enabled then previous_topology = nil end
    managed = enabled
end

local function remember_active(layout)
    if not managed or layout.remote then return end
    for _, output in ipairs(layout.outputs) do
        local group = group_for(output.key)
        local id = layout.active[output.name]
        if group and previous_topology and previous_topology[group.key] == output.name
            and id and group.active ~= id and index_of(group.ids, id) then
            group.active, dirty = id, true
        end
    end
end

local function view(layout)
    local list = {}
    for _, output in ipairs(layout.outputs) do
        local group = not output.remote and group_for(output.key)
        local removable = {}
        if #output.ids > 1 and not read_only then
            for _, id in ipairs(output.ids) do
                local ws = layout.by_id[id]
                if (not output.remote or index_of(remote_owned, id)) and (not ws or ws.windows == 0) then
                    removable[#removable + 1] = id
                end
            end
        end
        list[#list + 1] = {
            name = output.name, ids = output.ids, home = group and group.ids or {},
            active = layout.active[output.name], remote = output.remote, removable = removable,
        }
    end
    return {groups = list, managed = managed, error = layout_error,
        canAdd = not managed or not read_only and available_id(layout) ~= nil}
end

function M.snapshot()
    local layout = collect()
    remember_active(layout)
    persist()
    return view(layout)
end

function M.snapshot_json()
    return json.encode(M.snapshot())
end

local function move_workspace(id, output)
    return hl.dispatch(hl.dsp.workspace.move({workspace = id, monitor = output.name}))
end

function M.reconcile()
    local layout = collect()
    local present, previous = {}, previous_topology or {}
    for key, output in pairs(layout.preferred) do present[key] = output.name end
    if managed and not layout.remote then
        for _, group in ipairs(groups) do
            local output = layout.preferred[group.key]
            if output and previous[group.key] ~= output.name then
                for _, id in ipairs(group.ids) do
                    local ws = layout.by_id[id]
                    if ws and ws.monitor and ws.monitor.name ~= output.name then
                        move_workspace(id, output)
                    end
                end
                if group.active then
                    local active = output.monitor.active_workspace
                    local ws = hl.get_workspace(group.active)
                    if (not active or active.id ~= group.active)
                        and (previous_topology or not active or not index_of(group.ids, active.id))
                        and (not ws or ws.monitor and ws.monitor.name == output.name) then
                        output.monitor:set_workspace(group.active)
                    end
                end
            end
        end
    end
    previous_topology = layout.remote and {} or present
    return M.snapshot()
end

function M.reconcile_json()
    return json.encode(M.reconcile())
end

local function remove_id(ids, id)
    local index = index_of(ids, id)
    if index then table.remove(ids, index) end
end

local function ensure_group(key)
    local group = group_for(key)
    if not group then
        group = {key = key, ids = {}}
        groups[#groups + 1] = group
    end
    return group
end

local function save_layout_change(change, apply)
    local original_groups, original_fallback = {}, {}
    for i, group in ipairs(groups) do
        original_groups[i] = {key = group.key, active = group.active, ids = {table.unpack(group.ids)}}
    end
    for key, ids in pairs(fallback_orders) do original_fallback[key] = ids end
    local original_remote = {table.unpack(remote_ids)}
    local original_remote_owned = {table.unpack(remote_owned)}
    local original_dirty = dirty
    local function restore()
        groups, fallback_orders = original_groups, original_fallback
        remote_ids, remote_owned = original_remote, original_remote_owned
    end
    change()
    dirty = true
    if not persist() then
        restore()
        dirty, layout_error = original_dirty, "save"
        return false
    end
    if apply and not apply() then
        restore()
        dirty, layout_error = true, "move"
        if not persist() then layout_error = "save" end
        return false
    end
    layout_error = nil
    return true
end

local function move_to_outputs(changes)
    local moved = {}
    for _, change in ipairs(changes) do
        local ws = hl.get_workspace(change.id)
        if ws and ws.monitor and ws.monitor.name ~= change.output.name then
            local source = ws.monitor.name
            local ok = pcall(move_workspace, change.id, change.output)
            ws = hl.get_workspace(change.id)
            if not ok or not ws or not ws.monitor or ws.monitor.name ~= change.output.name then
                for i = #moved, 1, -1 do
                    pcall(move_workspace, moved[i].id, {name = moved[i].source})
                end
                return false
            end
            moved[#moved + 1] = {id = change.id, source = source}
        end
    end
    return true
end

function M.add(name)
    local layout = collect()
    local output, id = layout.by_name[name], available_id(layout)
    if not managed or read_only or not output or not id then return nil end
    local ok = save_layout_change(function()
        if output.remote then
            for _, existing in ipairs(output.ids) do
                if not index_of(remote_ids, existing) then remote_ids[#remote_ids + 1] = existing end
            end
            remote_ids[#remote_ids + 1], remote_owned[#remote_owned + 1] = id, id
        else
            local group = ensure_group(output.key)
            for _, existing in ipairs(output.ids) do
                local home = owner_of(existing)
                if home and home ~= group then
                    fallback_orders[output.key] = {table.unpack(output.ids)}
                    table.insert(fallback_orders[output.key], id)
                    break
                end
            end
            group.ids[#group.ids + 1] = id
        end
    end, function()
        return move_to_outputs({{id = id, output = output}})
    end)
    return ok and id or nil
end

function M.remove(name, id)
    local layout = collect()
    local output = layout.by_name[name]
    if not managed or read_only or not output or layout.displayed[id] ~= output or #output.ids < 2
        or output.remote and not index_of(remote_owned, id) then return false end
    local ws = layout.by_id[id]
    if ws and ws.windows ~= 0 then return false end
    local group = owner_of(id)
    local index = index_of(output.ids, id)
    return save_layout_change(function()
        if output.remote then
            remove_id(remote_ids, id)
            remove_id(remote_owned, id)
        elseif group then
            remove_id(group.ids, id)
            if group.active == id then group.active = nil end
        end
    end, function()
        if layout.active[name] ~= id then return true end
        local next_id = output.ids[index + 1]
        local direction = next_id and 1 or -1
        next_id = next_id or output.ids[index - 1]
        local monitor = output.monitor
        local ok = pcall(with_visible_direction, monitor, next_id, direction, monitor.set_workspace, monitor, next_id)
        local active = monitor.active_workspace
        return ok and active ~= nil and active.id == next_id
    end)
end

function M.assign(name, id)
    local layout = collect()
    local output = layout.by_name[name]
    if not managed or read_only or not output or output.remote or not valid_id(id) then return false end
    local previous = owner_of(id)
    if previous and previous.key == output.key then return true end
    return save_layout_change(function()
        if previous then
            remove_id(previous.ids, id)
            if previous.active == id then previous.active = nil end
        end
        remove_id(remote_owned, id)
        local group = ensure_group(output.key)
        group.ids[#group.ids + 1] = id
    end, function()
        return move_to_outputs({{id = id, output = output}})
    end)
end

function M.split_evenly()
    local layout = collect()
    if not managed or read_only or layout.remote or #layout.outputs < 2 then return false end
    local ids, changes = {}, {}
    for _, output in ipairs(layout.outputs) do
        for _, id in ipairs(output.ids) do
            local group = owner_of(id)
            if not group or layout.preferred[group.key] then ids[#ids + 1] = id end
        end
    end
    -- Leave at least one desktop in every group that has an active display.
    if #ids < #layout.outputs then return false end
    return save_layout_change(function()
        local next_id = 1
        local size, remainder = math.floor(#ids / #layout.outputs), #ids % #layout.outputs
        for index, output in ipairs(layout.outputs) do
            local group = ensure_group(output.key)
            group.ids = {}
            for _ = 1, size + (index <= remainder and 1 or 0) do
                local id = ids[next_id]
                group.ids[#group.ids + 1] = id
                changes[#changes + 1] = {id = id, output = output}
                next_id = next_id + 1
            end
            if not index_of(group.ids, group.active) then group.active = nil end
        end
    end, function()
        return move_to_outputs(changes)
    end)
end

function M.display_number(monitor, id)
    local output = monitor and collect().by_name[monitor.name]
    return output and index_of(output.ids, id) or id
end

function M.number(number)
    local monitor = hl.get_active_monitor()
    if not monitor or not managed and not monitor.name:match("^hypr%-rdp") then return number end
    local output = collect().by_name[monitor.name]
    if output and output.ids[number] then return output.ids[number] end
    -- Older custom bindings pass this result directly to a dispatcher.
    return monitor.active_workspace and monitor.active_workspace.id or number
end

function M.focus_number(number)
    if not managed then
        hl.dispatch(hl.dsp.focus({workspace = M.number(number)}))
        return
    end
    local id = M.number(number)
    if not id then return end
    local output = hl.get_active_monitor()
    if output then M.activate_on(output.name, id) end
end

function M.move_number(number)
    if not managed then
        hl.dispatch(hl.dsp.window.move({workspace = M.number(number)}))
        return
    end
    local id = M.number(number)
    if id then M.move_window(hl.get_active_monitor().name, id) end
end

local function step_output(output, direction, wrap)
    if not output then return end
    local monitor = output.monitor
    local active = monitor.active_workspace
    local index = active and index_of(output.ids, active.id)
    local destination = index and output.ids[index + direction]
    if not destination and wrap then
        destination = direction > 0 and output.ids[1] or output.ids[#output.ids]
    end
    if destination and (not active or destination ~= active.id) then
        with_visible_direction(monitor, destination, managed and index and direction,
            monitor.set_workspace, monitor, destination)
        -- Hyprland emits no workspace event for a switch on an unfocused output.
        local focused = hl.get_active_monitor()
        if focused and focused.name ~= monitor.name and monitor.active_workspace
            and monitor.active_workspace.id == destination then
            hl.dispatch(hl.dsp.event("lucid-desktop"))
        end
    end
end

function M.step(side, direction, wrap, exact_output)
    local layout = collect()
    local active = hl.get_active_monitor()
    local local_outputs = {}
    for _, output in ipairs(layout.outputs) do
        if not output.remote then local_outputs[#local_outputs + 1] = output end
    end
    local right, left = side == "right" or side == "DP-4", side == "left" or side == "HDMI-A-2"
    local target = layout.by_name[side]
    if not exact_output and (right or left) then
        if active and active.name:match("^hypr%-rdp") then
            target = right and layout.by_name[active.name] or nil
        elseif #local_outputs > 0 then
            target = right and local_outputs[#local_outputs] or local_outputs[1]
        end
    end
    step_output(target, direction, wrap)
end

function M.step_active(direction, wrap)
    local monitor = hl.get_active_monitor()
    if monitor then step_output(collect().by_name[monitor.name], direction, wrap) end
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

    local outputs = {}
    for _, output in ipairs(output_list()) do
        if output.remote == (active.name:match("^hypr%-rdp") ~= nil) then
            outputs[#outputs + 1] = output
        end
    end
    if #outputs < 2 then return end
    local target
    for i, output in ipairs(outputs) do
        if output.name == active.name then target = outputs[i % #outputs + 1].monitor end
    end
    if not target then return end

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
    local group
    if managed then
        group = collect().by_name[output]
        if not group or not index_of(group.ids, id) then return false end
    end

    hl.dispatch(hl.dsp.focus({monitor = output}))
    local special = monitor.active_special_workspace
    if special then
        local name = special.name:gsub("^special:", "")
        hl.dispatch(hl.dsp.workspace.toggle_special(name))
    end
    if not monitor.active_workspace or monitor.active_workspace.id ~= id then
        with_visible_direction(monitor, id, group and visible_direction(group, id),
            monitor.set_workspace, monitor, id)
    end
    return true
end

function M.open_at_cursor(surface, open_only, mode)
    if surface ~= "launcher" and surface ~= "workspaces" and surface ~= "moji" then return end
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

function M.move_window(name, id, address)
    local monitor = hl.get_monitor(name)
    if not monitor or not monitor.enabled or monitor.is_mirror or not valid_id(id) then return false end
    local ws = hl.get_workspace(id)
    if ws and ws.monitor and ws.monitor.name ~= name then return false end
    local direction
    if managed then
        local output = collect().by_name[name]
        if not output or not index_of(output.ids, id) then return false end
        local active_monitor = not address and hl.get_active_monitor()
        if active_monitor and active_monitor.name == name then direction = visible_direction(output, id) end
    end
    local args = {workspace = id}
    if address then
        args.follow, args.window = false, "address:" .. address
    end
    local result = with_visible_direction(monitor, id, direction, hl.dispatch, hl.dsp.window.move(args))
    if not ws then
        ws = hl.get_workspace(id)
        if ws and ws.monitor and ws.monitor.name ~= name then
            move_workspace(id, {name = name})
        end
    end
    return result
end

function M.add_with_window(name, address)
    local id = M.add(name)
    if id then M.move_window(name, id, address) end
end

return M
