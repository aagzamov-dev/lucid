"""Clipboard tests use a private cliphist database and no Wayland connection."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]


@unittest.skipUnless(shutil.which("cliphist"), "requires cliphist")
class HistoryTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.cache = Path(temp.name)
        env = patch.dict(os.environ, HOME=temp.name, XDG_CACHE_HOME=temp.name,
                         XDG_CONFIG_HOME=temp.name, XDG_RUNTIME_DIR=temp.name)
        env.start()
        self.addCleanup(env.stop)
        version = subprocess.check_output(["cliphist", "version"], stderr=subprocess.STDOUT)
        self.assertIn(b"db-path\t" + os.fsencode(self.cache / "cliphist/db") + b"\n", version)

    def store(self, data):
        subprocess.run(["cliphist", "store"], input=data, check=True)

    def history(self, now):
        from luciddocks import cliphistory
        db, _ = cliphistory.paths()
        return cliphistory.history(self.cache / "lucid-clip", now, db, cliphistory.stamp(db))["listing"].encode()

    def test_expire_after_restart_and_remove_previews(self):
        self.store(b"old")
        self.store(b"also old")
        original = self.history(1)
        self.assertEqual(original, b"2\talso old\n1\told\n")
        previews = self.cache / "lucid-clip"
        previews.mkdir(exist_ok=True)
        for name in ["1", "full-2", "3", "unrelated"]:
            (previews / name).touch()
        self.store(b"recent")
        self.assertEqual(self.history(72 * 3600), b"3\trecent\n" + original)
        self.assertEqual(self.history(72 * 3600 + 1), b"3\trecent\n")
        self.assertEqual(subprocess.check_output(["cliphist", "list"]), b"3\trecent\n")
        self.assertEqual(sorted(p.name for p in previews.iterdir()), ["3", "unrelated"])

    def test_recopy_restarts_age_and_wipe_resets_history(self):
        self.store(b"one")
        self.history(1)
        self.store(b"one")
        self.assertEqual(self.history(200000), b"2\tone\n")
        self.assertEqual(self.history(300000), b"2\tone\n")
        subprocess.run(["cliphist", "wipe"], check=True)
        self.assertEqual(self.history(300001), b"")
        self.store(b"after wipe")
        self.assertTrue(self.history(300002).endswith(b"\tafter wipe\n"))
        self.assertTrue(self.history(500000).endswith(b"\tafter wipe\n"))

    def test_removed_database_drops_cached_previews_and_times(self):
        self.store(b"old")
        previews = self.cache / "lucid-clip"
        previews.mkdir()
        (previews / "1").touch()
        self.history(1)
        (self.cache / "cliphist/db").unlink()
        self.assertEqual(self.history(2), b"")
        self.assertFalse((previews / "1").exists())
        self.store(b"replacement")
        self.assertEqual(self.history(300000), b"1\treplacement\n")


    def test_refresh_unchanged_then_replace_database_with_same_id(self):
        self.store(b"same preview")
        previews = self.cache / "lucid-clip"
        previews.mkdir()
        with subprocess.Popen(["python3", "-S", ROOT / "luciddocks/cliphistory.py", previews],
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as proc:
            try:
                first = json.loads(proc.stdout.readline())
                self.assertEqual(first["listing"], "1\tsame preview\n")
                self.assertGreater(first["expires"], 0)
                proc.stdin.write("refresh\n")
                proc.stdin.flush()
                self.assertIsNone(json.loads(proc.stdout.readline()))
                for name in ["1", "full-1"]:
                    (previews / name).touch()
                (self.cache / "cliphist/db").rename(self.cache / "old-db")
                self.store(b"same preview")
                proc.stdin.write("refresh\n")
                proc.stdin.flush()
                replaced = json.loads(proc.stdout.readline())
                self.assertNotEqual(first["database"], replaced["database"])
                self.assertEqual(first["listing"], replaced["listing"])
                self.assertFalse(list(previews.iterdir()))
            finally:
                proc.stdin.close()


    @unittest.skipUnless(shutil.which("node"), "requires Node")
    def test_actions_reject_database_swap_before_refresh(self):
        self.store(b"original")
        db = self.cache / "cliphist/db"
        source = (ROOT / "Clip.qml").read_text()
        actions = source[source.index("    function historyCommand"):source.index("    Process {", source.index("    function writeClipboard"))]
        actions += source[source.index("    function pumpDeletes"):source.index("    // delegates ask")]
        script = """
