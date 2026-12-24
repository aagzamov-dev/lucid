"""Mouse-only Stage dispatch checks. No desktop connection or window switching."""
import json
from pathlib import Path
import re
import shutil
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[2]


def qml_function(name):
    source = (ROOT / "StageManager.qml").read_text()
    match = re.search(r"    function " + re.escape(name) + r"\([^\n]*\).*?\n    }", source, re.S)
    if not match:
        raise AssertionError("Missing Stage mouse click helper " + name)
    return match.group(0)


@unittest.skipUnless(shutil.which("node") and shutil.which("lua"), "node and lua required")
class PreviewClickTest(unittest.TestCase):
    def click_command(self, address="ABC"):
        state = (ROOT / "lucidstage/StageState.js").read_text().replace(".pragma library", "")
        code = state + "\n" + qml_function("activatePreviewClick") + "\n"
        code += "const calls=[]; const root={enabled:true,address:address,switching:(...a)=>{},call:(...a)=>calls.push(a)};\n"
        code += "activatePreviewClick('DP-4'," + json.dumps(address) + "); process.stdout.write(JSON.stringify(calls));"
        calls = json.loads(subprocess.check_output(["node", "-e", code], text=True))
        return calls

    def test_mouse_handler_only_uses_cursor_guard(self):
        layer = (ROOT / "lucidstage/StageLayer.qml").read_text()
        self.assertIn("onClicked: StageManager.activatePreviewClick(stageWindow.modelData.name, tile.appAddress)", layer)
        self.assertIn("Accessible.onPressAction: StageManager.activate(stageWindow.modelData.name, tile.appAddress)", layer)
        calls = self.click_command()
        self.assertEqual(len(calls), 1)
        self.assertIs(calls[0][1], True)
        self.assertIn("activate('0xabc')", calls[0][0])
        self.assertEqual(self.click_command("0xabc'); unsafe()"), [])

    def test_cursor_setting_restores_after_all_activation_outcomes(self):
        command = self.click_command()[0][0]
        for previous in [False, True]:
            for outcome in ["success", "false", "error", "nested"]:
                with self.subTest(previous=previous, outcome=outcome):
                    setting = str(previous).lower()
                    lua = '''local setting=PREVIOUS
local calls=0
hl={get_config=function(key) assert(key=="cursor.no_warps"); return setting end,config=function(values) setting=values["cursor.no_warps"] end}
package.loaded["modules.stage_manager"]={activate=function(value)
 assert(value=="0xabc" and setting==true,"activation must run with warps disabled")
 calls=calls+1
 if OUTCOME=="error" then error("activation failed") end
 if OUTCOME=="false" then return false end
 if OUTCOME=="nested" then local old=hl.get_config("cursor.no_warps");hl.config({["cursor.no_warps"]=true});hl.config({["cursor.no_warps"]=old}) end
 return true
end}
local ok=pcall(function()
COMMAND
end)
assert(setting==PREVIOUS,"original cursor policy must be restored")
assert(calls==1,"only the chosen activation runs")
assert(ok==(OUTCOME~="error"),"controller error propagation is preserved")
'''.replace("PREVIOUS", setting).replace("OUTCOME", json.dumps(outcome)).replace("COMMAND", command)
                    subprocess.run(["lua", "-"], input=lua, text=True, check=True)

    def test_enabling_exception_restores_previous_policy(self):
        command = self.click_command()[0][0]
        lua = '''local setting=false
local called=false
hl={get_config=function() return setting end,config=function(values) setting=values["cursor.no_warps"];if setting then error("enable failed after changing policy") end end}
package.loaded["modules.stage_manager"]={activate=function() called=true end}
assert(not pcall(function()
COMMAND
end))
assert(setting==false and called==false,"failed guard must restore policy and never activate")
'''.replace("COMMAND", command)
        subprocess.run(["lua", "-"], input=lua, text=True, check=True)

    def test_normal_dispatch_and_pending_raw_flag(self):
        code = qml_function("call") + '''
const root={pending:'',pendingRaw:false};const dispatcher={running:false};const commandLimit={restart:()=>{}};
call('heartbeat()');if(dispatcher.command[2]!=="require('modules.stage_manager').heartbeat()")throw Error('ordinary call changed');
dispatcher.running=true;call('local cursorGuard=true',true);if(root.pending!=='local cursorGuard=true'||root.pendingRaw!==true)throw Error('click scope lost while queued');
'''
        subprocess.run(["node", "-e", code], check=True)


if __name__ == "__main__":
    unittest.main()
