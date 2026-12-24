-- Isolated regression checks. No Hyprland connection or desktop mutation.
package.path = "support/hypr/?.lua;" .. package.path
local json = require("modules.json")
local test_root = os.tmpname()
os.remove(test_root)
assert(os.execute(("mkdir -p %q %q %q"):format(test_root .. "/.config/quickshell/lucidprefs", test_root .. "/.config/lucid", test_root .. "/runtime")))
local getenv = os.getenv
os.getenv = function(name)
    if name == "HOME" then return test_root end
    if name == "XDG_RUNTIME_DIR" then return test_root .. "/runtime" end
    if name == "HYPRLAND_INSTANCE_SIGNATURE" then return "test-session" end
    return getenv(name)
end
local function write(path, data)
    local file = assert(io.open(path, "w")); file:write(type(data) == "string" and data or json.encode(data)); file:close()
end
local prefs = test_root .. "/.config/quickshell/lucidprefs/prefs.json"
local state_path = test_root .. "/runtime/lucid-stage-test-session-state.json"
local journal_path = test_root .. "/runtime/lucid-stage-test-session-journal.json"
local function read(path)
    local file = assert(io.open(path)); local text = file:read("*a"); file:close(); return json.decode(text)
end
local all, events, timers, ops = {}, {}, {}, {}
local first = {id = 1, name = "1", special = false}
local second = {id = 11, name = "11", special = false}
local spaces = {[1] = first, [11] = second}
local monitor = {name = "DP-4", width = 1920, height = 1080, x = 0, y = 0, scale = 1, active_workspace = first}
local monitor_present = true
local survivor = {name = "HDMI-A-2", enabled = true, width = 1280, height = 720, x = -1280, y = 0, scale = 1, active_workspace = second}
first.monitor, second.monitor = monitor, monitor
for _, ws in pairs(spaces) do
    function ws:get_windows()
        local out = {}; for _, window in ipairs(all) do if window.workspace == self then out[#out + 1] = window end end; return out
    end
end
local active
local fail_move, seen_journal = false, false
local no_warps, fail_focus, fail_enable = false, false, false
local cursor = {17, 29}
local function emit(name, ...)
    for _, callback in ipairs(events[name] or {}) do callback(...) end
end
local function window(id, ws, floating)
    local item = {address = "0x" .. id, stable_id = "stable" .. id, pid = id, class = "test-app", title = "Window " .. id, workspace = ws, mapped = true, hidden = false, pinned = false, fullscreen = 0, floating = floating or false, at = {100 + id, 200}, size = {900, 600}, tags = {}}
    all[#all + 1] = item
    return item
end
local function namespace(name)
    return function(args) args = args or {}; args.operation = name; return args end
end
hl = {
    window_rule = function() end,
    get_windows = function() return all end,
    get_window = function(target)
        for _, item in ipairs(all) do if target == "address:" .. item.address then return item end end
    end,
    get_monitor = function(name)
        if name == survivor.name then return survivor end
        return monitor_present and monitor or nil
    end,
    get_monitors = function() return monitor_present and {monitor, survivor} or {survivor} end,
    get_active_monitor = function() return monitor end,
    get_active_window = function() return active end,
    get_config = function(key) assert(key == "cursor.no_warps"); return no_warps end,
    config = function(values)
        no_warps = values["cursor.no_warps"]
        if fail_enable and no_warps then fail_enable=false; error("simulated cursor config failure") end
    end,
    on = function(name, callback) events[name] = events[name] or {}; table.insert(events[name], callback) end,
    timer = function(callback)
        local timer = {enabled = true, tick = callback, set_enabled = function(self, enabled) self.enabled = enabled end}
        timers[#timers + 1] = timer; return timer
    end,
    dispatch = function(args)
        ops[#ops + 1] = args
        local w = args.window
        if args.operation == "workspace_move" then
            local target = args.monitor == survivor.name and survivor or monitor
            local ws = spaces[args.workspace]
            if ws then ws.monitor = target end
            for _, item in ipairs(all) do if item.workspace == ws then item.monitor = target end end
        elseif args.operation == "move" and args.workspace then
            if fail_move == "throw" then error("simulated move exception") end
            if fail_move then return {ok = false, error = "simulated move failure"} end
            local file = io.open(journal_path); if file then seen_journal = true; file:close() end
            local ws = spaces[args.workspace]
            if not ws then ws = {id = -1, name = args.workspace, special = true}; spaces[args.workspace] = ws end
            if active == w and not no_warps then cursor = {111, 222} end
            w.workspace = ws; w.monitor = ws.monitor; emit("window.move_to_workspace", w, ws)
        elseif args.operation == "move" then w.at = {args.x, args.y}
        elseif args.operation == "resize" then w.size = {args.x, args.y}
        elseif args.operation == "float" then
            if args.action == "enable" or args.action == "on" then w.floating = true
            elseif args.action == "disable" or args.action == "off" then w.floating = false
            else w.floating = not w.floating end -- Hyprland silently toggles unknown action names.
            emit("window.update_state", w, {float=w.floating})
        elseif args.operation == "tag" then
            local tag = args.tag:sub(2)
            if args.tag:sub(1, 1) == "+" then w.tags[#w.tags + 1] = tag
            else local out = {}; for _, item in ipairs(w.tags) do if item ~= tag then out[#out + 1] = item end end; w.tags = out end
        elseif args.operation == "fullscreen_state" then w.fullscreen, w.fullscreen_client = args.internal, args.client
        elseif args.operation == "focus" then
            if fail_focus then return {ok=false,error="simulated focus failure"} end
            if not no_warps then cursor = {333,444} end
            active = w; emit("window.active", w)
        end
        return {ok = true}
    end,
    dsp = {window = {}, workspace = {move = namespace("workspace_move")}, focus = namespace("focus")},
}
for _, name in ipairs({"move", "resize", "float", "tag", "fullscreen_state", "center"}) do hl.dsp.window[name] = namespace(name) end
local function ticks(count)
    for _ = 1, count do
        local snapshot = {}; for _, timer in ipairs(timers) do snapshot[#snapshot + 1] = timer end
        for _, timer in ipairs(snapshot) do if timer.enabled then timer.tick() end end
    end
end
local function test()
    local one, two, unrelated = window(1, first), window(2, first, true), window(3, second)
    active = one
    local stage = require("modules.stage_manager")
    assert(read(state_path).version == 1, "publish initial state before UI heartbeat")
    assert(not stage.enter(first, "tiling"), "disabled Stage never moves windows")
    write(prefs, {stageEnabled = true})
    assert(not stage.enter(first, "tiling"), "Stage requires a healthy UI heartbeat")
    stage.heartbeat()
    -- Match actual Lua monitor fields, fractional scales and reserved top bar.
    monitor.width, monitor.height, monitor.scale, monitor.x = 2560, 1440, 1.2000000476837158, 2133
    monitor.reserved = {top=26, left=0, right=0, bottom=0}
    one.size, two.size = {x=2089, y=1150}, {x=700, y=500}
    one.fullscreen, one.fullscreen_client = 1, 1
    assert(stage.enter(first, "tiling"))
    assert(one.fullscreen == 0 and one.fullscreen_client == 0 and one.floating,
        "entering Stage normalizes a previously maximized tiled window")
    cursor = {17,29}
    assert(stage.activate(two.address))
    assert(cursor[1] == 17 and cursor[2] == 29 and no_warps == false, "preview focus preserves pointer and restores previous cursor setting")
    no_warps = true
    assert(stage.activate(one.address) and no_warps == true, "existing no-warp preference is preserved")
    no_warps = false
    assert(stage.activate(one.address))
    assert(one.size[1] == 1599 and one.size[2] == 939, "large tiled app is capped at 75% usable width and 80% usable height")
    assert(one.at[1] == 2400 and one.at[2] == 143, "window centers inside reserved logical monitor area")
    local rows = read(state_path).desktops[1].windows
    assert(rows[1].size[1] == 1599 and rows[1].at[2] == 143, "published geometry matches window placement")
    one.at, one.size = {2201,80}, {1800,1050}
    assert(stage.toggle_maximize(one) and stage.toggle_maximize(one))
    assert(one.at[1] == 2201 and one.at[2] == 80 and one.size[1] == 1800 and one.size[2] == 1050, "restore keeps actual user geometry larger than initial Stage cap")
    one.at, one.size = {2501,201}, {800, 550}
    assert(stage.toggle_maximize(one))
    assert(one.floating and one.fullscreen == 0 and one.size[1] == 2133 and one.size[2] == 1174 and one.at[1] == 2133 and one.at[2] == 26, "Stage maximize fills usable area while floating")
    assert(stage.activate(two.address) and stage.activate(one.address))
    assert(one.size[1] == 2133 and one.size[2] == 1174, "maximized Stage window retains maximize when switched")
    assert(stage.toggle_maximize(one))
    assert(one.at[1] == 2501 and one.at[2] == 201 and one.size[1] == 800 and one.size[2] == 550, "maximize restores exact previous actual geometry")
    one.fullscreen, one.fullscreen_client = 1, 1
    emit("window.fullscreen", one)
    assert(one.fullscreen == 1 and one.fullscreen_client == 1, "a presented Stage window accepts native maximize")
    assert(stage.activate(one.address) and one.fullscreen == 1, "refocusing a presented window keeps native maximize")
    one.fullscreen, one.fullscreen_client = 0, 0
    local before_native_restore = #ops
    emit("window.fullscreen", one)
    assert(#ops == before_native_restore, "native restore keeps compositor geometry without Stage placement dispatches")
    one.floating = false
    emit("window.update_state", one, {float=false})
    assert(one.floating and one.size[1] == 800 and one.size[2] == 550, "external tiling is repaired without changing normal preferred size")
    assert(stage.activate(one.address))
    assert(one.size[1] == 800 and one.size[2] == 550, "reselecting active Stage app preserves its user resize")
    assert(stage.activate(two.address))
    one.fullscreen, one.fullscreen_client = 1, 1
    emit("window.fullscreen", one)
    assert(one.fullscreen == 0 and one.fullscreen_client == 0, "parked Stage windows reject native maximize")
    one.size = {2100, 1100} -- parked windows may be reflowed by the compositor.
    assert(stage.activate(two.address))
    assert(stage.activate(one.address))
    assert(one.size[1] == 800 and one.size[2] == 550, "only visible active user sizes update preferred Stage size")
    assert(stage.activate(two.address))
    assert(two.size[1] == 700 and two.size[2] == 500, "smaller original preferred sizes are preserved")
    fail_enable = true
    assert(not stage.activate(two.address) and no_warps == false, "temporary cursor setting restores after an enabling exception")
    assert(cursor[1] == 17 and cursor[2] == 29, "cursor config failure performs no window action or pointer movement")
    fail_focus = true
    assert(not stage.activate(two.address), "focus dispatcher failures are reported")
    assert(no_warps == false and cursor[1] == 17 and cursor[2] == 29, "pointer preference and position survive focus failure and recovery")
    fail_focus = false
    assert(stage.recover())
    monitor.scale = 1.25
    one.fullscreen, one.fullscreen_client = 2, 2
    two.accepts_input = false -- A normal app covered by fullscreen is still managed.
    first.has_fullscreen = true
    one.size = {2089, 1150}
    active = one
    assert(stage.enter(first, "floating"))
    assert(active == one and one.floating and one.fullscreen == 0 and one.fullscreen_client == 0, "pre-fullscreen app enters Stage windowed")
    assert(#read(state_path).desktops[1].windows == 2, "normal apps covered by fullscreen still join Stage")
    assert(one.size[1] == 1536 and one.size[2] == 900, "1.25 scale uses usable logical bounds")
    assert(stage.activate(two.address) and stage.activate(one.address))
    assert(one.fullscreen == 0 and one.fullscreen_client == 0, "Stage switching never restores fullscreen")
    one.fullscreen, one.fullscreen_client = 2, 2
    emit("window.fullscreen", one)
    assert(one.fullscreen == 0 and one.fullscreen_client == 0, "managed Stage fullscreen requests remain windowed")
    unrelated.fullscreen = 2
    emit("window.fullscreen", unrelated)
    assert(unrelated.fullscreen == 2, "unmanaged windows retain ordinary fullscreen behavior")
    unrelated.fullscreen = 0
    one.fullscreen, one.fullscreen_client = 1, 1
    emit("window.fullscreen", one)
    assert(stage.leave(first, "tiling"))
    assert(one.fullscreen == 0 and one.fullscreen_client == 0 and not one.floating, "native maximize clears before leaving Stage for tiling")
    two.accepts_input, first.has_fullscreen = nil, false
    monitor.width, monitor.height, monitor.scale, monitor.x, monitor.reserved = 1920, 1080, 1, 0, nil
    one.at, two.at, one.size, two.size = {101,200}, {102,200}, {900,600}, {900,600}
    one.fullscreen, one.fullscreen_client = 0, 0
    active = one
    assert(stage.enter(first, "tiling"), "Stage enters with a healthy UI")
    assert(seen_journal, "recovery journal exists before the first move")
    assert(one.workspace == first and two.workspace.name == "special:lucid-stage-1", "inactive window parked")
    assert(unrelated.workspace == second, "other workspace remains independent")
    assert(one.floating and stage.is_active(1), "active window floats")
    assert(stage.activate(two.address) and active == two, "preview activation restores and focuses window")
    assert(one.workspace.name == "special:lucid-stage-1", "outgoing window parks")
    assert(stage.desktop(1) and two.workspace.name == "special:lucid-stage-1", "wallpaper shows desktop")
    assert(stage.desktop(1) and active == two and two.workspace == first, "wallpaper restores last active window")
    two.fullscreen = 2
    assert(stage.activate(one.address), "switching from fullscreen safely releases fullscreen")
    assert(two.fullscreen == 0, "fullscreen released before parking")
    assert(stage.activate(two.address) and two.fullscreen == 0, "returning to Stage keeps app windowed")
    two.fullscreen = 0
    assert(stage.leave(first, "floating"), "leave Stage")
    assert(one.workspace == first and two.workspace == first and one.floating and two.floating, "Floating restores all windows")
    assert(one.at[1] == 101 and two.at[1] == 102 and one.size[1] == 900, "restore original geometry")
    stage.heartbeat(); assert(stage.enter(first, "floating"))
    ticks(6)
    assert(not stage.is_active(1) and one.workspace == first and two.workspace == first, "lost UI lease recovers parked windows")
    stage.heartbeat(); assert(stage.enter(first, "floating"))
    write(prefs, {stageEnabled = false}); stage.configure()
    assert(not stage.is_active(1) and one.workspace == first, "disabling Stage restores windows")
    write(prefs, {stageEnabled = true}); stage.heartbeat(); assert(stage.enter(first, "floating"))
    emit("config.unload")
    assert(not stage.is_active(1) and two.workspace == first, "config unload restores before callbacks disappear")
    stage.heartbeat(); assert(stage.enter(first, "floating"))
    monitor_present = false; emit("monitor.removed")
    assert(not stage.is_active(1), "monitor removal restores windows")
    assert(first.monitor == survivor, "removed-monitor workspace maps to an enabled surviving monitor")
    for _, item in ipairs({one, two}) do
        assert(item.at[1] >= survivor.x and item.at[1] + item.size[1] <= survivor.x + survivor.width, "restored windows fit surviving monitor horizontally")
        assert(item.at[2] >= survivor.y and item.at[2] + item.size[2] <= survivor.y + survivor.height, "restored windows fit surviving monitor vertically")
    end
    monitor_present = true
    first.monitor = monitor
    -- Missing/corrupt journal rescue uses the parking workspace's source ID.
    two.workspace = {id = -1, name = "special:lucid-stage-1", special = true}
    write(journal_path, "invalid")
    package.loaded["modules.stage_manager"] = nil
    stage = require("modules.stage_manager")
    assert(two.workspace == first, "orphan parked window recovered without a readable journal")
    two.workspace = {id = -1, name = "special:lucid-stage-1", special = true}
    write(journal_path, {version=1, signature="test-session", desktops={{id=1, monitor=monitor.name, active=two.address, windows={{address=two.address, identity="obsolete:999", at={0,0}, size={800,600}, floating=true}}}}})
    package.loaded["modules.stage_manager"] = nil
    stage = require("modules.stage_manager")
    assert(two.workspace == first and not stage.is_active(1), "reused address with changed identity recovers the actual parked window")
    assert(read(state_path).error == "", "successful recovery clears stale errors")
    stage.heartbeat()
    fail_move = true
    assert(not stage.enter(first, "floating"), "partial dispatcher failure stops Stage")
    assert(read(state_path).error:find("simulated move failure",1,true), "automatic recovery preserves the original controller error")
    fail_move = false
    assert(stage.recover() and not stage.is_active(1), "explicit recovery retries failed restoration")
    stage.heartbeat(); assert(stage.enter(first, "floating"))
    active = unrelated
    stage.heartbeat(); assert(stage.enter(second, "tiling"))
    assert(stage.is_active(1) and stage.is_active(11), "two desktops retain independent Stage sessions")
    assert(stage.leave(second, "tiling") and stage.is_active(1), "leaving one desktop preserves the other")
    assert(not unrelated.floating, "Tiling exit retiles original windows")
    -- User moves a parked window elsewhere. Stage must stop owning it.
    two.workspace = second
    emit("window.move_to_workspace", two, second)
    assert(stage.recover() and two.workspace == second, "explicit user move is preserved during recovery")
    two.workspace = first
    stage.heartbeat(); assert(stage.enter(first, "floating"))
    local incoming = window(4, second)
    incoming.workspace = first
    emit("window.move_to_workspace", incoming, first)
    assert(active == incoming and stage.is_active(1), "moved-in window joins Stage and becomes active")
    stage.recover()
    -- Background Stage maintenance may replace an active member without focus theft.
    active = one
    stage.heartbeat(); assert(stage.enter(first, "floating"))
    active = unrelated
    monitor.active_workspace = second
    one.mapped = false
    emit("window.close", one)
    assert(active == unrelated, "closing a window on an inactive Stage desktop preserves focus")
    one.mapped = true
    stage.recover()
    monitor.active_workspace = first
    active = one
    stage.heartbeat(); assert(stage.enter(first, "floating"))
    active = unrelated
    monitor.active_workspace = second
    one.workspace = second
    emit("window.move_to_workspace", one, second)
    assert(active == unrelated, "moving an inactive Stage window preserves focus")
    stage.recover()
    one.workspace = first
    monitor.active_workspace = first
    -- Deployment resumes a hidden Stage desktop without visiting it.
    monitor.active_workspace = second
    active = unrelated
    local pointer_before = {cursor[1],cursor[2]}
    local original_geometry = {at={123,234},size={700,500},identity="stable1:1"}
    stage.heartbeat()
    assert(stage.enter(first,"floating",{focus=false,active=one.address,layout={[one.address]=original_geometry}}))
    assert(active == unrelated and monitor.active_workspace == second, "quiet Stage entry never switches away from the focused workspace")
    assert(read(state_path).desktops[1].active == one.address, "quiet entry restores the hidden desktop active app")
    assert(one.at[1] == 123 and one.at[2] == 234 and one.size[1] == 700 and one.size[2] == 500, "quiet entry restores identity-matched Stage geometry")
    assert(cursor[1] == pointer_before[1] and cursor[2] == pointer_before[2], "quiet entry preserves pointer")
    stage.recover()
    stage.heartbeat()
    assert(stage.enter(first,"floating",{focus=false,active=one.address,order={two.address,one.address},showDesktop=true}))
    local quiet=read(state_path).desktops[1]
    assert(quiet.showDesktop and quiet.active==one.address and quiet.windows[1].address==two.address,"quiet resume preserves desktop-only view and preview order")
    assert(one.workspace.name=="special:lucid-stage-1" and two.workspace.name=="special:lucid-stage-1" and active==unrelated,"desktop-only resume raises no application or focus")
    stage.recover()
    monitor.active_workspace = first
    -- A failed journal write must precede and prevent all window mutations.
    assert(os.rename(test_root .. "/runtime", test_root .. "/unavailable"))
    local before = #ops
    stage.heartbeat()
    assert(not stage.enter(first, "floating") and #ops == before, "journal failure never parks a window")
    assert(os.rename(test_root .. "/unavailable", test_root .. "/runtime"))
    stage.recover()
    local idle_ops = #ops
    emit("window.close", unrelated)
    assert(#ops == idle_ops, "disabled Stage has no close side effects")
end
local function test_minimize()
    local stage = require("modules.stage_manager")
    package.loaded["modules.desktop_workspaces"] = { display_number = function(_, id) return id end }
    hl.dsp.exec_cmd = function(command) return { operation = "exec", command = command } end
    hl.dsp.event = function(payload) return { operation = "event", payload = payload } end
    local mode = require("modules.desktop_modes")
    local one, two = window(41, first), window(42, first)
    one.monitor, two.monitor = monitor, survivor
    active = one
    mode.request_minimize()
    assert(ops[#ops].command == "qs ipc call -- dock minimizeAt " .. one.address .. " DP-4 141 200 900 600",
        "the key passes fresh geometry for the focused window")
    local before = #ops
    emit("window.minimize", two, true)
    assert(#ops == before + 1 and ops[#ops].command == "qs ipc call -- dock minimizeAt " .. two.address .. " HDMI-A-2 142 200 900 600",
        "the title-bar button passes its own monitor even when another window has focus")
    emit("window.minimize", two, true)
    assert(#ops == before + 1, "a repeated native request should not launch a second capture")
    emit("window.minimize", two, false)
    assert(#ops == before + 1, "an unminimize event must not hide the window again")
    one.group = {}
    assert(not mode.minimize(one.address) and one.workspace == first, "a grouped window cannot park the whole group")
    one.group = nil
    fail_move = "throw"
    local moved = pcall(mode.minimize, one.address, true)
    assert(not moved and #one.tags == 0 and one.workspace == first, "a thrown move must not leave the window invisible")
    fail_move = false
    assert(mode.minimize(one.address), "move the first window into the minimized workspace")
    active = two
    assert(mode.minimize(two.address), "same-app windows can minimize independently")
    assert(one.workspace.name == "special:minimized" and two.workspace == one.workspace)
    assert(mode.restore_minimized(one.address, survivor.name, 280), "restore into the Tiling desktop of the clicked dock")
    assert(one.workspace == second and not one.floating and active == one)
    assert(one.tags[1] == "lucid-dock-window-transition" and ops[#ops].operation == "event",
        "animated restore holds the real window until the dock has its geometry")
    mode.finish_restore_animation(one.address)
    assert(#one.tags == 1 and one.tags[1] == "lucid-dock-window-no-anim",
        "the real window becomes visible while compositor animation remains disabled")
    assert(ops[#ops - 1].tag == "+lucid-dock-window-no-anim" and ops[#ops].tag == "-lucid-dock-window-transition",
        "disable compositor animation separately before removing the hidden tag")
    ticks(1)
    assert(#one.tags == 0, "the animation suppression expires after unhide")
    assert(two.workspace.name == "special:minimized", "restoring one window leaves the other minimized")
    monitor.active_workspace = second
    assert(mode.select("floating"))
    assert(mode.restore_minimized(two.address) and two.floating, "the current Fluid desktop controls placement")
    assert(mode.minimize(two.address, true))
    assert(mode.restore_minimized(two.address, monitor.name, 280))
    assert(mode.minimize(two.address, true), "re-minimizing cancels an outstanding restore")
    for _, tag in ipairs(two.tags) do assert(tag ~= "lucid-dock-window-transition") end
    assert(mode.restore_minimized(two.address, monitor.name, 280))
    ticks(1)
    local stale_unhide = timers[#timers]
    for _, tag in ipairs(two.tags) do assert(tag ~= "lucid-dock-window-transition", "timeout clears a lost animation") end
    assert(mode.minimize(two.address, true))
    for _, tag in ipairs(two.tags) do assert(tag ~= "lucid-dock-window-no-anim", "re-minimize clears the unhide hold") end
    assert(mode.restore_minimized(two.address, monitor.name, 280))
    mode.finish_restore_animation(two.address)
    stale_unhide.tick()
    assert(ops[#ops].tag == "-lucid-dock-window-transition", "an old timer cannot clear a newer unhide hold")
    emit("window.close", two)
    for _, tag in ipairs(two.tags) do assert(tag ~= "lucid-dock-window-no-anim", "closing clears the unhide hold") end
    assert(mode.minimize(two.address, true))
    assert(mode.restore_minimized(two.address, monitor.name, 280))
    mode.finish_restore_animation(two.address)
    emit("config.unload")
    for _, tag in ipairs(two.tags) do assert(tag ~= "lucid-dock-window-no-anim", "reload clears the unhide hold") end

    stage.heartbeat()
    assert(stage.enter(second, "floating"))
    assert(stage.manages(two))
    fail_move = true
    assert(not mode.minimize(two.address) and stage.manages(two), "a failed move leaves the Stage window managed")
    fail_move = false
    assert(mode.minimize(two.address) and not stage.manages(two))
    assert(active ~= two and stage.manages(active) and active.workspace == second,
        "Stage presents the next window when its active window is minimized")
    assert(mode.restore_minimized(two.address) and stage.manages(two), "the current Stage desktop adopts a restored window")
    assert(active == two and one.workspace.name == "special:lucid-stage-11")
    assert(mode.minimize(two.address))
    monitor.active_workspace = first
    assert(mode.restore_minimized(two.address) and two.workspace == first and not two.floating,
        "moving a minimized window from Stage to Tiling clears its managed floating state")
    assert(not mode.restore_minimized(two.address), "a stale thumbnail cannot move an already restored window")
    stage.recover()
end

local function test_square()
    local mode, stage = require("modules.desktop_modes"), require("modules.stage_manager")
    local one, two = window(51, first), window(52, second, true)
    monitor.active_workspace, active = first, one
    assert(mode.square(one.address, true) and one.floating, "the square button floats a Tiling window")
    assert(mode.square(one.address, true) and not one.floating, "the square button tiles that window again")
    assert(mode.square(two.address, true) and not two.floating and not one.floating and active == one,
        "the square button tiles only the clicked Fluid window")
    assert(mode.square(two.address, true) and two.floating and two.size[1] == 1366 and two.size[2] == 768,
        "the square button floats the clicked window at the shortcut size")
    assert(ops[#ops].operation == "center" and ops[#ops].window == two, "centering targets the clicked window")
    local before = #ops
    assert(not mode.square(two.address, false) and #ops == before, "an unset request does not toggle a normal window")
    two.xwayland = true
    assert(not mode.square(two.address, false), "ignore unsolicited X11 restore")
    assert(mode.square(two.address, true) and not two.floating)
    assert(not mode.square(one.address, false), "restore belongs to the clicked window")
    assert(mode.square(two.address, false) and two.floating, "X11 restore toggles back")
    assert(not mode.square(two.address, false) and two.floating, "ignore duplicate X11 restore")
    two.fullscreen, two.fullscreen_client = 1, 1
    assert(mode.square(two.address, false) and two.fullscreen == 0 and two.floating, "a real native unset clears existing maximize")
    two.fullscreen, two.fullscreen_client = 2, 2
    assert(not mode.square(two.address, false) and two.fullscreen == 2, "the square button leaves fullscreen alone")
    two.fullscreen, two.fullscreen_client = 0, 0
    two.group = {}
    assert(not mode.square(two.address, true), "grouped windows are excluded")
    assert(not mode.square("invalid", true), "a window address must be explicit and valid")

    stage.heartbeat()
    assert(stage.enter(first, "tiling"))
    assert(mode.square(one.address, true) and one.fullscreen == 1 and one.fullscreen_client == 1 and one.floating,
        "Stage uses native maximize and retains Stage floating")
    assert(mode.square(one.address, false) and one.fullscreen == 0 and one.fullscreen_client == 0,
        "Stage uses native restore")
    assert(mode.square(one.address, true))
    one.at, one.size = {0,0}, {1920,1080}
    assert(stage.toggle_maximize(one) and one.fullscreen == 0, "shortcut restores native maximize")
    one.at, one.size = {201,201}, {800,550}
    assert(stage.toggle_maximize(one) and one.size[1] == 1920)
    assert(mode.square(one.address, true) and one.fullscreen == 0 and one.size[1] == 800 and one.at[1] == 201,
        "square restores exact Stage shortcut geometry")
    assert(stage.leave(first, "tiling"))
end

local function test_window_rules()
    local window_rule = hl.window_rule
    hl.window_rule = function(rule)
        assert(rule.suppress_event ~= "maximize", "maximize requests must reach the compositor")
    end
    dofile("support/hypr/modules/windowrules.lua")
    hl.window_rule = window_rule
end

local ok, message = xpcall(function() test(); test_minimize(); test_square(); test_window_rules() end, debug.traceback)
os.getenv = getenv
os.execute(("rm -rf -- %q"):format(test_root))
assert(ok, message)
print("Stage manager passed")
