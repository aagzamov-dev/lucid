package.path = "support/hypr/?.lua;" .. package.path
local open = io.open
io.open = function() return nil end -- never read the real session preferences
local remote = { name = "hypr-rdp", enabled = true, active_workspace = {id=2} }
local right = {name="DP-4", enabled=false, active_workspace={id=1}, x=1920}
local left = {name="HDMI-A-2", enabled=false, active_workspace={id=11}, x=0}
function right:set_workspace(id) self.active_workspace = {id=id} end
function left:set_workspace(id) self.active_workspace = {id=id} end
local function place(id)
    return {id=id, monitor=remote, windows=1}
end
local workspaces = {place(2),place(11),place(15),{name="special:comms"}}
local events = {}
function remote:set_workspace(id) self.active_workspace = place(id) end
hl = {
    dsp = {event = function(name) return name end},
    dispatch = function(event) events[#events + 1] = event end,
    get_active_monitor=function() return remote end,
    get_monitors=function() return {remote, right, left} end,
    get_monitor=function() return remote end,
    get_workspace=function() return nil end,
    get_workspaces=function() return workspaces end,
}
local desktops = require("modules.desktop_workspaces")
io.open = open
desktops.step_active(1)
assert(remote.active_workspace.id == 11, "remote scroll should reach the other monitor's desktop")
desktops.step_active(-1)
assert(remote.active_workspace.id == 2)

hl.get_monitor = function(name)
    if name == "DP-4" then return right end
    if name == remote.name then return remote end
end
desktops.step("DP-4", 1)
assert(remote.active_workspace.id == 11, "Alt+W should step on the active RDP output")
desktops.step("DP-4", -1)
assert(remote.active_workspace.id == 2, "Alt+Q should step back on the RDP output")
desktops.step("HDMI-A-2", 1)
assert(remote.active_workspace.id == 2, "left-display bindings must stay unchanged")
right.enabled, left.enabled, remote.enabled = true, true, false
workspaces = {{id=1, monitor=right, windows=1}, {id=2, monitor=right, windows=1},
              {id=11, monitor=left, windows=1}}
hl.get_active_monitor = function() return left end
assert(#events == 0, "focused workspace changes already notify the shell")
desktops.step("DP-4", 1)
assert(right.active_workspace.id == 2, "Alt+W should target the right display again after disconnect")
assert(events[1] == "lucid-desktop", "the unfocused monitor must notify the shell")
desktops.step("DP-4", 1)
assert(#events == 1, "no notification when already at the last desktop")
desktops.step("DP-4", -1)
assert(right.active_workspace.id == 1)
