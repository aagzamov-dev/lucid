-- Run with lua support/tests/desktop_modes.lua from the repository root.
package.path = "support/hypr/?.lua;" .. package.path

local home = os.tmpname()
os.remove(home)
assert(os.execute(("mkdir -p %q"):format(home .. "/.config/lucid")))
local getenv = os.getenv
os.getenv = function(name)
    return name == "HOME" and home or getenv(name)
end

-- Keep this placement test independent of Stage runtime files and timers.
package.loaded["modules.stage_manager"] = {
    is_active = function() return false end,
    leave = function() return true end,
    enter = function() return false end,
}
local events, commands, notifications = {}, {}, {}
local function dispatch(args)
    if args.window then
        if args.tag then
            args.window.tags = args.tag:sub(1, 1) == "+" and { args.tag:sub(2) } or {}
        else
            if args.action == "enable" or args.action == "on" then args.window.floating = true
            elseif args.action == "disable" or args.action == "off" then args.window.floating = false
            else args.window.floating = not args.window.floating end
        end
    else
        commands[#commands + 1] = args
    end
end

local first = { id = 1, windows = {} }
local second = { id = 11, windows = {} }
local special = { id = -98, special = true, windows = {} }
for _, workspace in ipairs({ first, second, special }) do
    function workspace:get_windows()
        local current = {}
        for _, source in ipairs({ first, second, special }) do
            for _, window in ipairs(source.windows) do
                if window.workspace == self then current[#current + 1] = window end
            end
        end
        return current
    end
end
local right = { name = "DP-4", enabled = true, active_workspace = first, x = 1920 }
local left = { name = "HDMI-A-2", enabled = true, active_workspace = second, x = 0 }
local monitor = right
hl = {
    on = function(name, callback) events[name] = callback end,
    window_rule = function() end,
    get_active_monitor = function() return monitor end,
    get_monitors = function() return {left, right} end,
    get_workspaces = function() return {
        {id = first.id, windows = #first.windows, monitor = right},
        {id = second.id, windows = #second.windows, monitor = left},
    } end,
    get_workspace = function(id)
        if id == first.id then return first end
        if id == second.id then return second end
    end,
    dispatch = dispatch,
    dsp = {
        exec_cmd = function(command) return command end,
        window = {
            float = function(args) return args end,
            tag = function(args) return args end,
        },
    },
    notification = { create = function(args) notifications[#notifications + 1] = args end },
}

local function open_window(workspace, floating)
    local window = {
        workspace = workspace, floating = floating or false, mapped = true,
        hidden = false, pinned = false, fullscreen = 0, tags = {},
    }
    workspace.windows[#workspace.windows + 1] = window
    events["window.open"](window)
    return window
end

local function test()
    local mode = require("modules.desktop_modes")
    mode.toggle()
    assert(commands[#commands]:find("DP-4 1 floating", 1, true), "show Floating for the empty desktop")
    local one = open_window(first)
    local dialog = open_window(first, true)
    dialog.class, dialog.title = "lucid.lumen", "Open — Lumen"
    local manual = open_window(first, true)
    local other = open_window(second)
    assert(one.floating, "new windows on the empty Floating desktop float")
    assert(not other.floating, "the other desktop continues to tile")
    assert(#dialog.tags == 0, "already floating dialogs are left alone")

    package.loaded["modules.desktop_modes"] = nil
    mode = require("modules.desktop_modes")
    local after_reload = open_window(first)
    assert(after_reload.floating, "new windows still float after reloading")

    mode.toggle()
    assert(not one.floating and not after_reload.floating, "switching back retiles managed windows")
    assert(dialog.floating, "the dialog keeps floating")
    assert(not manual.floating, "the shortcut tiles previously floating apps too")
    one.floating, after_reload.floating, manual.floating = true, true, true
    mode.toggle()
    assert(not one.floating and not manual.floating, "one press tiles an all-floating desktop even if saved as tiling")
    assert(not open_window(first).floating, "new windows on the Tiling desktop tile")
    assert(commands[#commands]:find("DP-4 1 tiling", 1, true), "show Tiling on the affected display")

    mode.toggle()
    assert(one.floating, "switching existing tiled windows to Floating")
    one.workspace = second
    events["window.move_to_workspace"](one, second)
    assert(not one.floating, "a managed window moved to a Tiling desktop is retiled")
    other.workspace = first
    events["window.move_to_workspace"](other, first)
    assert(other.floating, "a tiled window moved to a Floating desktop floats")
    assert(not open_window(special).floating, "special workspaces retain their own placement")

    local fullscreen = {
        workspace = first, floating = false, mapped = true,
        hidden = false, pinned = false, fullscreen = 2, tags = {},
    }
    events["window.open"](fullscreen)
    assert(not fullscreen.floating, "fullscreen windows keep their placement")
    fullscreen.fullscreen = 0
    events["window.fullscreen"](fullscreen)
    assert(fullscreen.floating, "leaving fullscreen applies the desktop mode")

    local previous_monitor = monitor
    monitor = left
    mode.toggle()
    assert(commands[#commands]:find("HDMI-A-2 1 floating", 1, true), "the second monitor uses its local desktop number")
    assert(open_window(second).floating, "the second desktop can be switched independently")
    mode.toggle()
    assert(not open_window(second).floating and open_window(first).floating)
    monitor = previous_monitor

    manual.accepts_input = false
    first.has_fullscreen = true
    assert(mode.select("tiling"), "direct Tiling selection succeeds")
    assert(not other.floating and not manual.floating, "direct Tiling affects every normal app")
    assert(mode.select("floating"), "direct Floating selection succeeds")
    assert(mode.select("floating"), "repeated Floating selection is idempotent")
    assert(other.floating and manual.floating, "direct Floating affects every normal app")
    assert(not mode.select("unknown"), "invalid mode does not mutate layout")

    local count = #commands
    assert(os.rename(home .. "/.config/lucid", home .. "/.config/unavailable"))
    mode.toggle()
    assert(#commands == count and #notifications == 1, "a failed save must not announce a mode change")
    assert(open_window(first).floating, "a failed save leaves the previous placement mode in effect")
end

local ok, error_message = xpcall(test, debug.traceback)
os.execute(("rm -rf -- %q"):format(home))
assert(ok, error_message)
print("Desktop modes passed")
