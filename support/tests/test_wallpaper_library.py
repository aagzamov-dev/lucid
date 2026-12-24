"""Wallpaper gallery tests with isolated storage and no network connection."""

import http.client
import importlib.util
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import urllib.error
import urllib.parse
import xml.etree.ElementTree as ET


SCRIPT = Path(__file__).resolve().parents[2] / "luciddocks/wallpaper-library.py"
OS = "OS Wallpapers"
JOAO = "Joao Wallpapers"
DOWNLOADED = "Downloaded"
OS_PATH = "wallpapers/Space/A B.jpg"
OS_OTHER = "wallpapers/Cars/Nested/Same.jpg"
JOAO_PATH = "Space/A B.jpg"
IMAGE = b"test image"
COMMIT = "a" * 40
TREE = "b" * 40


class Response(io.BytesIO):
    def __init__(self, url, data):
        super().__init__(data)
        self.url = url

    def geturl(self):
        return self.url


class WallpaperLibraryTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.home = Path(temporary.name)
        self.env = {**os.environ, "HOME": str(self.home),
                    "XDG_CACHE_HOME": str(self.home / "cache"),
                    "XDG_STATE_HOME": str(self.home / "state")}
        self.root = self.home / "Pictures/wallpapers/Downloaded"

    def test_scanned_file_trash_protects_active_changed_and_outside_files(self):
        module = self.load_library()
        lib = module.Library()
        folder = self.home / "my wallpapers"
        folder.mkdir()
        image = folder / "a picture.jpg"
        image.write_bytes(IMAGE)
        scan = subprocess.check_output(["bash", SCRIPT.with_name("wallpaper-thumbs.sh"), folder],
                                       env=self.env, text=True)
        identity = scan.rstrip("\n").split("\t")[6]
        request = dict(source="Local", path=str(image), folder=str(folder), identity=identity, protect="")
        with patch.object(module.subprocess, "run") as move:
            for bad in (dict(protect=str(image)), dict(folder=str(self.home)), dict(identity="")):
                self.assertTrue(lib.trash(request | bad)["error"])
            image.write_bytes(IMAGE + b"new")
            self.assertTrue(lib.trash(request)["error"])
            image.unlink()
            image.symlink_to(SCRIPT)
            self.assertTrue(lib.trash(request)["error"])
            move.assert_not_called()
            image.unlink()
            image.write_bytes(IMAGE)
            request["identity"] = module.trash_identity(image.stat())
            move.side_effect = OSError("No Trash")
            self.assertTrue(lib.trash(request)["error"])
            self.assertTrue(image.exists())
            move.side_effect = lambda args, **kw: Path(args[-1]).rename(self.home / "trashed")
            self.assertEqual(lib.trash(request)["count"], 1)
            self.assertFalse(image.exists())

    def test_individual_pack_trash_preserves_replaced_file_and_sibling(self):
        module = self.load_library()
        lib = module.Library()
        lib.download(OS, "Space", OS_PATH)
        lib.download(OS, "Cars", OS_OTHER)
        cards = lib.list("LocalPacks", "")["items"]
        self.assertEqual(len(cards), 2)
        for card in cards:
            card["identity"] = card["trashIdentity"]
        path = Path(cards[0]["path"])
        info = path.stat()
        path.write_bytes(b"x" * info.st_size)
        os.utime(path, ns=(info.st_atime_ns, info.st_mtime_ns))
        with patch.object(module.subprocess, "run", side_effect=lambda args, **kw:
                          Path(args[-1]).rename(self.home / "trashed")) as move:
            self.assertTrue(lib.trash(cards[0])["error"])
            self.assertTrue(lib.trash(cards[1] | {"path": str(path)})["error"])
            move.assert_not_called()
            self.assertEqual(lib.trash(cards[1])["count"], 1)
        self.assertTrue(path.is_file())
        self.assertEqual(len(lib.records()), 1)

    def test_cli_lists_downloaded_offline_and_reports_json(self):
        result = subprocess.run(["python3", SCRIPT, "list", DOWNLOADED, ""],
                                env=self.env, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), {"items": [], "error": ""})

    def test_export_cached_preview_with_numbered_names_preserves_existing_files(self):
        library = self.load_library().Library()
        preview = library.preview({"source": OS, "category": "Space", "remote": OS_PATH})
        self.assertEqual(preview["error"], "")
        folder = self.home / "Custom Wallpapers"
        folder.mkdir()
        protected = self.home / "personal.jpg"
        protected.write_bytes(b"personal image")
        (folder / "Moon.jpg").symlink_to(protected)
        (folder / "Moon (2).jpg").write_bytes(b"existing image")

        result = subprocess.run(["python3", SCRIPT, "export", preview["path"], folder, "Moon.png"],
                                env=self.env, capture_output=True, text=True, check=True)
        exported = folder / "Moon (3).jpg"
        self.assertEqual(json.loads(result.stdout), {"error": "", "path": str(exported)})
        self.assertEqual(exported.read_bytes(), IMAGE)
        self.assertEqual(exported.stat().st_mode & 0o777, 0o600)
        self.assertEqual(protected.read_bytes(), b"personal image")
        self.assertTrue((folder / "Moon.jpg").is_symlink())
        self.assertEqual((folder / "Moon (2).jpg").read_bytes(), b"existing image")
        self.assertEqual(len(library.history()["items"]), 1)
        self.assertFalse(self.root.exists())

    def test_export_local_video_and_report_invalid_requests(self):
        library = self.load_library().Library()
        source = self.home / "Moon.MP4"
        source.write_bytes(b"video")
        folder = self.home / "exports"
        folder.mkdir()
        unsupported = self.home / "notes.txt"
        unsupported.write_text("personal notes")
        special = self.home / "special.jpg"
        os.mkfifo(special)
        for original, destination, name in [
            ("Moon.MP4", folder, "Moon"),
            (source, "exports", "Moon"),
            (source, self.home / "missing", "Moon"),
            (source, folder, "../Moon"),
            (source, folder, ".."),
            (unsupported, folder, "Moon"),
            (special, folder, "Moon"),
        ]:
            with self.subTest(original=original, destination=destination, name=name):
                reply = library.export(str(original), str(destination), name)
                self.assertTrue(reply["error"])
                self.assertEqual(reply["path"], "")
                self.assertEqual(list(folder.iterdir()), [])

        exported = folder / "Moon.MP4"
        self.assertEqual(library.export(str(source), str(folder), "Moon"), {"error": "", "path": str(exported)})
        self.assertEqual(exported.read_bytes(), b"video")
        self.assertFalse(library.state.exists())

    def test_export_cleans_up_after_interrupted_copy(self):
        module = self.load_library()
        source = self.home / "Moon.jpg"
        source.write_bytes(IMAGE)
        folder = self.home / "exports"
        folder.mkdir()

        def partial_copy(source_file, target):
            target.write(source_file.read(1))
            raise OSError("disk full")

        with patch.object(module.shutil, "copyfileobj", side_effect=partial_copy):
            result = module.Library().export(str(source), str(folder), "Moon")
        self.assertTrue(result["error"])
        self.assertEqual(result["path"], "")
        self.assertEqual(list(folder.iterdir()), [])

    def test_preview_history_deduplicates_and_removes_entries_without_touching_local_files(self):
        image = self.home / "first.jpg"
        video = self.home / "second.mp4"
        thumb = self.home / "second-thumb.jpg"
        for path in (image, video, thumb):
            path.write_bytes(IMAGE)
        def command(*args, row=None):
            result = subprocess.run(["python3", SCRIPT, *args], env=self.env,
                                    input=json.dumps(row) + "\n" if row else "",
                                    capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            return json.loads(result.stdout)
        image_row = {"source": "Local", "path": str(image)}
        video_row = {"source": "Local", "path": str(video), "thumb": str(thumb), "video": True}
        self.assertEqual(command("preview", row=image_row)["path"], str(image))
        self.assertEqual(command("preview", row=video_row)["path"], str(thumb))
        self.assertEqual(command("preview", row=image_row)["path"], str(image))
        first, second = command("history")["items"]
        self.assertEqual((first["path"], second["path"]), (str(image), str(video)))
        self.assertEqual(command("forget", first["historyKey"])["error"], "")
        remaining, = command("history")["items"]
        self.assertEqual(remaining["path"], str(video))
        self.assertEqual(command("forget", "--all")["error"], "")
        self.assertEqual(command("history")["items"], [])
        self.assertTrue(all(path.is_file() for path in (image, video, thumb)))

    def test_apply_like_export_and_pack_share_preview_originals(self):
        module = self.load_library()
        lib = module.Library()
        for source, remote in ((OS, OS_PATH), (JOAO, JOAO_PATH)):
            row = dict(source=source, category="Space", remote=remote)
            path = Path(lib.preview(row)["path"])
            self.assertEqual(lib.preview(row)["path"], str(path))
            calls = self.raw_calls.copy()
            with patch.object(module, "clone_or_copy", wraps=module.clone_or_copy) as clone:
                liked = lib.like(source, "Space", remote)
                installed = lib.download(source, "Space", remote)
                exported = lib.export(str(path), str(self.home), "custom.jpg")
                self.assertEqual(self.raw_calls, calls)
                self.assertEqual(clone.call_count, 3)
            copies = [Path(r["path"]) for r in (liked, installed, exported)]
            self.assertEqual(len({f.stat().st_ino for f in [*copies, path]}), 4)
            self.assertEqual(lib.remove(source, "Space", installed["path"])["count"], 0)
            lib.remove(source, "Space")
            lib.download(source, "Space")
            self.assertEqual(self.raw_calls[lib.history()["items"][0]["url"]], 1)
            lib.forget_preview("", clear=True)
            self.assertFalse(path.exists())
            self.assertTrue(all(f.read_bytes() == IMAGE for f in copies))

    def test_cached_github_single_download_offline_and_revision_change(self):
        module = self.load_library()
        lib = module.Library()
        row = dict(source=OS, category="Space", remote=OS_PATH)
        cached = lib.preview(row)
        self.assertFalse(cached["error"])
        catalog = lib.cache / "os-wallpapers.json"
        self.assertTrue(catalog.exists())
        old = catalog.read_text()
        catalog.unlink()
        self.bad_catalog = True
        requests = self.api_calls.copy()
        self.assertEqual(lib.download(OS, "Space", OS_PATH)["error"], "")
        self.assertEqual(self.api_calls, requests)
        self.assertEqual(sum(self.raw_calls.values()), 1)
        lib.remove(OS, "Space")
        catalog.write_text(old.replace(COMMIT, "b" * 40))
        self.assertNotEqual(lib.preview(row)["path"], cached["path"])
        self.assertEqual(sum(self.raw_calls.values()), 2)
        self.assertEqual(lib.download(OS, "Space", OS_PATH)["error"], "")
        self.assertEqual(sum(self.raw_calls.values()), 2)

    def test_inflight_preview_shared_by_like_and_download(self):
        lib = self.load_library().Library()
        started, finish = threading.Event(), threading.Event()
        fetch = lib.write_download
        def gated(*args):
            started.set()
            self.assertTrue(finish.wait(3))
            return fetch(*args)
        with patch.object(lib, "write_download", side_effect=gated) as transfers, ThreadPoolExecutor(3) as workers:
            preview = workers.submit(lib.preview, dict(source=OS, category="Space", remote=OS_PATH))
            self.assertTrue(started.wait(3))
            download = workers.submit(lib.download, OS, "Space", OS_PATH)
            like = workers.submit(lib.like, OS, "Space", OS_PATH)
            finish.set()
            for job in (preview, download, like):
                self.assertEqual(job.result(timeout=5)["error"], "")
            self.assertEqual(transfers.call_count, 1)

    def test_reject_expired_changed_or_replaced_cache(self):
        module = self.load_library()
        lib = module.Library()
        row = dict(source=OS, category="Space", remote=OS_PATH)
        for failure in ("expired", "replaced", "truncated"):
            original = Path(lib.preview(row)["path"])
            if failure == "expired":
                with closing(sqlite3.connect(lib.history_state / "history.sqlite3")) as db, db:
                    db.execute("UPDATE history SET seen=0")
            elif failure == "replaced":
                original.unlink()
                original.symlink_to(__file__)
            else:
                original.write_bytes(b"x")
            calls = sum(self.raw_calls.values())
            result = lib.download(OS, "Space", OS_PATH)
            self.assertEqual(result["error"], "")
            self.assertEqual(sum(self.raw_calls.values()), calls + 1)
            self.assertEqual(Path(result["path"]).read_bytes(), IMAGE)
            lib.remove(OS, "Space")
            lib.forget_preview("", clear=True)

    def test_remote_preview_cache_reuses_file_then_expires(self):
        module = self.load_library()
        lib = module.Library()
        row = {"source": OS, "category": "Space", "remote": OS_PATH, "url": "https://untrusted.test"}
        with patch.object(module.time, "time", return_value=1000000):
            events = []
            preview = lib.preview(row, notify=events.append)
            self.assertEqual(preview["error"], "")
            self.assertEqual(events[-1], {"received": len(IMAGE), "total": len(IMAGE)})
            image = Path(preview["path"])
            self.assertEqual(image.read_bytes(), IMAGE)
            self.assertEqual(image.stat().st_mode & 0o777, 0o600)
            fetched = sum(self.raw_calls.values())
            self.assertEqual(module.Library().preview(row)["path"], str(image))
            self.assertEqual(sum(self.raw_calls.values()), fetched)
            saved, = lib.history()["items"]
            self.assertEqual((saved["path"], saved["previewPath"]), ("", str(image)))
        with patch.object(module.time, "time", return_value=1000000 + 7 * 86400):
            self.assertEqual(module.Library().history()["items"], [])
        self.assertFalse(image.exists())
        self.assertFalse(self.root.exists())

    def test_preview_cache_evicts_older_images_without_removing_history(self):
        module = self.load_library()
        lib = module.Library()
        with patch.object(module, "PREVIEW_CACHE_LIMIT", len(IMAGE)):
            first = lib.preview({"source": OS, "category": "Space", "remote": OS_PATH})
            second = lib.preview({"source": JOAO, "category": "Space", "remote": JOAO_PATH})
            self.assertEqual((first["error"], second["error"]), ("", ""))
            self.assertFalse(Path(first["path"]).exists())
            self.assertTrue(Path(second["path"]).is_file())
            newest, oldest = lib.history()["items"]
            self.assertEqual((newest["previewPath"], oldest["previewPath"]), (second["path"], ""))

    def test_history_refreshes_download_paths_and_recovers_interrupted_cache(self):
        lib = self.load_library().Library()
        local = self.home / "personal.jpg"
        local.write_bytes(IMAGE)
        self.assertEqual(lib.preview({"source": "Local", "path": str(local)})["error"], "")
        preview = lib.preview({"source": OS, "category": "Space", "remote": OS_PATH})
        cached = Path(preview["path"])
        orphan = cached.parent / ("1" * 32 + ".jpg")
        orphan.write_bytes(IMAGE)
        stage = cached.parent / (".lucid-" + "1" * 16 + ".part")
        stage.write_bytes(IMAGE)
        local.unlink()
        saved = lib.download(OS, "Space", OS_PATH)
        row, = lib.history()["items"]
        self.assertEqual((row["path"], row["previewPath"]), (saved["path"], str(cached)))
        self.assertFalse(orphan.exists())
        self.assertFalse(stage.exists())
        self.assertEqual(lib.forget_preview(row["historyKey"])["error"], "")
        self.assertFalse(cached.exists())
        self.assertTrue(Path(saved["path"]).is_file())

    def test_existing_order_and_shuffle_choices_survive_restart(self):
        module = self.load_library()
        lib = module.Library()
        def like(name):
            original = self.home / name
            original.write_bytes(IMAGE)
            response = lib.like("Local", "", "", str(original))
            self.assertEqual(response["error"], "")
            return response["likeKey"]

        z = like("z.jpg")
        a = like("a.jpg")
        with closing(sqlite3.connect(lib.database)) as db, db:
            for column in ("added_ns", "shuffle_enabled"):
                if column in {row[1] for row in db.execute("PRAGMA table_info(likes)")}:
                    db.execute("ALTER TABLE likes DROP COLUMN " + column)

        def command(*args):
            return json.loads(subprocess.check_output(["python3", SCRIPT, *args], env=self.env))

        def keys(*args):
            return [item["likeKey"] for item in command("likes", *args)["items"]]

        self.assertCountEqual(keys("--shuffle"), [a, z])
        self.assertEqual(command("set-shuffle", a, "off")["count"], 1)
        self.assertTrue(command("set-shuffle", z, "invalid")["error"])
        self.assertTrue(command("set-shuffle", "unknown", "on")["error"])
        b = like("b.jpg")
        y = like("y.jpg")
        self.assertEqual(keys(), [y, b, a, z])
        self.assertCountEqual(keys("--shuffle"), [y, b, z])
        self.assertEqual([c["shuffleEnabled"] for c in lib.likes()["items"]], [True, True, False, True])
        self.assertEqual(command("set-shuffle", a, "on")["count"], 1)
        self.assertCountEqual(keys("--shuffle"), keys())

    def test_clone_attempt_and_unsupported_filesystem_fallback(self):
        module = self.load_library()
        lib = module.Library()
        original = self.home / "file.jpg"
        original.write_bytes(IMAGE)
        with patch.object(module.fcntl, "ioctl", side_effect=OSError(95, "Unsupported")) as clone:
            result = lib.like("Local", "", "", str(original))
        clone.assert_called_once()
        self.assertFalse(result["error"])
        original.write_bytes(b"changed")
        self.assertEqual(Path(result["path"]).read_bytes(), IMAGE)
        self.assertEqual(lib.unlike(result["likeKey"])["count"], 1)
        self.assertEqual(original.read_bytes(), b"changed")

    def test_cli_likes_local_video_once_and_unlikes_only_the_managed_copy(self):
        def command(*args):
            result = subprocess.run(["python3", SCRIPT, *args], env=self.env,
                                    capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            return json.loads(result.stdout)

        original = self.home / "personal.mp4"
        original.write_bytes(b"original video")
        self.assertEqual(command("likes"), {"items": [], "error": ""})
        liked = command("like", "Local", "", "", "--local", original)
        self.assertEqual((liked["count"], liked["error"], liked["likeKey"]), (1, "", str(original)))
        copy = Path(liked["path"])
        self.assertEqual(copy.stat().st_mode & 0o777, 0o600)
        self.assertEqual(copy.parent, self.root.parent / "Liked")
        self.assertNotEqual(original.stat().st_ino, copy.stat().st_ino)
        repeated = command("like", "Local", "", "", "--local", original)
        self.assertEqual((repeated["count"], repeated["path"]), (0, str(copy)))
        self.assertEqual(list(copy.parent.iterdir()), [copy])
        card, = command("likes")["items"]
        self.assertEqual((card["path"], card["likeKey"], card["video"]), (str(copy), str(original), True))
        alias = self.home / "active.mp4"
        alias.symlink_to(copy)
        self.assertTrue(command("unlike", card["likeKey"], "--protect", alias)["error"])
        self.assertTrue(copy.is_file())
        self.assertEqual(command("unlike", card["likeKey"])["count"], 1)
        self.assertFalse(copy.exists())
        self.assertEqual(original.read_bytes(), b"original video")

    def test_likes_github_directly_and_prefers_existing_downloads(self):
        lib = self.load_library().Library()
        liked = lib.like(OS, "Space", OS_PATH)
        self.assertEqual(liked["error"], "")
        self.assertEqual(liked["likeKey"], f"{OS}/{OS_PATH}")
        self.assertEqual(Path(liked["path"]).read_bytes(), IMAGE)
        self.assertFalse(self.root.exists())
        self.assertEqual(sum(self.raw_calls.values()), 1)
        original = Path(lib.download(JOAO, "Space", JOAO_PATH)["path"])
        self.assertEqual(lib.like(JOAO, "Space", JOAO_PATH)["error"], "")
        self.assertEqual(sum(self.raw_calls.values()), 2)
        card, = [item for item in lib.likes()["items"] if item["source"] == JOAO]
        self.assertNotEqual(card["path"], str(original))
        lib.unlike(card["likeKey"])
        self.assertEqual(original.read_bytes(), IMAGE)

    def test_likes_cached_remote_offline_and_preserves_replacements(self):
        lib = self.load_library().Library()
        cached = self.home / "cached.jpg"
        cached.write_bytes(IMAGE)
        liked = lib.like(OS, "Space", OS_PATH, str(cached))
        self.assertFalse(self.api_calls)
        self.assertFalse(self.raw_calls)
        copy = Path(liked["path"])
        copy.write_bytes(b"edited")
        self.assertEqual(lib.unlike(liked["likeKey"])["count"], 1)
        self.assertEqual(copy.read_bytes(), b"edited")
        liked = lib.like(OS, "Space", OS_PATH, str(cached))
        replacement = Path(liked["path"])
        self.assertNotEqual(replacement, copy)
        replacement.unlink()
        replacement.symlink_to(cached)
        self.assertEqual(lib.unlike(liked["likeKey"])["count"], 1)
        self.assertTrue(replacement.is_symlink())
        self.assertEqual(cached.read_bytes(), IMAGE)

    def test_likes_do_not_follow_a_replaced_liked_directory(self):
        lib = self.load_library().Library()
        original = self.home / "picture.jpg"
        original.write_bytes(IMAGE)
        liked = lib.like("Local", "", "", str(original))
        copy = Path(liked["path"])
        external = self.home / "personal-pictures"
        copy.parent.rename(external)
        copy.parent.symlink_to(external, target_is_directory=True)
        self.assertEqual(lib.likes()["items"], [])
        lib.unlike(liked["likeKey"])
        self.assertTrue(lib.like("Local", "", "", str(original))["error"])
        self.assertEqual((external / copy.name).read_bytes(), IMAGE)

    def load_library(self):
        spec = importlib.util.spec_from_file_location("wallpaper_library", SCRIPT)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        self.module = module
        env = patch.dict(os.environ, self.env)
        env.start()
        self.addCleanup(env.stop)
        self.api_calls = Counter()
        self.raw_calls = Counter()
        self.bad_catalog = False
        self.slow_downloads = None
        self.short_downloads = set()
        self.interrupted_downloads = set()
        self.image = IMAGE
        network = patch.object(module.urllib.request.OpenerDirector, "open",
                               side_effect=self.open_url)
        network.start()
        self.addCleanup(network.stop)
        return module

    def open_url(self, request, **kwargs):
        url = request.full_url
        if url.startswith("https://api.github.com/"):
            self.api_calls[url] += 1
            if self.bad_catalog:
                raise OSError("offline")
            if url.endswith("/commits/main"):
                return Response(url, json.dumps({"sha": COMMIT, "commit": {
                    "tree": {"sha": TREE}}}).encode())
            os_repo = "/Tcode-Motion/os-wallpapers/" in url
            images = [OS_PATH, OS_OTHER, "outside/ignored.jpg", "wallpapers/Space/../bad.jpg",
                      "wallpapers/Space/readme.md"] if os_repo else [JOAO_PATH, "root.jpg", "assets/banner.png"]
            tree = [{"type": "blob", "mode": "100644", "path": name, "size": len(self.image)}
                    for name in images]
            tree += [{"type": "blob", "mode": "120000", "path": "wallpapers/Space/link.jpg",
                      "size": 10}, {"type": "blob", "mode": "100644", "path": "wallpapers/Space/empty.png",
                                    "size": 0}]
            return Response(url, json.dumps({"truncated": False, "tree": tree}).encode())
        self.assertTrue(url.startswith("https://raw.githubusercontent.com/"), url)
        self.raw_calls[url] += 1
        if self.slow_downloads is not None:
            self.slow_downloads.wait(timeout=3)
        if url in self.interrupted_downloads:
            raise http.client.IncompleteRead(b"partial data", 25)
        return Response(url, b"short" if url in self.short_downloads else self.image)

    def test_catalog_filters_uses_pinned_urls_and_falls_back_when_offline(self):
        lib = self.load_library().Library()
        listed = lib.list(OS, "")
        self.assertEqual(listed["error"], "")
        self.assertEqual([(item["category"], item["remote"]) for item in listed["items"]],
                         [("Cars", OS_OTHER), ("Space", OS_PATH)])
        card = listed["items"][1]
        self.assertTrue(card["url"].endswith(f"/{COMMIT}/wallpapers/Space/A%20B.jpg"))
        self.assertEqual((card["path"], card["thumb"], card["size"]), ("", "", len(IMAGE)))
        self.assertEqual(lib.list(OS, "Space")["items"], [card])
        self.assertEqual(sum(self.api_calls.values()), 2)
        self.assertFalse(self.raw_calls)
        self.assertEqual([item["remote"] for item in lib.list(JOAO, "")["items"]], [JOAO_PATH])
        self.bad_catalog = True
        recalled = lib.list(OS, "Space", refresh=True)
        self.assertEqual(recalled["items"], [card])
        self.assertTrue(recalled["error"])

    def test_concurrent_pack_preserves_successes_and_redownloads_only_missing(self):
        lib = self.load_library().Library()
        catalog = lib.list(OS, "")["items"]
        short_url = catalog[0]["url"]
        self.short_downloads.add(short_url)
        self.slow_downloads = threading.Barrier(2)
        result = lib.download(OS, "")
        self.assertEqual(result["count"], 1)
        self.assertTrue(result["error"])
        self.assertEqual([entry["remote"] for entry in lib.list(DOWNLOADED, "")["items"]],
                         [OS_PATH])
        self.assertFalse(list(self.root.rglob("*.part")))
        self.slow_downloads = None
        self.short_downloads.clear()
        self.assertEqual(lib.download(OS, "")["count"], 1)
        self.assertEqual(self.raw_calls[catalog[1]["url"]], 1)
        self.assertEqual(len(lib.list(DOWNLOADED, "")["items"]), 2)

    def test_remove_preserves_personal_modified_and_active_pictures(self):
        lib = self.load_library().Library()
        selected = lib.download(OS, "Space", OS_PATH)
        self.assertEqual(selected["count"], 1)
        original = Path(selected["path"])
        self.assertEqual(original.read_bytes(), IMAGE)
        other = Path(lib.download(JOAO, "Space", JOAO_PATH)["path"])
        personal = original.with_name("Personal.jpg")
        personal.write_bytes(b"personal")
        active_link = self.home / "current.jpg"
        active_link.symlink_to(original)
        self.assertEqual(lib.remove(DOWNLOADED, "Space", str(active_link))["count"], 1)
        self.assertTrue(original.exists())
        self.assertFalse(other.exists())
        original.write_bytes(b"edited personal copy")
        self.assertEqual(lib.remove(OS, "")["count"], 0)
        self.assertEqual(original.read_bytes(), b"edited personal copy")
        self.assertEqual(personal.read_bytes(), b"personal")
        self.assertEqual(lib.list(DOWNLOADED, "")["items"], [])
        collision = lib.download(OS, "Space", OS_PATH)
        self.assertTrue(collision["error"])
        self.assertEqual(original.read_bytes(), b"edited personal copy")

    def test_interrupted_transfer_leaves_a_retryable_download(self):
        lib = self.load_library().Library()
        url = lib.list(OS, "Space")["items"][0]["url"]
        self.interrupted_downloads.add(url)
        result = lib.download(OS, "Space", OS_PATH)
        self.assertEqual(result["count"], 0)
        self.assertTrue(result["error"])
        self.assertFalse(list(self.root.rglob("*.part")))
        self.interrupted_downloads.clear()
        self.assertEqual(lib.download(OS, "Space", OS_PATH)["count"], 1)

    @unittest.skipUnless(shutil.which("magick"), "requires ImageMagick")
    def test_download_persists_thumbnail_and_dimensions_for_offline_listing(self):
        module = self.load_library()
        self.image = b"P6\n3 2\n255\n" + b"\x00\x00\xff" * 6
        lib = module.Library()
        result = lib.download(OS, "Space", OS_PATH)
        self.assertEqual(result["error"], "")
        self.assertEqual((result["width"], result["height"]), (3, 2))
        item = module.Library().list(DOWNLOADED, "")["items"][0]
        self.assertEqual((item["width"], item["height"]), (3, 2))
        thumb = Path(item["thumb"])
        self.assertTrue(thumb.read_bytes().startswith(b"\xff\xd8\xff"))
        self.assertEqual(lib.remove(OS, "")["count"], 1)
        self.assertFalse(thumb.exists())
        self.assertEqual(lib.download(OS, "Space")["count"], 1)
        self.assertTrue(thumb.exists())

    def test_download_and_remove_do_not_follow_symlinked_categories(self):
        lib = self.load_library().Library()
        original = Path(lib.download(OS, "Space", OS_PATH)["path"])
        actual_category = self.home / "personal-pictures"
        original.parent.rename(actual_category)
        original.parent.symlink_to(actual_category, target_is_directory=True)
        self.assertEqual(lib.list(DOWNLOADED, "")["items"], [])
        self.assertEqual(lib.remove(OS, "Space")["count"], 0)
        self.assertTrue(lib.download(OS, "Space", OS_PATH)["error"])
        self.assertEqual((actual_category / original.name).read_bytes(), IMAGE)
        self.assertTrue(original.parent.is_symlink())

    def test_recovers_both_legacy_tables_after_device_change_offline(self):
        module = self.load_library()
        lib = module.Library()
        original = self.home / "original.jpg"
        original.write_bytes(IMAGE)
        liked = lib.like("Local", "", "", str(original))
        downloaded = lib.download(OS, "Space", OS_PATH)
        self.assertEqual(liked["error"], "")
        self.assertEqual(downloaded["error"], "")
        liked_path, download_path = Path(liked["path"]), Path(downloaded["path"])

        with closing(sqlite3.connect(lib.database)) as db, db:
            for table in ("likes", "downloads"):
                columns = {column[1] for column in db.execute(f"PRAGMA table_info({table})")}
                for column in ("fsid", "digest"):
                    if column in columns:
                        db.execute(f"ALTER TABLE {table} DROP COLUMN {column}")

        network_calls = self.api_calls.copy(), self.raw_calls.copy()
        self.assertEqual([item["path"] for item in lib.likes()["items"]], [str(liked_path)])
        self.assertEqual([item["path"] for item in lib.list(DOWNLOADED, "")["items"]], [str(download_path)])
        with closing(sqlite3.connect(lib.database)) as db, db:
            db.execute("UPDATE likes SET device=device+1")
            db.execute("UPDATE downloads SET device=device+1")

        self.assertEqual(lib.likes()["items"], [])
        self.assertEqual(lib.list(DOWNLOADED, "")["items"], [])
        self.assertEqual(lib.recover(), {"likes": 1, "downloads": 1, "skipped": 0, "error": ""})
        self.assertEqual(lib.recover(), {"likes": 0, "downloads": 0, "skipped": 0, "error": ""})
        restarted = module.Library()
        self.assertEqual([item["path"] for item in restarted.likes()["items"]], [str(liked_path)])
        self.assertEqual([item["path"] for item in restarted.list(DOWNLOADED, "")["items"]], [str(download_path)])
        self.assertEqual(liked_path.read_bytes(), IMAGE)
        self.assertEqual(download_path.read_bytes(), IMAGE)
        self.assertEqual((self.api_calls, self.raw_calls), network_calls)

        active_alias = self.home / "active.jpg"
        active_alias.symlink_to(liked_path)
        self.assertEqual(restarted.unlike(liked["likeKey"], str(active_alias))["count"], 0)
        active_alias.unlink()
        active_alias.symlink_to(download_path)
        self.assertEqual(restarted.remove(DOWNLOADED, "", str(active_alias))["count"], 0)
        self.assertTrue(liked_path.is_file())
        self.assertTrue(download_path.is_file())
        self.assertEqual(restarted.unlike(liked["likeKey"])["count"], 1)
        self.assertEqual(restarted.remove(DOWNLOADED, "")["count"], 1)
        self.assertFalse(liked_path.exists())
        self.assertFalse(download_path.exists())
        self.assertEqual(original.read_bytes(), IMAGE)

    def test_recovery_skips_unverified_legacy_and_keeps_stable_filesystem_identity(self):
        lib = self.load_library().Library()
        original = self.home / "original.jpg"
        original.write_bytes(IMAGE)
        liked = lib.like("Local", "", "", str(original))
        downloaded = lib.download(OS, "Space", OS_PATH)
        self.assertEqual(liked["error"], "")
        self.assertEqual(downloaded["error"], "")
        liked_path, download_path = Path(liked["path"]), Path(downloaded["path"])
        liked_path.unlink()
        liked_path.symlink_to(original)
        with closing(sqlite3.connect(lib.database)) as db, db:
            db.execute("UPDATE likes SET fsid=NULL, digest=NULL, device=device+1")
            db.execute("UPDATE downloads SET fsid='0'")

        self.assertEqual(lib.recover(), {"likes": 0, "downloads": 0, "skipped": 1, "error": ""})
        self.assertEqual(lib.likes()["items"], [])
        self.assertEqual(lib.list(DOWNLOADED, "")["items"], [])
        lib.unlike(liked["likeKey"])
        self.assertEqual(lib.remove(DOWNLOADED, "")["count"], 0)
        self.assertTrue(liked_path.is_symlink())
        self.assertEqual(original.read_bytes(), IMAGE)
        self.assertEqual(download_path.read_bytes(), IMAGE)

    def test_removal_detects_content_change_with_same_size_inode_and_mtime(self):
        lib = self.load_library().Library()
        original = self.home / "original.jpg"
        original.write_bytes(IMAGE)
        liked = lib.like("Local", "", "", str(original))
        downloaded = lib.download(OS, "Space", OS_PATH)
        self.assertEqual(liked["error"], "")
        self.assertEqual(downloaded["error"], "")
        liked_path, download_path = Path(liked["path"]), Path(downloaded["path"])
        edited = b"x" * len(IMAGE)
        for path in (liked_path, download_path):
            before = path.stat()
            path.write_bytes(edited)
            os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns))
            after = path.stat()
            self.assertEqual((after.st_ino, after.st_size, after.st_mtime_ns),
                             (before.st_ino, before.st_size, before.st_mtime_ns))

        lib.unlike(liked["likeKey"])
        self.assertEqual(lib.remove(DOWNLOADED, "")["count"], 0)
        self.assertEqual(liked_path.read_bytes(), edited)
        self.assertEqual(download_path.read_bytes(), edited)

    @unittest.skipUnless(shutil.which("magick"), "requires ImageMagick")
    def test_files_and_liked_thumbnail_survive_device_renumbering(self):
        module = self.load_library()
        lib = module.Library()
        original = self.home / "original.jpg"
        original.write_bytes(b"P6\n3 2\n255\n" + b"\x00\x00\xff" * 6)
        self.assertEqual(lib.like("Local", "", "", str(original))["error"], "")
        card, = lib.likes()["items"]
        self.assertTrue(card["thumb"])
        self.assertTrue(Path(card["thumb"]).is_file())
        self.assertEqual(lib.download(OS, "Space", OS_PATH)["error"], "")
        downloaded = lib.list(DOWNLOADED, "")["items"]
        file_stat = module.file_stat
        descriptor_stat = os.fstat

        def after_reboot(info):
            if info is None:
                return None
            fields = ("st_mode", "st_ino", "st_mtime_ns", "st_size")
            return SimpleNamespace(st_dev=info.st_dev + 1, **{field: getattr(info, field) for field in fields})

        with (patch.object(module, "file_stat", side_effect=lambda *args: after_reboot(file_stat(*args))),
              patch.object(os, "fstat", side_effect=lambda fd: after_reboot(descriptor_stat(fd)))):
            restarted = module.Library()
            self.assertEqual(restarted.likes()["items"], [card])
            self.assertEqual(restarted.list(DOWNLOADED, "")["items"], downloaded)
            again = restarted.like("Local", "", "", card["path"])
            self.assertEqual((again["count"], again["likeKey"], again["path"], again["error"]),
                             (0, card["likeKey"], card["path"], ""))


