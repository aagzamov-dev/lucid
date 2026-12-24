"""Pure Stage state checks. This never connects to a running desktop."""
import pathlib
import shutil
import subprocess
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]


@unittest.skipUnless(shutil.which("node"), "node is required for the QML JavaScript state check")
class StageStateTest(unittest.TestCase):
    def test_invalid_state_and_addresses_are_rejected(self):
        source = (ROOT / "lucidstage/StageState.js").read_text().replace(".pragma library", "")
        checks = r'''
const assert = require('node:assert/strict');
const valid = {version:1,desktops:[{id:1,monitor:'DP-1',windows:[{address:'0xabc',at:[-1920,0],size:[800,600]}]}]};
assert.equal(validState(valid),true);
assert.equal(validState({version:2,desktops:[]}),false);
assert.equal(validState({version:1,desktops:[{id:1,monitor:'DP-1',windows:[{address:'0xabc',at:[0,0],size:[0,600]}]}]}),false);
assert.equal(validState({version:1,desktops:[{id:1,monitor:'DP-1',windows:[{address:'bad;lua()',at:[0,0],size:[800,600]}]}]}),false);
assert.equal(validState({version:1,desktops:[{id:1,monitor:'DP-1',windows:[{address:'0xabc',at:[NaN,0],size:[800,600]}]}]}),false);
assert.equal(address('ABC'),'0xabc');
assert.equal(address("0xabc'); bad()"),'');
assert.equal(validState({version:1,desktops:[]}),true);
'''
        subprocess.run(["node", "-e", source + checks], check=True, cwd=ROOT)


    def test_preview_updates_preserve_capture_delegates(self):
        source = (ROOT / "lucidstage/StageState.js").read_text().replace(".pragma library", "")
        checks = r'''
const assert = require('node:assert/strict');
const rows = [];
let changes = 0;
const model = {
 get count() { return rows.length; }, get(i) { return rows[i]; },
 insert(i,v) { rows.splice(i,0,{...v}); changes++; },
 remove(i) { rows.splice(i,1); changes++; },
 move(a,b) { rows.splice(b,0,...rows.splice(a,1)); changes++; },
 setProperty(i,k,v) { rows[i][k]=v; changes++; }
};
const windows = [{address:'0xa',class:'A',title:'One'},{address:'0xb',class:'B',title:'Two'}];
syncPreviews(model,windows);
const first = rows[0], second = rows[1];
changes=0;
syncPreviews(model,windows);
assert.equal(changes,0,'identical published state does not rebuild captures');
syncPreviews(model,[windows[1],windows[0]]);
assert.equal(rows[0],second); assert.equal(rows[1],first);
syncPreviews(model,[{...windows[1],title:'Updated'},windows[0]]);
assert.equal(rows[0],second); assert.equal(rows[0].appTitle,'Updated');
syncPreviews(model,[windows[0]]);
assert.equal(rows.length,1); assert.equal(rows[0],first);
'''
        subprocess.run(["node", "-e", source + checks], check=True, cwd=ROOT)


if __name__ == "__main__":
    unittest.main()
