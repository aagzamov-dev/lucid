-- Evaluated in Hyprland so snapshots survive a shell restart. A compositor
-- reload drops this state along with its live overrides, then Lucid reapplies.
local visuals = {
    ["animations.enabled"] = false,
    ["decoration.blur.enabled"] = false,
    ["decoration.shadow.enabled"] = false,
}
local scanout, background = "render.direct_scanout", "misc.render_unfocused_fps"

local function snapshot()
    -- Earlier versions only saved desktop effects. Keep their originals.
    local saved = LucidGameMode or {}
    for key in pairs(visuals) do
        if saved[key] == nil then saved[key] = hl.get_config(key) end
        assert(saved[key] ~= nil, "Cannot read " .. key)
    end
    if saved[scanout] == nil then saved[scanout] = hl.get_config(scanout) end
    if saved[background] == nil then saved[background] = hl.get_config(background) end
    assert(saved[scanout] ~= nil and type(saved[background]) == "number", "Missing render options")
    return saved
end

return function(profile)
    if profile == "off" then
        if LucidGameMode then
            -- Keep the original values until a complete restore succeeds.
            hl.config(LucidGameMode)
            LucidGameMode, LucidGameProfile = nil, nil
        end
        return
    end
    if profile == LucidGameProfile then return end

    local saved = snapshot()
    local changes = LucidGameMode and {} or visuals
    -- Only windows that request unfocused rendering use this cap. Never
    -- increase an existing lower cap or modify a monitor's refresh rate.
    changes[background] = profile == "idle" and saved[background] or math.min(5, saved[background])
    changes[scanout] = profile == "fullscreen" and 1 or saved[scanout]
    local ok, err = pcall(hl.config, changes)
    if not ok then
        hl.config(saved)
        LucidGameMode, LucidGameProfile = nil, nil
        error(err)
    end
    LucidGameMode, LucidGameProfile = saved, profile
end
