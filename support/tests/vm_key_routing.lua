-- Run with lua support/tests/vm_key_routing.lua from the repository root.
package.path = "support/hypr/?.lua;" .. package.path
local json = require("modules.json")
local home = os.tmpname()
os.remove(home)
assert(os.execute(("mkdir -p %q"):format(home .. "/.config/lucid")))

local getenv = os.getenv
os.getenv = function(name)
    if name == "HOME" or name == "XDG_RUNTIME_DIR" then return home end
    return getenv(name)
end

local function save(name, value)
    local file = assert(io.open(home .. "/.config/lucid/" .. name, "w"))
    assert(file:write(json.encode(value)))
    file:close()
end

local function test()
    local binds, executed = {}, {}
    local window = { class = "Virt-manager", title = "Test Windows VM console" }
    hl = {
        get_active_window = function() return window end,
        bind = function(keys, action, opts) binds[keys] = { action = action, opts = opts } end,
        dsp = { exec_cmd = function(command) return command end },
        dispatch = function(command)
            executed[#executed + 1] = command
            return { ok = command ~= "already-auto-consuming" }
        end,
    }
    save("keybinds.json", { binds = {
        { id = "special-comms", keys = "F7", cmd = "telegram" },
        { id = "desktop-step-a", keys = "ALT + A", cmd = "previous" },
        { id = "files-f4", keys = "F4", cmd = "files" },
        { id = "drag", keys = "SUPER + mouse:272", cmd = "mouse", opts = { mouse = true } },
        { id = "conditional", keys = "F8", cmd = "already-auto-consuming", opts = { auto_consuming = true } },
    } })
    local function load_binds()
        binds = {}
        dofile("support/hypr/modules/binds.lua")
    end
    local cfg = {
        windowClass = "virt-manager",
        titleContains = "Windows VM console",
        hostBindings = { "special-comms", "desktop-step-a" },
    }

    load_binds()
    assert(binds.F4.action == "files", "a stock install leaves shortcuts alone")
    save("vm-keys.json", cfg)
    load_binds()
    assert(binds.F4.opts.auto_consuming and binds.F4.action().ok == false,
        "a normal app shortcut passes through when the VM has focus")
    assert(#executed == 0, "the guest shortcut does not start a host app")
    assert(binds.F7.action == "telegram", "a remapped Telegram shortcut stays on the host")
    assert(binds["ALT + A"].action == "previous", "the workspace shortcut stays on the host")
    assert(binds["SUPER + mouse:272"].action == "mouse", "mouse bindings stay on the host")

    window.title = "Virtual Machine Manager"
    assert(binds.F4.action().ok and executed[#executed] == "files",
        "the manager window uses host keys")
    assert(binds.F8.action().ok == false, "existing auto-consuming results are preserved")

    cfg.titleContains = ""
    save("vm-keys.json", cfg)
    load_binds()
    assert(binds.F4.action == "files", "an invalid profile cannot capture all shortcuts")
end

local ok, message = xpcall(test, debug.traceback)
os.execute(("rm -rf -- %q"):format(home))
assert(ok, message)
print("VM key routing passed")
