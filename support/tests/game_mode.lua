local apply = dofile("lucidbar/game_mode.lua")
local baseline = {
    ["animations.enabled"] = true, ["decoration.blur.enabled"] = true,
    ["decoration.shadow.enabled"] = false, ["decoration.rounding"] = 9,
    ["general.gaps_in"] = { 3, 4, 5, 6 }, ["general.gaps_out"] = { 12 },
    ["render.direct_scanout"] = 0, ["misc.render_unfocused_fps"] = 15,
}
local options, writes, fail = {}, 0, false
for k,v in pairs(baseline) do options[k] = v end
hl = {
    get_config = function(k) return options[k] end,
    config = function(values)
        for k,v in pairs(values) do
            assert(baseline[k] ~= nil, "unrelated setting: " .. k)
            options[k] = v
            writes = writes + 1
            if fail then fail = false; error("partial change") end
        end
    end,
}
local function restored()
    for k,v in pairs(baseline) do assert(options[k] == v, "not restored: " .. k) end
end
apply("off")
assert(writes == 0)
apply("idle")
assert(not options["animations.enabled"] and not options["decoration.blur.enabled"])
assert(options["render.direct_scanout"] == 0)
for _, key in ipairs({"general.gaps_in", "general.gaps_out", "decoration.rounding"}) do
    assert(options[key] == baseline[key])
end
apply("game")
assert(options["misc.render_unfocused_fps"] < 15)
assert(options["render.direct_scanout"] == 0)
apply("fullscreen")
assert(options["render.direct_scanout"] == 1)
local count = writes
apply("fullscreen")
assert(count == writes)
apply("idle")
assert(options["render.direct_scanout"] == 0 and options["misc.render_unfocused_fps"] == 15)
apply("off")
restored()
fail = true
assert(not pcall(apply, "fullscreen"))
restored()
apply("fullscreen")
fail = true
assert(not pcall(apply, "off"))
apply("off")
restored()
-- Upgrading while the previous built-in mode is active keeps its original
-- snapshot but also needs to record the new focus-only settings.
LucidGameMode = { ["animations.enabled"] = true, ["general.gaps_in"] = baseline["general.gaps_in"] }
options["animations.enabled"] = false
options["general.gaps_in"] = 0
apply("game")
apply("off")
restored()
