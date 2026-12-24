"""Offline WallpaperWaifu tests. All files are owned by a temporary home."""
import importlib.util
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
DOCKS = ROOT / "luciddocks"
REMOTE = "vehicles/night-car-live-wallpaper-42"
SOURCE = "WallpaperWaifu"
BASE = "https://wallpaperwaifu.com/"
THUMB = BASE + "wp-content/uploads/2026/11/night-car-thumb-350x233.jpg"
CLIP = b"\x1a\x45\xdf\xa3webm preview"
ORIGINAL = b"\0\0\0\x18ftypisomoriginal"
ROW = dict(remote=REMOTE, source=SOURCE, category="Vehicles", width=3840, height=2160, thumb=THUMB)
HTML = f'''<span data-wpc-total-found-posts="37"></span>
<article class="wall-grid-item category-vehicles resolutions-3840x2160">
<a href="{BASE}{REMOTE}/" title="Night Car Live Wallpaper"><img data-src="{THUMB}"></a></article>
<a href="{BASE}page/2/?s=night">2</a>'''


class WaifuTests(unittest.TestCase):
    def setUp(self):
        home = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, HOME=home, XDG_CACHE_HOME=home+"/cache", XDG_STATE_HOME=home+"/state"))
        self.enterContext(patch.object(sys, "path", [str(DOCKS), *sys.path]))
        self.home = Path(home)
        spec = importlib.util.spec_from_file_location("library", DOCKS / "wallpaper-library.py")
        self.module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.module)
        self.lib = self.module.Library()

    def test_search(self):
        import waifu
        filters = dict(provider=SOURCE, category="vehicles", q="night", atleast="2560x1440")
        with patch.object(waifu, "page_text", return_value=HTML) as fetch:
            result = self.lib.search_waifu(filters)
            self.assertEqual(result["error"], "")
            self.assertEqual(result["lastPage"], 2)
            self.assertIn("category_name=vehicles", fetch.call_args.args[0])
            row, = result["items"]
            self.assertEqual((row["remote"], row["thumb"], row["video"]), (REMOTE, THUMB, True))
            self.assertFalse(self.lib.search_waifu(filters | {"atleast": "5120x2880"})["items"])
            self.assertTrue(self.lib.search_waifu(filters | {"category": "../escape"})["error"])
        self.assertTrue(self.lib.download(SOURCE, "Vehicles", "../bad")["error"])
        self.assertTrue(self.lib.like(SOURCE, "Landscape", REMOTE)["error"])

    def test_preview_is_never_saved_as_original(self):
        import waifu
        def clip(remote, target, notify):
            target.write(CLIP)
            if notify:
                notify({"received": len(CLIP), "total": len(CLIP)})
        def original(remote, target, progress):
            target.write(ORIGINAL)
            return 3840, 2160
        events = []
        with patch.object(waifu, "preview", side_effect=clip) as previews, \
                patch.object(waifu, "download", side_effect=original) as downloads:
            preview = self.lib.preview(ROW, notify=events.append)
            self.assertEqual(preview["error"], "")
            self.assertTrue(events)
            self.assertEqual(Path(preview["path"]).read_bytes(), CLIP)
            self.assertEqual(self.lib.preview(ROW), preview)
            self.assertEqual(previews.call_count, 1)
            like = self.lib.like(SOURCE, "Vehicles", REMOTE, preview["path"])
            self.assertFalse(like["error"])
            saved = self.lib.download(SOURCE, "Vehicles", REMOTE)
            self.assertFalse(saved["error"])
            self.assertEqual(saved["width"], 3840)
            exported = self.lib.export_waifu(REMOTE, str(self.home))
            self.assertEqual(downloads.call_count, 1)
            for item in (like, saved, exported):
                self.assertEqual(Path(item["path"]).read_bytes(), ORIGINAL)
            self.assertTrue(self.lib.likes(shuffle_only=True)["items"][0]["video"])
            self.assertTrue(self.lib.list("Saved", "")["items"][0]["video"])
            self.assertFalse(self.lib.list("LocalPacks", "")["items"])
            history, = self.lib.history()["items"]
            self.assertEqual(self.lib.preview(history)["path"], saved["path"])
            self.assertFalse(self.lib.forget_preview(history["historyKey"])["error"])
            self.assertFalse(Path(preview["path"]).exists())
            self.assertTrue(Path(saved["path"]).exists())

    def test_invalid_urls_and_bad_media(self):
        import waifu
        with patch.object(waifu, "page_text", return_value='<script>{"src":"https://example.com/evil.webm"}</script>'):
            self.assertTrue(self.lib.preview(ROW)["error"])
        with patch.object(waifu, "download", side_effect=ValueError("Transfer failed")):
            self.assertTrue(self.lib.like(SOURCE, "Vehicles", REMOTE)["error"])
            self.assertTrue(self.lib.export_waifu(REMOTE, str(self.home))["error"])
            self.assertFalse(self.lib.list("Saved", "")["items"])
            self.assertFalse(self.lib.likes()["items"])
            self.assertFalse(list(self.home.rglob("*.mp4")))

    def test_progress_and_interrupted_transfers(self):
        import waifu
        events = []
        data = io.BytesIO(b"PROGRESS 1 3\nPROGRESS 3 3\n3\nabc")
        target = io.BytesIO()
        waifu.transfer(data, target, lambda done, total: events.append((done, total)))
        self.assertEqual(events, [(1, 3), (3, 3)])
        self.assertEqual(target.getvalue(), b"abc")
        for broken in (b"3\nab", b"1000000000\n", b"PROGRESS 9 2\n", b"0\n"):
            with self.assertRaises(ValueError):
                waifu.transfer(io.BytesIO(broken), io.BytesIO(), None)

    def test_clip_validation_and_replay(self):
        import waifu
        detail = '{"src":"/wp-content/uploads/preview/2026/night-car-preview.webm"}'
        for body in (b"not a video", CLIP[:-1], CLIP):
            response = io.BytesIO(body)
            response.headers = {"Content-Length": str(len(CLIP))}
            with patch.object(waifu, "page_text", return_value=detail), patch.object(waifu, "open_public", return_value=response):
                reply = self.lib.preview(ROW)
            if body == CLIP:
                self.assertEqual(Path(reply["path"]).read_bytes(), CLIP)
            else:
                self.assertTrue(reply["error"])
                self.assertFalse(self.lib.history()["items"])
        with patch.object(waifu, "page_text", side_effect=AssertionError):
            self.assertEqual(self.lib.preview(ROW), reply)

    def test_export_without_saving_or_overwriting(self):
        import waifu
        name = waifu.card(REMOTE)["name"]
        (self.home / name).write_bytes(b"personal")
        def original(remote, target, progress):
            target.write(ORIGINAL)
            return 3840, 2160
        with patch.object(waifu, "download", side_effect=original):
            reply = self.lib.export_waifu(REMOTE, str(self.home))
        self.assertEqual(Path(reply["path"]).read_bytes(), ORIGINAL)
        self.assertEqual((self.home / name).read_bytes(), b"personal")
        self.assertFalse(self.lib.list("Saved", "")["items"])
        self.assertFalse(self.lib.likes()["items"])
