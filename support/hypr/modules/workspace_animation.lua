local M = {}
local leaves = {"workspacesIn", "workspacesOut"}
local configured = false

local function apply_style(leaf, style)
    hl.animation({leaf = leaf, enabled = true, speed = 2.5, bezier = "almostLinear", style = style})
end

function M.configure()
    for _, leaf in ipairs(leaves) do apply_style(leaf, "slide") end
    configured = true
end

function M.with_direction(direction, action, ...)
    if not configured then return action(...) end
    local style = direction > 0 and "slide right" or "slide left"
    local applied = true
    for _, leaf in ipairs(leaves) do
        if not pcall(apply_style, leaf, style) then
            applied = false
            break
        end
    end

    -- Hyprland picks both slide offsets during the switch. Restore its usual
    -- style before returning, even when the switch itself fails.
    local result
    if applied then result = table.pack(pcall(action, ...)) end
    for _, leaf in ipairs(leaves) do pcall(apply_style, leaf, "slide") end
    if not applied then return action(...) end
    if not result[1] then error(result[2], 0) end
    return table.unpack(result, 2, result.n)
end

return M
