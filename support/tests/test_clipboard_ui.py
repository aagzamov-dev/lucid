"""Headless checks for the clipboard launcher's QML actions."""
from pathlib import Path
import re
import shutil
import subprocess
import unittest


DOCKS = Path(__file__).resolve().parents[2] / "luciddocks"


def qml_function(file, name):
    match = re.search(rf"^    function {name}\([^\n]*\).*?^    }}", (DOCKS / file).read_text(), re.M | re.S)
    if not match:
        raise AssertionError(f"Missing {name}() in {file}")
    return match.group(0)


@unittest.skipUnless(shutil.which("node"), "node required")
class ClipboardLauncherTest(unittest.TestCase):
    def run_qml_js(self, file, function, script):
        subprocess.run(["node", "-e", qml_function(file, function) + script], check=True)

    def test_mouse_and_enter_actions_close_after_copy_or_paste(self):
        self.run_qml_js("Dock.qml", "activateResult", """
const assert = require('node:assert/strict');
const calls = [];
const Clip = {databaseId: 'db', paste: id => calls.push(['paste', id]), copy: id => calls.push(['copy', id])};
const dockWindow = {clipboardResultsDatabaseId: 'db', set menuOpen(value) { calls.push(['open', value]); }};
const resultsModel = {get: () => ({kind: 'clip', payload: '19', selectable: true})};
activateResult(0);
activateResult(0, true);
Clip.databaseId = 'replacement';
activateResult(0);
activateResult(0, true);
assert.deepEqual(calls, [['paste', '19'], ['open', false], ['copy', '19'], ['open', false]]);
""")

    def test_clipboard_open_captures_target_and_resets_before_refresh(self):
        self.run_qml_js("Dock.qml", "openClipboard", """
const assert = require('node:assert/strict');
const calls = [];
const Clip = {captureTarget: () => calls.push('capture'), refresh: () => calls.push('refresh')};
const launcherLoader = {item: {resetClipboard: () => calls.push('reset')}};
const dockWindow = {clipboardResultsDirty: true, rebuildResults: () => calls.push('rebuild')};
openClipboard();
assert.deepEqual(calls, ['capture', 'rebuild', 'reset', 'refresh']);
""")

    def test_refresh_tracks_navigated_entry_through_insertion(self):
        functions = "\n".join(qml_function(file, name) for file, name in [
            ("Dock.qml", "syncResults"), ("LauncherFace.qml", "beginClipboardRefresh"),
            ("LauncherFace.qml", "resultsChanged"), ("LauncherList.qml", "selectKey"),
        ])
        subprocess.run(["node", "-e", functions + """
const assert = require('node:assert/strict');
const row = key => ({key, kind: 'clip', payload: key, selectable: true});
let rows = ['A', 'B', 'C'].map(row);
const resultsModel = {
    get count() { return rows.length; }, get: i => rows[i],
    insert: (i, value) => rows.splice(i, 0, value), remove: (i, n) => rows.splice(i, n),
    move: (from, to) => rows.splice(to, 0, rows.splice(from, 1)[0]),
    set: (i, value) => rows[i] = value
};
const list = {
    get count() { return resultsModel.count; }, rowAt: resultsModel.get,
    currentIndex: 1, navigated: true, selectKey, ensureSelectable() {}
};
const resultList = list;
const clipPreview = {expanded: false};
const ListView = {Contain: 1};
const positions = [];
const view = {positionViewAtIndex: (index, mode) => positions.push([index, mode])};
const face = {clipRefreshSelection: null, clipEntryId: 'B', resultsRevision: 0,
              beginClipboardRefresh, resultsChanged, resetClipboard() { list.currentIndex = 0; }};
const launcherLoader = {item: face};
const dockWindow = {measure: () => 0};
syncResults(['X', 'A', 'B', 'C'].map(row), true, false);
assert.equal(rows[list.currentIndex].payload, 'B');
assert.deepEqual(positions, [[2, ListView.Contain]]);
assert.equal(face.clipRefreshSelection, null);
list.currentIndex = 0;
list.navigated = false;
syncResults(['Y', 'X', 'A', 'B', 'C'].map(row), true, false);
assert.equal(rows[list.currentIndex].payload, 'Y');
clipPreview.expanded = true;
syncResults(['Z', 'Y', 'X', 'A', 'B', 'C'].map(row), true, false);
assert.equal(rows[list.currentIndex].payload, 'Y');
list.currentIndex = 3;
list.navigated = true;
syncResults(['replacement-X', 'replacement-B'].map(row), true, true);
assert.equal(rows[list.currentIndex].payload, 'replacement-X');
"""], check=True)

    def test_delete_rejects_a_row_from_the_previous_database(self):
        self.run_qml_js("Dock.qml", "deleteResult", """
const assert = require('node:assert/strict');
const removed = [];
const Clip = {databaseId: 'db', remove: id => removed.push(id)};
const dockWindow = {clipboardResultsDatabaseId: 'db'};
const resultsModel = {get: () => ({kind: 'clip', payload: '19'})};
deleteResult(0);
Clip.databaseId = 'replacement';
deleteResult(0);
assert.deepEqual(removed, ['19']);
""")

    def test_pages_move_selection_and_viewport_eight_of_ten_rows(self):
        self.run_qml_js("LauncherList.qml", "page", """
const assert = require('node:assert/strict');
const ListView = {Beginning: 1, Contain: 2};
const list = {currentIndex: 7, viewport: 560, rowWidth: 200, rowSpacing: 0, count: 30,
              rowHeight: () => 56};
const scrollAnim = {stop() {}};
const positions = [];
const view = {contentY: 280, indexAt: (_x, y) => Math.floor(y / 56),
              positionViewAtIndex(index, mode) {
                  positions.push([index, mode]);
                  if (mode === ListView.Beginning) this.contentY = index * 56;
              }};
page(1);
assert.equal(list.currentIndex, 15);
assert.deepEqual(positions.slice(0, 2), [[13, ListView.Beginning], [15, ListView.Contain]]);
page(-1);
assert.equal(list.currentIndex, 7);
assert.deepEqual(positions.slice(2), [[5, ListView.Beginning], [7, ListView.Contain]]);
page(-1);
assert.equal(list.currentIndex, 0);
assert.deepEqual(positions.slice(4), [[0, ListView.Beginning], [0, ListView.Contain]]);
""")


if __name__ == "__main__":
    unittest.main()