class WallhavenTests(unittest.TestCase):
    ID = "ab12cd"
    URL = f"https://w.wallhaven.cc/full/ab/wallhaven-{ID}.jpg"
    THUMB = f"https://th.wallhaven.cc/lg/ab/{ID}.jpg"
    IMAGE = b"\xff\xd8\xfffixture"
    load_library = WallpaperLibraryTests.load_library

    def setUp(self):
        WallpaperLibraryTests.setUp(self)
        self.requests = []
        self.collection_public = True
        self.image_data = {"id": self.ID, "path": self.URL, "thumbs": {"large": self.THUMB},
                           "category": "anime", "purity": "sfw", "file_size": len(self.IMAGE),
                           "dimension_x": 3840, "dimension_y": 2160}

    def test_wallhaven_rejects_rating_overrides_and_unverified_originals(self):
        lib = self.load_library().Library()
        for filters in ({"purity": "010"}, {"q": "city purity:111"}, {"q": "city rating%3aexplicit"}):
            self.assertTrue(lib.search_wallhaven(filters)["error"])
        self.assertFalse(self.requests)
        self.image_data["purity"] = "unverified"
        path = self.home / "arbitrary.jpg"
        path.write_bytes(self.IMAGE)
        row = dict(source="Wallhaven", category="Anime", remote=self.ID, path=str(path))
        self.assertTrue(lib.preview(row)["error"])
        self.assertTrue(lib.like("Wallhaven", "Anime", self.ID)["error"])
        self.assertTrue(lib.download("Wallhaven", "Anime", self.ID)["error"])
        self.assertTrue(all(request.full_url != self.URL for request in self.requests))

    def test_like_reuses_verified_saved_bytes_instead_of_supplied_path(self):
        lib = self.load_library().Library()
        self.assertEqual(lib.download("Wallhaven", "Anime", self.ID)["error"], "")
        path = self.home / "other.jpg"
        path.write_bytes(b"unrelated image")
        self.requests.clear()
        liked = lib.like("Wallhaven", "Anime", self.ID, str(path))
        self.assertEqual(liked["error"], "")
        self.assertEqual(Path(liked["path"]).read_bytes(), self.IMAGE)
        self.assertEqual(path.read_bytes(), b"unrelated image")
        self.assertFalse(self.requests)

    def test_liked_original_can_be_previewed_offline(self):
        lib = self.load_library().Library()
        liked = lib.like("Wallhaven", "Anime", self.ID)
        self.assertEqual(liked["error"], "")
        self.requests.clear()
        reply = lib.preview(dict(source="Wallhaven", category="Anime", remote=self.ID))
        self.assertEqual(reply["error"], "")
        self.assertEqual(reply["path"], liked["path"])
        self.assertFalse(self.requests)

    def test_progress_and_retry_replace_only_the_cached_original(self):
        lib = self.load_library().Library()
        row = {"source": "Wallhaven", "category": "Anime", "remote": self.ID}
        events = []
        first = lib.preview(row, notify=events.append)
        self.assertEqual(events[-1], {"received": len(self.IMAGE), "total": len(self.IMAGE)})
        events.clear()
        self.assertEqual(lib.preview(row, notify=events.append), first)
        self.assertFalse(events)
        retried = lib.preview(row, notify=events.append, retry=True)
        self.assertNotEqual(first["path"], retried["path"])
        self.assertEqual(Path(retried["path"]).read_bytes(), self.IMAGE)
        self.assertEqual(len(lib.history()["items"]), 1)

    def test_old_wallhaven_likes_need_verified_rating_without_history(self):
        lib = self.load_library().Library()
        liked = lib.like("Wallhaven", "Anime", self.ID)
        self.assertTrue(lib.likes(shuffle_only=True)["items"])
        with closing(sqlite3.connect(lib.database)) as db, db:
            db.execute("UPDATE likes SET konachan_purity=NULL")
        self.assertFalse(lib.likes(shuffle_only=True)["items"])
        self.assertFalse(lib.likes()["items"])
        self.assertTrue(Path(liked["path"]).exists())
        self.assertIn(hashlib.md5(liked["path"].encode(), usedforsecurity=False).hexdigest(), lib.hidden_keys()[1])
        self.assertEqual(lib.verify_wallhaven_ratings()["verified"], 1)
        self.assertEqual(lib.likes(shuffle_only=True)["items"][0]["path"], liked["path"])
        self.assertEqual(lib.verify_wallhaven_ratings()["verified"], 0)
        self.assertFalse(lib.hidden_keys()[1])
        with closing(sqlite3.connect(lib.database)) as db, db:
            db.execute("UPDATE likes SET konachan_purity=NULL")
        self.image_data["purity"] = "unverified"
        self.assertEqual(lib.verify_wallhaven_ratings(), {"verified": 1, "remaining": 0, "error": ""})
        self.requests.clear()
        self.assertEqual(lib.verify_wallhaven_ratings()["verified"], 0)
        self.assertFalse(self.requests)
        self.assertFalse(lib.likes(shuffle_only=True)["items"])
        self.assertTrue(Path(liked["path"]).exists())

    def test_wallhaven_legacy_history_hides_managed_entries_and_retains_files(self):
        lib = self.load_library().Library()
        row = dict(source="Wallhaven", category="Anime", remote=self.ID, purity="sfw")
        preview = lib.preview(row)
        saved = lib.download("Wallhaven", "Anime", self.ID)["path"]
        liked = lib.like("Wallhaven", "Anime", self.ID)["path"]
        with closing(sqlite3.connect(lib.history_state / "history.sqlite3")) as db, db:
            key, raw = db.execute("SELECT key, card FROM history").fetchone()
            db.execute("UPDATE history SET card=? WHERE key=?",
                       (json.dumps(json.loads(raw) | {"purity": "unverified"}), key))
        self.assertFalse(lib.history()["items"])
        self.assertFalse(lib.list("Saved", "")["items"])
        self.assertFalse(lib.likes()["items"])
        self.assertFalse(lib.likes(shuffle_only=True)["items"])
        self.assertTrue(lib.preview(row)["error"])
        for path in (preview["path"], saved, liked):
            self.assertEqual(Path(path).read_bytes(), self.IMAGE)

    def test_like_places_wallhaven_in_liked_and_lists_it_offline(self):
        module = self.load_library()
        liked = module.Library().like("Wallhaven", "Anime", self.ID)
        self.assertEqual((liked["count"], liked["error"]), (1, ""))
        self.assertEqual(Path(liked["path"]).read_bytes(), self.IMAGE)
        self.assertFalse(self.root.exists())
        requests = len(self.requests)
        card, = module.Library().likes()["items"]
        self.assertEqual((card["likeKey"], card["path"]), (f"Wallhaven/{self.ID}", liked["path"]))
        self.assertEqual((card["width"], card["height"]), (3840, 2160))
        self.assertEqual(len(self.requests), requests)

    def open_url(self, request, **kwargs):
        url = request.full_url
        if "wallhaven.cc" not in url:
            self.fail(f"Unexpected request to {url}")
        self.requests.append(request)
        self.assertIsNone(request.get_header("X-api-key"))
        if url in (self.URL, self.THUMB):
            return Response(url, self.IMAGE)
        if f"/w/{self.ID}" in url:
            payload = {"data": self.image_data}
        elif url.endswith("/collections/test-user"):
            payload = {"data": [{"id": 12, "public": self.collection_public}]}
        else:
            payload = {"data": [self.image_data, {**self.image_data, "purity": "unknown"}],
                       "meta": {"current_page": 2, "last_page": 5, "total": 109, "seed": "abc123"}}
        return Response(url, json.dumps(payload).encode())

    def test_search_forwards_filters_and_shows_only_safe_results(self):
        lib = self.load_library().Library()
        result = lib.search_wallhaven({"q": "+city -night", "sorting": "random", "page": 2,
                                     "seed": "abc123", "colors": "000000"})
        self.assertEqual(result["error"], "")
        self.assertEqual((result["page"], result["lastPage"], result["seed"]), (2, 5, "abc123"))
        self.assertEqual(result["total"], 109)
        self.assertEqual(len(result["items"]), 1)
        item = result["items"][0]
        self.assertEqual((item["source"], item["remote"], item["category"], item["thumb"]),
                         ("Wallhaven", self.ID, "Anime", self.THUMB))
        self.assertIn("q=%2Bcity+-night", self.requests[0].full_url)
        self.assertIn("purity=100", self.requests[0].full_url)
        self.assertTrue(lib.search_wallhaven({"purity": "111"})["error"])
        self.assertEqual(len(self.requests), 1)

    def test_collection_uses_public_listing_and_only_sends_supported_filters(self):
        lib = self.load_library().Library()
        result = lib.search_wallhaven({"collection": "test-user/12", "page": 2,
                                      "q": "forest", "categories": "100", "sorting": "hot"})
        self.assertEqual(result["error"], "")
        lookup, collection = self.requests
        self.assertTrue(lookup.full_url.endswith("/collections/test-user"))
        self.assertIsNone(collection.get_header("X-api-key"))
        url = urllib.parse.urlsplit(collection.full_url)
        self.assertEqual(url.path, "/api/v1/collections/test-user/12")
        self.assertEqual(urllib.parse.parse_qs(url.query), {"page": ["2"], "purity": ["100"]})
        self.requests.clear()
        self.collection_public = False
        response = lib.search_wallhaven({"collection": {"username": "test-user", "id": 12}})
        self.assertTrue(response["error"])
        self.assertEqual(len(self.requests), 1)

    def test_cli_invalid_search_reports_json(self):
        result = subprocess.run(["python3", SCRIPT, "search", "{bad json"], env=self.env,
                                capture_output=True, text=True, check=True)
        self.assertTrue(json.loads(result.stdout)["error"])

    def test_online_saved_separate_from_local_packs_and_reuses_like(self):
        lib = self.load_library().Library()
        like = lib.like("Wallhaven", "Anime", self.ID)
        self.assertFalse(like["error"])
        self.assertEqual(lib.list("Saved", "")["items"], [])
        self.requests.clear()
        saved = lib.download("Wallhaven", "Anime", self.ID)
        self.assertFalse(saved["error"])
        self.assertFalse(self.requests)
        self.assertNotEqual(like["path"], saved["path"])
        self.assertFalse(lib.list("LocalPacks", "")["items"])
        self.assertEqual(lib.remove("LocalPacks", "")["count"], 0)
        card, = lib.list("Saved", "")["items"]
        self.assertEqual(card["path"], saved["path"])
        self.assertEqual(Path(card["path"]).read_bytes(), self.IMAGE)

    def test_download_reuses_managed_library_with_offline_listing(self):
        module = self.load_library()
        lib = module.Library()
        self.image_data["purity"] = "unknown"
        self.assertTrue(lib.download("Wallhaven", "Anime", self.ID)["error"])
        self.assertEqual(len(self.requests), 1)
        self.image_data["purity"] = "sfw"
        result = lib.download("Wallhaven", "Anime", self.ID)
        self.assertEqual(result["error"], "")
        path = Path(result["path"])
        self.assertEqual(path.read_bytes(), self.IMAGE)
        self.assertEqual((result["count"], result["width"], result["height"]), (1, 3840, 2160))
        total = len(self.requests)
        item, = module.Library().list(DOWNLOADED, "")["items"]
        self.assertEqual((item["source"], item["remote"], item["path"]), ("Wallhaven", self.ID, str(path)))
        self.assertEqual(lib.remove(DOWNLOADED, "", str(path))["count"], 0)
        self.assertEqual(lib.remove(DOWNLOADED, "")["count"], 1)
        self.assertEqual(total, len(self.requests))
        self.assertFalse(path.exists())

    def test_download_rejects_unexpected_image_host_and_path(self):
        lib = self.load_library().Library()
        for url in ("https://example.com/picture.jpg", self.URL + "?secret=1", self.URL.replace("ab/", "cd/")):
            with self.subTest(url=url):
                self.image_data["path"] = url
                self.assertTrue(lib.download("Wallhaven", "Anime", self.ID)["error"])
        self.assertEqual(len(self.requests), 3)
        self.assertFalse(self.root.exists())