const root = {databaseId:process.argv[1],available:true,deleteQueue:["1"],historyCommand};
const pasteTimer = {stop(){}}, copyProc = {}, deleteProc = {}, wipeProc = {};
writeClipboard("1",null);
pumpDeletes();
wipe();
console.log(JSON.stringify([deleteProc.command,copyProc.command,wipeProc.command]));
"""
        identity = f"{db.stat().st_dev}:{db.stat().st_ino}"
        commands = json.loads(subprocess.check_output(["node", "-e", actions+script, identity]))
        self.assertEqual(subprocess.run(commands[0]).returncode, 0)
        self.assertEqual(subprocess.check_output(["cliphist", "list"]), b"")
        db.rename(self.cache / "previous")
        self.store(b"replacement")
        # A failed guard must never invoke the real wl-copy.
        with patch.dict(os.environ, WAYLAND_DISPLAY="isolated-test-no-display"):
            for command in commands:
                self.assertEqual(subprocess.run(command).returncode, 75)
        self.assertEqual(subprocess.check_output(["cliphist", "list"]), b"1\treplacement\n")


class ClipboardStateTest(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"), "requires Node")
    def test_unchanged_list_does_not_rebuild(self):
        source = (ROOT / "Clip.qml").read_text()
        adopt = source[source.index("    function adopt("):source.index("    function copy(")]
        checks = """
const assert = require('node:assert/strict');
let parses = 0;
const root = {entries:[], thumbs:{}, fulls:{}, thumbQueue:[], parseList(text) {
    parses++; return [{id: text.split('\\t')[0]}];
}, dropThumbs(){}};
adopt('1\\tfirst');
const rows = root.entries;
adopt('1\\tfirst');
assert.strictEqual(root.entries, rows);
assert.strictEqual(parses, 1);
adopt('2\\tsecond');
assert.strictEqual(root.entries[0].id, '2');
root.thumbs = {'2':'old'}; root.fulls = {'2':'old'};
root.textId = '2'; root.textBody = 'old'; root.textReady = true;
adopt('2\\tsecond', 'new-db');
assert.deepEqual(root.thumbs, {});
assert.deepEqual(root.fulls, {});
assert.equal(root.textBody, '');
assert.equal(root.textReady, false);
"""
        subprocess.run(["node", "-e", adopt + checks], check=True)

    @unittest.skipUnless(shutil.which("node"), "requires Node")
    def test_paste_is_addressed_only_to_the_original_window(self):
        source = (ROOT / "Clip.qml").read_text()
        action = source.split("    function sendPaste()", 1)[-1].split("\n    }", 1)[0]
        checks = """
const assert = require('node:assert/strict');
const sent = [];
const root = {pasteTarget: {address:'abcd', wayland:{appId:'kitty'}}};
const Hyprland = {activeToplevel:{}, dispatch: command => sent.push(command)};
sendPaste();
assert.equal(sent.length, 0);
Hyprland.activeToplevel = root.pasteTarget;
sendPaste();
assert.match(sent[0], /address:0xabcd/);
assert.match(sent[0], /CTRL SHIFT/);
root.pasteTarget.wayland.appId = "firefox";
sendPaste();
assert.match(sent[1], /"CTRL"/);
root.pasteTarget.wayland.appId = "org.gnome.Terminal";
sendPaste();
assert.match(sent[2], /CTRL SHIFT/);
"""
        subprocess.run(["node", "-e", "function sendPaste()" + action + "\n}" + checks], check=True)

    @unittest.skipUnless(shutil.which("node"), "requires Node")
    def test_first_open_matches_wayland_focus_before_hyprland_event(self):
        source = (ROOT / "Clip.qml").read_text()
        capture = source[source.index("    function captureTarget("):source.index("    function paste(")]
        checks = """
const assert = require('node:assert/strict');
const root = {}, pasteTimer = {stop(){}};
const ToplevelManager = {activeToplevel: {}};
const expected = {wayland:ToplevelManager.activeToplevel};
const Hyprland = {activeToplevel:null, toplevels:{values:[{wayland:null}, expected]}};
captureTarget();
assert.equal(root.target, expected);
ToplevelManager.activeToplevel = null;
captureTarget();
assert.equal(root.target, null);
"""
        subprocess.run(["node", "-e", capture + checks], check=True)
