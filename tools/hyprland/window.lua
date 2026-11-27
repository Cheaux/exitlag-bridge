-- SPDX-License-Identifier: GPL-3.0-only
local M = {}
local scratchpad = "exitlag-bridge"
local workspace = "special:" .. scratchpad

local function find_window(pid)
    for _, window in ipairs(hl.get_windows()) do
        if window.class:lower() == "exitlag.exe" and window.title == "ExitLag"
            and window.workspace and (pid == nil or window.pid == pid) then
            return window
        end
    end
end

function M.is_hidden()
    local window = find_window()
    return window ~= nil and window.workspace.name == workspace and not window.workspace.visible
end

function M.show()
    local window = find_window()
    if not window then return false end
    if window.workspace.name == workspace and not window.workspace.visible then
        hl.dispatch(hl.dsp.workspace.toggle_special(scratchpad))
    end
    hl.dispatch(hl.dsp.focus({ window = window }))
    return true
end

function M.hide(pid)
    local window = find_window(pid)
    if not window then return end
    if window.workspace.name ~= workspace then
        hl.dispatch(hl.dsp.window.move({ window = window, workspace = workspace, follow = false }))
    else
        local active = hl.get_active_special_workspace()
        if active and active.name == workspace then
            hl.dispatch(hl.dsp.workspace.toggle_special(scratchpad))
        end
    end
end

return M