class KonachanTests(unittest.TestCase):
    ID = "411183"
    IMAGE = b"\xff\xd8\xfffixture"
    HASH = "6f4bb1c92407c629523c9648fa33ca80"
    URL = f"https://konachan.com/image/{HASH}/Konachan.com%20-%20{ID}%20scenic.jpg"
    THUMB = f"https://konachan.com/data/preview/6f/4b/{HASH}.jpg"
    def load_library(self):
        module = WallpaperLibraryTests.load_library(self)
        module.konachan_fetch = self.fetch
        return module

    def setUp(self):
        WallpaperLibraryTests.setUp(self)
        self.requests = []
        self.posts = [dict(id=self.ID, rating="s", file_url=self.URL, preview_url=self.THUMB,
                           md5=self.HASH, file_size=str(len(self.IMAGE)), width="3840", height="2160")]

    def open_url(self, *args, **kwargs):
        self.fail("Konachan must use the browser for every network request")

    SAMPLE = f"https://konachan.com/sample/{HASH}/Konachan.com%20-%20{ID}%20sample%20scenic.jpg"

    def fetch(self, urls, limit, target=None, progress=None, prefetch=None):
        if urls == [self.THUMB]:
            return [self.IMAGE]
        address, = urls
        url = urllib.parse.urlsplit(address)
        self.assertEqual(url.netloc, "konachan.com")
        self.requests.append(url)
        if url.path == "/post.xml":
            params = urllib.parse.parse_qs(url.query)
            tags = params.get("tags", [""])[0].split()
            details = f"id:{self.ID}" in tags
            posts = ET.Element("posts", count="1" if details else "49",
                               offset=str((int(params.get("page", ["1"])[0]) - 1) * 24))
            for post in self.posts:
                ET.SubElement(posts, "post", post)
            return [ET.tostring(posts)]
        if address == self.SAMPLE:
            self.assertEqual(prefetch, self.URL)
            if getattr(self, "fail_sample", False):
                raise ValueError("Sample unavailable")
            return [self.IMAGE]
        self.assertEqual(address, self.URL)
        if progress:
            progress(4)
        target.write(self.IMAGE)

    def test_safe_sample_and_progress_before_original(self):
        lib = self.load_library().Library()
        self.posts[0].update(sample_url=self.SAMPLE, sample_file_size=str(len(self.IMAGE)))
        events = []
        def receive(event):
            if "sample" in event:
                self.assertEqual(Path(event["sample"]).read_bytes(), self.IMAGE)
            events.append(event)
        reply = lib.preview(dict(source="Konachan", category="Anime", remote=self.ID), notify=receive)
        self.assertEqual(reply["error"], "")
        self.assertIn("sample", events[0])
        self.assertIn({"received": 4, "total": len(self.IMAGE)}, events)
        self.assertFalse(Path(events[0]["sample"]).exists())
        self.assertEqual(Path(reply["path"]).read_bytes(), self.IMAGE)

    def test_missing_or_untrusted_sample_still_loads_original(self):
        lib = self.load_library().Library()
        self.fail_sample = True
        for url in (self.SAMPLE, self.SAMPLE.replace("konachan.com", "example.com"),
                    self.SAMPLE.replace(self.ID, "789"), self.SAMPLE.replace("scenic", "%2f")):
            self.posts[0].update(sample_url=url, sample_file_size=str(len(self.IMAGE)))
            row = dict(source="Konachan", category="Anime", remote=self.ID)
            events = []
            reply = lib.preview(row, notify=events.append, retry=True)
            self.assertEqual(reply["error"], "")
            self.assertFalse(any("sample" in event for event in events))
        self.assertEqual(sum(url.path.startswith("/sample/") for url in self.requests), 1)

    def test_konachan_never_sends_rating_overrides(self):
        lib = self.load_library().Library()
        for filters in ({"purity": "011"}, {"q": "-rating:safe"}, {"q": "rating%3ae"}):
            self.assertTrue(lib.search_konachan(filters)["error"])
        self.assertFalse(self.requests)

    def test_search_does_not_restore_a_path_removed_during_thumbnail_loading(self):
        module = self.load_library()
        lib = module.Library()
        self.assertFalse(lib.download("Konachan", "Anime", self.ID)["error"])

        def fetch(urls, limit, **kwargs):
            if urls == [self.THUMB]:
                self.assertEqual(lib.remove("Konachan", "Anime")["count"], 1)
            return self.fetch(urls, limit, **kwargs)

        with patch.object(module, "konachan_fetch", side_effect=fetch):
            card, = lib.search_konachan({})["items"]
        self.assertFalse(card["path"])

    def test_saved_konachan_trash_keeps_liked_and_online_thumbnail(self):
        module = self.load_library()
        lib = module.Library()
        liked = lib.like("Konachan", "Anime", self.ID)
        self.requests.clear()
        result = lib.download("Konachan", "Anime", self.ID)
        self.assertEqual(result["error"], "")
        self.assertFalse(self.requests)
        card, = lib.list("Saved", "")["items"]
        self.assertEqual(card["purity"], "sfw")
        self.assertFalse(lib.list("LocalPacks", "")["items"])
        thumb = lib.thumb_path("Konachan", self.ID, "jpg")
        thumb.parent.mkdir(parents=True, exist_ok=True)
        thumb.write_bytes(self.IMAGE)
        online, = lib.search_konachan({})["items"]
        self.assertEqual(online["path"], card["path"])
        with patch.object(module.subprocess, "run", side_effect=lambda args, **kw:
                          Path(args[-1]).rename(self.home / "trashed")):
            reply = lib.trash(card | {"identity": card["trashIdentity"]})
        self.assertEqual(reply["count"], 1)
        self.assertFalse(thumb.exists())
        self.assertTrue(online["thumb"].startswith("data:image/jpeg;base64,"))
        self.assertFalse(lib.list("Saved", "")["items"])
        self.assertEqual(Path(liked["path"]).read_bytes(), self.IMAGE)

    def test_existing_safe_downloads_and_likes_upgrade_without_network(self):
        lib = self.load_library().Library()
        self.assertEqual(lib.download("Konachan", "Anime", self.ID)["count"], 1)
        self.assertEqual(lib.like("Konachan", "Anime", self.ID)["count"], 1)
        with closing(sqlite3.connect(lib.database)) as db, db:
            for table in ("likes", "downloads"):
                db.execute(f"ALTER TABLE {table} DROP COLUMN konachan_purity")
        self.requests.clear()
        self.assertEqual(lib.likes()["items"][0]["purity"], "sfw")
        self.assertEqual(lib.list(DOWNLOADED, "")["items"][0]["purity"], "sfw")
        self.assertEqual(lib.set_shuffle("Konachan/" + self.ID, "off")["error"], "")
        self.assertFalse(lib.likes()["items"][0]["shuffleEnabled"])
        self.assertFalse(self.requests)

    def test_legacy_restricted_konachan_records_are_hidden_offline(self):
        lib = self.load_library().Library()
        preview = lib.preview(dict(source="Konachan", category="Anime", remote=self.ID))
        saved = lib.download("Konachan", "Anime", self.ID)["path"]
        liked = lib.like("Konachan", "Anime", self.ID)["path"]
        for purity in ("unverified", "unknown"):
            with closing(sqlite3.connect(lib.database)) as db, db:
                db.execute("UPDATE downloads SET konachan_purity=?", (purity,))
                db.execute("UPDATE likes SET konachan_purity=?", (purity,))
            self.requests.clear()
            self.assertFalse(lib.history()["items"])
            self.assertFalse(lib.list(DOWNLOADED, "")["items"])
            self.assertFalse(lib.likes()["items"])
            self.assertFalse(lib.likes(shuffle_only=True)["items"])
            for path in (preview["path"], saved, liked):
                self.assertEqual(Path(path).read_bytes(), self.IMAGE)
            self.assertFalse(self.requests)

    def test_search_requests_one_safe_page_and_reports_count(self):
        lib = self.load_library().Library()
        self.posts += [{**self.posts[0], "rating": "q"}, {**self.posts[0], "width": "800"}]
        result = lib.search_konachan({"q": "scenic -watermark", "page": 2, "atleast": "2560x1440",
                                      "ratios": "16x9", "sorting": "favorites"})
        self.assertEqual(result["error"], "")
        self.assertEqual((result["page"], result["lastPage"], result["total"]), (2, 3, 49))
        card, = result["items"]
        self.assertEqual((card["source"], card["category"], card["remote"], card["thumb"]),
                         ("Konachan", "Anime", self.ID, "data:image/jpeg;base64,/9j/Zml4dHVyZQ=="))
        request, = self.requests
        self.assertEqual(urllib.parse.parse_qs(request.query), {
            "tags": ["scenic -watermark rating:safe width:>=2560 height:>=1440 ratio:16:9 order:score"],
            "limit": ["24"], "page": ["2"]})
        for q in ("rating:e", "width:100", "-status:deleted", "scenic\nfoo"):
            self.assertTrue(lib.search_konachan({"q": q})["error"])
        self.assertEqual(len(self.requests), 1)

    def test_cached_konachan_actions_never_start_browser(self):
        lib = self.load_library().Library()
        row = dict(source="Konachan", category="Anime", remote=self.ID)
        self.assertEqual(lib.preview(row)["error"], "")
        self.requests.clear()
        for action in (lib.like, lib.download):
            reply = action("Konachan", "Anime", self.ID)
            self.assertEqual(reply["error"], "")
            self.assertEqual(Path(reply["path"]).read_bytes(), self.IMAGE)
        self.assertFalse(self.requests)

    def test_single_image_lifecycle_and_offline_likes(self):
        module = self.load_library()
        lib = module.Library()
        self.assertTrue(lib.download("Konachan", "Anime")["error"])
        self.assertFalse(self.requests)
        card, = lib.search_konachan({})["items"]
        preview = lib.preview(card)
        self.assertEqual(preview["error"], "")
        self.assertEqual(Path(preview["path"]).read_bytes(), self.IMAGE)
        self.assertEqual(lib.history()["items"][0]["previewPath"], preview["path"])
        requests = len(self.requests)
        liked = lib.like("Konachan", "Anime", self.ID, preview["path"])
        self.assertEqual(liked["error"], "")
        self.assertEqual(len(self.requests), requests)
        self.assertEqual(Path(liked["path"]).read_bytes(), self.IMAGE)
        self.assertEqual(module.Library().likes()["items"][0]["likeKey"], f"Konachan/{self.ID}")
        result = lib.download("Konachan", "Anime", self.ID)
        self.assertEqual(result["error"], "")
        path = Path(result["path"])
        self.assertEqual(path, self.root / "Konachan" / "Anime" / f"konachan-{self.ID}.jpg")
        self.assertEqual(path.read_bytes(), self.IMAGE)
        requests = len(self.requests)
        self.assertEqual(module.Library().list("Konachan", "Anime")["items"][0]["path"], str(path))
        self.assertEqual(lib.remove("Konachan", "Anime", str(path))["count"], 0)
        self.assertEqual(lib.remove("Konachan", "Anime")["count"], 1)
        self.assertEqual(len(self.requests), requests)
        self.assertTrue(Path(liked["path"]).is_file())

    def test_rejects_unsafe_posts_and_untrusted_urls_before_transfer(self):
        lib = self.load_library().Library()
        post = self.posts[0]
        card = {"source": "Konachan", "category": "Anime", "remote": self.ID}
        for changes in ({"rating": "q"}, {"file_url": "https://example.com/x.jpg"},
                        {"file_url": self.URL + "?token=1"}, {"file_url": self.URL.replace(self.ID, "999")},
                        {"file_url": self.URL.replace("scenic", "%2e%2e%2fscenic")}):
            with self.subTest(changes=changes):
                self.posts = [{**post, **changes}]
                self.assertTrue(lib.preview(card)["error"])
                self.assertTrue(lib.like("Konachan", "Anime", self.ID)["error"])
                self.assertTrue(lib.download("Konachan", "Anime", self.ID)["error"])
        self.assertTrue(all(r.path == "/post.xml" for r in self.requests))
        self.assertFalse(self.root.exists())


if __name__ == "__main__":
    unittest.main()
