-- Exercise the actual callbacks, including the result Hyprland uses for pass-through.
package.path = "support/hypr/?.lua;" .. package.path
local json = require("modules.json")
local file = assert(io.open("support/hypr/keybinds.json"))
local defaults = json.decode(file:read("a"))
file:close()
hl = { plugin = {} }
local count = 0
for _, bind in ipairs(defaults.binds) do
    if bind.id == "scroll-fast-up" or bind.id == "scroll-fast-down" then
        count = count + 1
        local action = assert(load("return " .. bind.lua))()
        assert(bind.opts.auto_consuming, "Alt arrows must pass through when scrolling fails")
        assert(action().ok == false, "missing plugin must leave the shortcut to the app")
        local direction = bind.id == "scroll-fast-up" and -1 or 1
        hl.plugin.lucid_scroll = { scroll = function(step)
            assert(step == direction)
            return false
        end }
        assert(action().ok == false, "no pointer target must leave the shortcut to the app")
        hl.plugin.lucid_scroll.scroll = function(step) return step == direction end
        assert(action().ok == true, "successful scrolling must consume the shortcut")
        hl.plugin.lucid_scroll = nil
    end
end
assert(count == 2)
print("Accelerated arrow routing passed")
