-- The plugin applies the same multiplier to the wheel and each arrow repeat.
local M = {}

function M.scroll(direction)
    local plugin = hl.plugin.lucid_scroll
    return { ok = plugin ~= nil and plugin.scroll(direction) }
end

return M
