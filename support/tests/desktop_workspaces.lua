local root = arg[1] or "."
package.path = root .. "/support/hypr/?.lua;" .. package.path

local settings = [[{"workspacesByDisplay":true,"monitorWorkspaces":"{\"mode\":\"split\",\"assign\":{\"1\":\"desc:Right\",\"2\":\"desc:Right\",\"3\":\"desc:Right\",\"11\":\"desc:Left\",\"12\":\"desc:Left\"}}","desktopOrder":"{\"DP-4\":[1,9],\"HDMI-A-2\":[11,12]}"}]]
local files = { [os.getenv("HOME") .. "/.config/quickshell/lucidprefs/prefs.json"] = settings }
local original_io = io.open
local deny_writes = false
io.open = function(path, mode)
    if mode == "w" then
        if deny_writes then return nil end
        return {
            write = function(_, value) files[path] = value; return true end,
            close = function() return true end,
        }
    end
    if files[path] == nil then return nil end
    return {read = function() return files[path] end, close = function() end}
end
os.rename = function(from, to)
    files[to], files[from] = files[from], nil
    return true
end

local animations, animation_changes = {}, 0
local fail_animation_leaf
local function monitor(name, description, x)
    local output = {name = name, description = description, x = x, y = 0, enabled = true}
    function output:set_workspace(id)
        self.slide_in = animations.workspacesIn and animations.workspacesIn.style
        self.slide_out = animations.workspacesOut and animations.workspacesOut.style
        if self.fail_switch then error("workspace switch failed") end
        self.active_workspace = {id = id}
    end
    return output
