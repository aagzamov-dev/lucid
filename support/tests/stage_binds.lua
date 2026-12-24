-- Isolated float binding routing. No compositor connection or user files.
package.path = "support/hypr/?.lua;" .. package.path
local json = require("modules.json")
local temporary = os.tmpname()
os.remove(temporary)
assert(os.execute(("mkdir -p %q"):format(temporary .. "/.config/lucid")))
local getenv = os.getenv
os.getenv = function(name)
    if name == "HOME" or name == "XDG_RUNTIME_DIR" then return temporary end
    return getenv(name)
end
local function save(name, value)
    local file = assert(io.open(temporary .. "/.config/lucid/" .. name, "w"))
    file:write(json.encode(value)); file:close()
end
local keys, dispatched, maximized = {}, {}, 0
local window = {class="test",title="Document"}
local stage_owned = false
hl = {
    get_active_window=function() return window end,
    bind=function(chord, action) keys[chord]=action end,
    dispatch=function(action) dispatched[#dispatched+1]=action; return {ok=true} end,
    dsp={window={
        float=function(args) return {kind="float",args=args} end,
        resize=function(args) return {kind="resize",args=args} end,
    },exec_cmd=function(command) return command end},
}
local function test()
    local data={binds={{id="float",keys="SUPER + W",type="lua",lua='function() hl.dispatch(hl.dsp.window.float({action="toggle"})) hl.dispatch(hl.dsp.window.resize({x=1366,y=768})) end'}}}
    save("keybinds.json",data)
    package.loaded["modules.stage_manager"]={
        manages=function(item) return item==window and stage_owned end,
        toggle_maximize=function(item) assert(item==window); maximized=maximized+1; return true end,
    }
    dofile("support/hypr/modules/binds.lua")
    keys["SUPER + W"]()
    assert(#dispatched==2 and dispatched[1].kind=="float" and dispatched[2].args.x==1366,"outside Stage runs the entire existing custom action")
    stage_owned=true
    assert(keys["SUPER + W"]())
    assert(maximized==1 and #dispatched==2,"Stage routes to windowed maximize without the original tiling/resize action")
    save("vm-keys.json",{windowClass="test",titleContains="Guest",hostBindings={}})
    window.title="Guest console"
    dofile("support/hypr/modules/binds.lua")
    assert(keys["SUPER + W"]().ok==false and maximized==1,"VM keyboard routing still precedes Stage routing")
    local file=assert(io.open(temporary .. "/.config/lucid/keybinds.json"))
    assert(file:read("*a")==json.encode(data),"routing does not edit the user's binding file")
    file:close()
end
local ok,message=xpcall(test,debug.traceback)
os.getenv=getenv
os.execute(("rm -rf -- %q"):format(temporary))
assert(ok,message)
print("Stage binding routing passed")
