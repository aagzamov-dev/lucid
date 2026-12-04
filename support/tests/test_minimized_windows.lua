local hidden = { name = "special:lucid-minimized", special = true }
local desktop = { id = 12 }
local output = { name = "HDMI-A-2", enabled = true, active_workspace = desktop }
local first = { workspace = desktop }
local second = { workspace = desktop }
local active = first
local windows = {
    ["address:0x1"] = first,
    ["address:0x2"] = second,
}
local moves = {}

hl = {
    get_active_window = function() return active end,
    get_window = function(address) return windows[address] end,
    get_monitor = function(name) return name == output.name and output or nil end,
    dsp = { window = { move = function(move) return move end } },
    dispatch = function(move)
        moves[#moves + 1] = move
        move.window.workspace = move.workspace == hidden.name and hidden or desktop
    end,
}

local minimized = dofile("support/hypr/modules/minimized.lua")
minimized.hide()
assert(first.workspace == hidden and moves[1].follow == false)
active = second
minimized.hide()
assert(second.workspace == hidden and #moves == 2)

minimized.restore("0x2", "HDMI-A-2")
assert(second.workspace == desktop and first.workspace == hidden)
assert(moves[3].workspace == desktop and moves[3].follow == true)

minimized.restore("0x2", "HDMI-A-2")
minimized.restore("0x1", "removed-output")
minimized.restore("0xdead", "HDMI-A-2")
minimized.restore("0x1; invalid", "HDMI-A-2")
active = { pinned = true, workspace = desktop }
minimized.hide()
assert(#moves == 3, "Invalid or stale requests must leave windows alone")