end
local left, right = monitor("HDMI-A-2", "Left", 0), monitor("DP-4", "Right", 1920)
left:set_workspace(11)
right:set_workspace(1)
local outputs = {right, left}
local focused = right
local spaces = {
    {id = 1, monitor = right, windows = 1},
    {id = 9, monitor = right, windows = 1},
    {id = 11, monitor = left, windows = 1},
    {id = 12, monitor = left, windows = 1},
    {id = 2, monitor = right, windows = 0},  -- internal persistent placeholder
    {name = "special:comms", monitor = right, windows = 1},
}
hl = {
    curve = function() end,
    animation = function(animation)
        if animation.leaf == fail_animation_leaf then
            fail_animation_leaf = nil
            error("workspace animation update failed")
        end
        animation_changes = animation_changes + 1
        animations[animation.leaf] = animation
    end,
    get_active_monitor = function() return focused end,
    get_monitors = function() return outputs end,
    get_monitor = function(name)
        for _, m in ipairs(outputs) do if m.name == name then return m end end
    end,
    get_workspace = function(id)
        for _, ws in ipairs(spaces) do if ws.id == id then return ws end end
    end,
    get_workspaces = function() return spaces end,
    dsp = {workspace = {move = function(args) return args end}, event = function(name) return name end,
        window = {move = function(args) args.move_window = true; return args end},
        focus = function(args) return {focus = args.monitor} end},
    dispatch = function(args)
        if args == "lucid-desktop" then return end
        if args.focus then focused = hl.get_monitor(args.focus); return end
        if args.move_window then
            if args.follow ~= false then focused:set_workspace(args.workspace) end
            return true
        end
        hl.get_workspace(args.workspace).monitor = hl.get_monitor(args.monitor)
    end,
}
require("modules.animations")
local d = require("modules.desktop_workspaces")
local rules = {}
hl.gesture = function() end
hl.workspace_rule = function(rule) rules[#rules + 1] = rule end
dofile(root .. "/support/hypr/modules/gestures.lua")
assert(#rules == 0, "managed desktops must not inherit unbound numeric gesture rules")
d.configure(false)
dofile(root .. "/support/hypr/modules/gestures.lua")
assert(#rules == 6, "ordinary desktop mode keeps the existing gesture defaults")
d.configure(true)
local function ids(group)
    return table.concat(group.ids, ",")
end
local function assert_slide(output, style)
    assert(output.slide_in == style and output.slide_out == style, "expected a workspace transition with " .. style)
    for _, leaf in ipairs({"workspacesIn", "workspacesOut"}) do
        local animation = animations[leaf]
        assert(animation.style == "slide" and animation.enabled and animation.speed == 2.5
            and animation.bezier == "almostLinear", "the usual workspace animation must be restored")
    end
end
local initial_changes = animation_changes
d.step(right.name, 1)
assert(right.active_workspace.id == 9, "saved desktop order should determine the next desktop")
assert_slide(right, "slide")
assert(animation_changes == initial_changes, "matching direction must use the existing animation")
local new = assert(d.add(right.name))
assert(new == 2, "an empty persistent workspace ID can be reused")
local view = d.reconcile()
assert(ids(view.groups[1]) == "11,12" and ids(view.groups[2]) == "1,9,2",
    "new desktop must append and monitor groups must follow their coordinates")
assert(d.number(3) == 2 and d.display_number(right, 2) == 3, "numbered shortcuts must match visible order")
d.step(right.name, 1)
assert(right.active_workspace.id == 2)
assert_slide(right, "slide right")
d.focus_number(2)
assert(right.active_workspace.id == 9)
assert_slide(right, "slide left")
assert(d.activate_on(right.name, 2))
assert_slide(right, "slide right")
d.step(right.name, 1, true, true)
assert(right.active_workspace.id == 1)
assert_slide(right, "slide right")
d.step(right.name, -1, true, true)
assert(right.active_workspace.id == 2)
assert_slide(right, "slide left")
d.move_number(2)
assert(right.active_workspace.id == 9, "moving by number must still follow the window")
assert_slide(right, "slide left")
local before_drag = animation_changes
assert(d.move_window(right.name, 2, "0x123"))
assert(right.active_workspace.id == 9 and animation_changes == before_drag,
    "dragging a window must leave the current desktop and animation alone")
right.fail_switch = true
local ok, err = pcall(d.step_active, 1)
right.fail_switch = false
assert(not ok and err:find("workspace switch failed") and right.active_workspace.id == 9)
assert_slide(right, "slide right")
fail_animation_leaf = "workspacesOut"
d.step_active(1)
assert(right.active_workspace.id == 2)
assert_slide(right, "slide")

right.name = "DP-1"
right.x, left.x = 0, 1920
d.step("DP-4", 1) -- legacy bind is a side selector
assert(left.active_workspace.id == 12)
view = d.snapshot()
assert(ids(view.groups[1]) == "1,9,2", "new connector must retain the order")

d.snapshot()
left.enabled = false
for _, ws in ipairs(spaces) do if ws.monitor == left then ws.monitor = right end end
view = d.reconcile()
assert(ids(view.groups[1]) == "1,9,2,11,12", "all desktops must stay accessible on one display")
assert(not d.remove(right.name, 11), "an occupied desktop cannot be removed")
left.enabled = true
view = d.reconcile()
assert(ids(view.groups[2]) == "11,12" and hl.get_workspace(11).monitor == left,
    "reconnected group must regain the same workspace IDs and order")
assert(left.active_workspace.id == 12, "reconnected group must recover its last active desktop")
right:set_workspace(2)
assert(d.remove(right.name, 2), "empty active desktop can be removed safely")
assert(right.active_workspace.id == 9 and ids(d.snapshot().groups[1]) == "1,9")
assert_slide(right, "slide left")
package.loaded["modules.desktop_workspaces"] = nil
d = require("modules.desktop_workspaces")
assert(ids(d.snapshot().groups[1]) == "1,9", "desktop list must survive a module reload")

-- A remote save before the first local launch must preserve empty legacy
-- desktop IDs that Hyprland hasn't materialized yet.
local layout_path = os.getenv("HOME") .. "/.config/lucid/desktop-layout.json"
files[layout_path], files[layout_path .. ".legacy"] = nil, nil
local remote = monitor("hypr-rdp-1", "", 0)
remote:set_workspace(21)
outputs, focused = {remote}, remote
spaces = {{id = 21, monitor = remote, windows = 0}}
package.loaded["modules.desktop_workspaces"] = nil
d = require("modules.desktop_workspaces")
assert(d.add(remote.name) == 2, "remote allocation must reserve the pending legacy order")
package.loaded["modules.desktop_workspaces"] = nil
d = require("modules.desktop_workspaces")
outputs, focused = {left, right}, right
right:set_workspace(1)
left:set_workspace(11)
spaces = {{id = 1, monitor = right, windows = 1}, {id = 11, monitor = left, windows = 1}}
view = d.reconcile()
assert(ids(view.groups[2]) == "11,12", "physical migration must include legacy empty desktops after RDP")
assert(d.add(right.name) == 3, "physical groups cannot reuse an explicit remote desktop ID")
right:set_workspace(3)
view = d.snapshot()
local previous_right, previous_left = ids(view.groups[1]), ids(view.groups[2])
deny_writes = true
assert(not d.add(right.name), "an unsaved desktop must not be added")
assert(not d.remove(right.name, 3), "an unsaved removal must leave the active desktop intact")
assert(not d.assign(right.name, 11), "an unsaved assignment must not move windows")
assert(not d.split_evenly(), "an unsaved split must not move workspaces")
view = d.snapshot()
assert(view.error == "save" and ids(view.groups[1]) == previous_right and ids(view.groups[2]) == previous_left)
assert(right.active_workspace.id == 3 and hl.get_workspace(11).monitor == left)
deny_writes = false
assert(d.remove(right.name, 3) and not d.snapshot().error, "successful retry must clear the warning")

d.configure(false)
right:set_workspace(9)
local before_ordinary = animation_changes
d.step_active(1, true)
assert(right.active_workspace.id == 1 and animation_changes == before_ordinary,
    "ordinary workspace wrapping must use the configured animation")

local future = [[{"version":2,"groups":[]}]]
files[layout_path] = future
package.loaded["modules.desktop_workspaces"] = nil
d = require("modules.desktop_workspaces")
d.configure(true)
assert(not d.add(right.name) and files[layout_path] == future, "older clients must preserve future settings")
io.open = original_io
