local M = {}
local workspace = "special:lucid-minimized"

function M.hide()
    local window = hl.get_active_window()
    if not window or window.pinned or not window.workspace or window.workspace.name == workspace then
        return
    end

    hl.dispatch(hl.dsp.window.move({ window = window, workspace = workspace, follow = false }))
end

function M.restore(address, output)
    if type(address) ~= "string" or not address:match("^0x%x+$") then return end
    local monitor = hl.get_monitor(output)
    if not monitor or not monitor.enabled or monitor.is_mirror or not monitor.active_workspace then
        return
    end

    local window = hl.get_window("address:" .. address)
    if not window or not window.workspace or window.workspace.name ~= workspace then return end

    hl.dispatch(hl.dsp.window.move({ window = window, workspace = monitor.active_workspace, follow = true }))
end

return M
