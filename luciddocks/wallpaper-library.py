#!/usr/bin/env python3
"""Catalog, downloads, likes, and preview history for the Lucid wallpaper gallery."""

import argparse
import base64
from collections import namedtuple
from collections.abc import Mapping
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import closing, contextmanager
import errno
import fcntl
import hashlib
from http.client import HTTPException
from itertools import count
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import sqlite3
import stat
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET


SOURCES = {
    "OS Wallpapers": ("Tcode-Motion/os-wallpapers", "wallpapers/"),
    "Joao Wallpapers": ("Joao2Pereira1/Wallpapers", ""),
}
DOWNLOADED = "Downloaded"
LOCAL_PACKS = "LocalPacks"
SAVED = "Saved"
LIKED = "Liked"
WALLHAVEN = "Wallhaven"
KONACHAN = "Konachan"
WAIFU = "WallpaperWaifu"
ONLINE_SOURCES = frozenset({WALLHAVEN, KONACHAN, WAIFU})
RATED_SOURCES = frozenset({WALLHAVEN, KONACHAN})
KONACHAN_ID = r"[1-9][0-9]{0,9}"
KONACHAN_ORIGIN = "https://konachan.com"
KONACHAN_PAGE_SIZE = 24
MINIMUM_SIZE = r"[1-9][0-9]{0,4}x[1-9][0-9]{0,4}"
RATIO = r"[1-9][0-9]{0,2}x[1-9][0-9]{0,2}"
WALLHAVEN_CATEGORIES = {name.lower(): name for name in ("General", "Anime", "People")}
WALLHAVEN_COLORS = set("""
    660000 990000 cc0000 cc3333 ea4c88 993399 663399 333399 0066cc 0099cc
    66cccc 77cc33 669900 336600 666600 999900 cccc33 ffff00 ffcc33 ff9900
    ff6600 cc6633 996633 663300 000000 999999 cccccc ffffff 424153
""".split())
WALLHAVEN_ID = r"[a-z0-9]{6}"
WALLHAVEN_SEED = r"[A-Za-z0-9]{6}"
IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".avif"}
VIDEO_EXTENSIONS = {".mp4", ".webm", ".mkv", ".mov", ".m4v"}
CACHE_AGE = 24 * 60 * 60
PREVIEW_AGE = 7 * 24 * 60 * 60
PREVIEW_CACHE_LIMIT = 1024 * 1024 * 1024
PREVIEW_FILE_LIMIT = 128 * 1024 * 1024
KONACHAN_SAMPLE_LIMIT = 4 * 1024 * 1024
NETWORK_TIMEOUT = 12
DOWNLOAD_WORKERS = 8
DIRECTORY_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
OP_ERRORS = (OSError, ValueError, sqlite3.Error, HTTPException)


class GitHubRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        target = urllib.parse.urlsplit(newurl)
        original = urllib.parse.urlsplit(req.full_url)
        if target.scheme != "https" or target.netloc != original.netloc:
            raise urllib.error.HTTPError(req.full_url, code, "Unexpected GitHub redirect", headers, fp)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def open_github(url):
    request = urllib.request.Request(url, headers={"User-Agent": "Lucid-Wallpaper-Gallery"})
    return urllib.request.build_opener(GitHubRedirects()).open(request, timeout=NETWORK_TIMEOUT)


class WallhavenError(ValueError):
    pass


class NoRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def konachan_fetch(urls, limit, target=None, progress=None, prefetch=None):
    from konachan_web import fetch
    return fetch(urls, limit, target, progress, prefetch=prefetch)


def konachan_posts(tags, page, limit):
    params = urllib.parse.urlencode({"tags": tags, "page": page, "limit": limit})
    payload, = konachan_fetch([f"{KONACHAN_ORIGIN}/post.xml?{params}"], 1024 * 1024)
    try:
        if len(payload) > 1024 * 1024 or b"<!" in payload or b"\0" in payload:
            raise ValueError
        posts = ET.fromstring(payload)
        if (posts.tag != "posts" or not matches(r"[0-9]{1,10}", posts.get("count")) or
                len(posts) > limit or any(post.tag != "post" for post in posts)):
            raise ValueError
        return posts
    except (ET.ParseError, ValueError):
        raise ValueError("Konachan returned an invalid response.") from None


def open_wallhaven(url):
    request = urllib.request.Request(url, headers={"User-Agent": "Lucid-Wallpaper-Gallery"})
    return urllib.request.build_opener(NoRedirects()).open(request, timeout=NETWORK_TIMEOUT)


def wallhaven_api(endpoint, params=None):
    url = "https://wallhaven.cc/api/v1/" + endpoint
    if params:
        url += "?" + urllib.parse.urlencode(params)
    try:
        with open_wallhaven(url) as response:
            payload = json.loads(response.read(1024 * 1024 + 1))
    except urllib.error.HTTPError as error:
        error.close()
        if error.code == 401:
            raise WallhavenError("This Wallhaven content is unavailable.") from None
        if error.code == 429:
            raise WallhavenError("Wallhaven rate limit reached. Try again in a minute.") from None
        if error.code == 404:
            raise WallhavenError("Wallhaven could not find this wallpaper or collection.") from None
        raise WallhavenError(f"Wallhaven returned HTTP {error.code}.") from None
    except (OSError, HTTPException):
        raise WallhavenError("Could not connect to Wallhaven.") from None
    except (ValueError, RecursionError):
        raise WallhavenError("Wallhaven returned an invalid response.") from None
    if not isinstance(payload, Mapping):
        raise WallhavenError("Wallhaven returned an invalid response.")
    return payload


def matches(pattern, value):
    return isinstance(value, str) and re.fullmatch(pattern, value) is not None


def konachan_file(remote, revision):
    if not matches(KONACHAN_ID, remote) or revision not in ("jpg", "jpeg", "png", "webp"):
        return ()
    return KONACHAN, "Anime", f"konachan-{remote}.{revision}"


def saved_purity(row):
    # Reuse the existing rating column. Legacy Konachan was SFW only, but
    # old Wallhaven records could be any rating, even without preview history.
    if row["source"] not in RATED_SOURCES:
        return ""
    rating = row["konachan_purity"] if "konachan_purity" in row.keys() else None
    return rating or ("sfw" if row["source"] == KONACHAN else "unknown")


def identity_key(identity):
    return hashlib.sha256(identity.encode()).hexdigest()


def path_key(path):
    return hashlib.md5(path.encode(), usedforsecurity=False).hexdigest()


def konachan_thumb(url):
    match = re.fullmatch(r"https://konachan\.com/data/preview/([0-9a-f]{2})/([0-9a-f]{2})/([0-9a-f]{32})\.jpg", url)
    if not match:
        return ""
    first, second, digest = match.groups()
    return digest if digest.startswith(first + second) else ""


def konachan_sample(post):
    size = post.get("sample_file_size", "")
    url = post.get("sample_url", "")
    prefix = f"{KONACHAN_ORIGIN}/sample/{post.get('md5')}/"
    if not matches(r"[1-9][0-9]{0,6}", size) or int(size) > KONACHAN_SAMPLE_LIMIT or not url.startswith(prefix):
        return None
    filename = url[len(prefix):]
    if not matches(r"(?:[A-Za-z0-9._~-]|%[A-Fa-f0-9]{2}){1,4096}", filename):
        return None
    if not matches(rf"Konachan\.com - {post.get('id')} sample(?: [^/\\\x00]+)?\.jpg", urllib.parse.unquote(filename)):
        return None
    return url, int(size)


def konachan_card(post):
    if post.get("rating") != "s":
        return None
    remote, digest, url = (post.get(field, "") for field in ("id", "md5", "file_url"))
    # Validate the exact host and hash directory and a single quoted filename.
    prefix = f"{KONACHAN_ORIGIN}/image/{digest}/"
    if not matches(r"[0-9a-f]{32}", digest) or not url.startswith(prefix):
        return None
    filename = url[len(prefix):]
    if not matches(r"(?:[A-Za-z0-9._~-]|%[A-Fa-f0-9]{2}){1,4096}", filename):
        return None
    decoded = urllib.parse.unquote(filename)
    if (not decoded.startswith(f"Konachan.com - {remote} ") or
            any(char in decoded for char in ("/", "\\", "\0"))):
        return None
    revision = Path(decoded).suffix[1:].lower()
    if not konachan_file(remote, revision):
        return None
    size, width, height = (post.get(field, "") for field in ("file_size", "width", "height"))
    if not all(matches(r"[1-9][0-9]{0,8}", value) for value in (size, width, height)):
        return None
    if int(size) > PREVIEW_FILE_LIMIT:
        return None
    card = entry(KONACHAN, remote, revision, int(size))
    thumb = post.get("preview_url", "")
    card.update(url=url, width=int(width), height=int(height), purity="sfw",
                thumb=thumb if konachan_thumb(thumb) == digest else "")
    return card, revision


def wallhaven_file(remote, revision):
    if not matches(WALLHAVEN_ID, remote) or not matches(r"(general|anime|people)\.(jpg|png)", revision):
        return ()
    category, extension = revision.split(".")
    return WALLHAVEN, WALLHAVEN_CATEGORIES[category], f"wallhaven-{remote}.{extension}"


def wallhaven_entry(remote, revision, size):
    _, category, name = wallhaven_file(remote, revision)
    return {"source": WALLHAVEN, "category": category, "name": name, "remote": remote,
            "url": f"https://w.wallhaven.cc/full/{remote[:2]}/{name}",
            "size": size, "path": "", "thumb": "", "width": 0, "height": 0}


def wallhaven_card(data):
    if not isinstance(data, Mapping) or data.get("purity") != "sfw":
        return None
    remote, url = data.get("id"), data.get("path")
    if not matches(WALLHAVEN_ID, remote) or not isinstance(url, str):
        return None
    extension = url.rsplit(".", 1)[-1]
    revision = f"{data.get('category')}.{extension}"
    if not wallhaven_file(remote, revision):
        return None
    size = data.get("file_size")
    if type(size) is not int or not 0 < size <= 128 * 1024 * 1024:
        return None
    card = wallhaven_entry(remote, revision, size)
    card["purity"] = data["purity"]
    if url not in {card["url"], card["url"].replace("/full/", "/", 1)}:
        return None
    thumbs = data.get("thumbs")
    if isinstance(thumbs, Mapping):
        for kind in ("large", "small", "original"):
            thumb = thumbs.get(kind)
            if matches(rf"https://th\.wallhaven\.cc/(lg|small|orig)/{remote[:2]}/{remote}\.(jpg|png|webp)", thumb):
                card["thumb"] = thumb
                break
    for name, dimension in (("width", "dimension_x"), ("height", "dimension_y")):
        value = data.get(dimension)
        if type(value) is int and value > 0:
            card[name] = value
    return card, revision


def wallhaven_search_params(filters):
    if not isinstance(filters, Mapping):
        raise WallhavenError("Wallhaven search expects a JSON object.")
    params = {name: filters.get(name, default) for name, default in
              (("q", ""), ("categories", "111"), ("purity", "100"), ("sorting", "date_added"),
               ("order", "desc"), ("page", 1))}
    if (not matches(r"[^\x00-\x1f\x7f]{0,500}", params["q"]) or
            not matches(r"[01]{3}", params["categories"]) or params["categories"] == "000" or
            params["purity"] != "100" or
            params["sorting"] not in ("date_added", "hot", "relevance", "random", "views", "favorites", "toplist") or
            params["order"] not in ("desc", "asc")):
        raise WallhavenError("Check the Wallhaven search filters.")
    # Allow supported search operators without letting query text set ratings.
    query = urllib.parse.unquote(params["q"])
    for name in re.findall(r"([\w-]+)\s*:", query):
        if name.lower().lstrip("-") not in {"id", "like", "type", "tag"}:
            raise WallhavenError("Unsupported Wallhaven search operator.")
    page = params["page"]
    if matches(r"[0-9]{1,6}", page):
        page = int(page)
    if type(page) is not int or not 1 <= page <= 999999:
        raise WallhavenError("Enter a valid Wallhaven page number.")
    params["page"] = page
    for name, pattern in (("atleast", MINIMUM_SIZE), ("ratios", rf"{RATIO}(,{RATIO}){{0,9}}")):
        value = filters.get(name, "")
        if value:
            if not matches(pattern, value):
                raise WallhavenError(f"Enter a valid Wallhaven {name} filter.")
            params[name] = value
    color = filters.get("colors", "")
    if color:
        if not isinstance(color, str) or color not in WALLHAVEN_COLORS:
            raise WallhavenError("Choose a Wallhaven color from the palette.")
        params["colors"] = color
    if params["sorting"] == "random" and filters.get("seed"):
        if not matches(WALLHAVEN_SEED, filters["seed"]):
            raise WallhavenError("Enter a six-character Wallhaven random seed.")
        params["seed"] = filters["seed"]
    if params["sorting"] == "toplist":
        top_range = filters.get("topRange") or "1M"
        if top_range not in ("1d", "3d", "1w", "1M", "3M", "6M", "1y"):
            raise WallhavenError("Choose a valid Wallhaven toplist window.")
        params["topRange"] = top_range
    return params


def wallhaven_collection(value):
    if isinstance(value, Mapping):
        username, identifier = value.get("username"), value.get("id")
    elif isinstance(value, str):
        username, _, identifier = value.strip().partition("/")
    else:
        raise WallhavenError("Enter a public collection as username/id.")
    if type(identifier) is int:
        identifier = str(identifier)
    if not matches(r"[A-Za-z0-9_-]{1,64}", username) or not matches(r"[1-9][0-9]{0,11}", identifier):
        raise WallhavenError("Enter a public collection as username/id.")
    return username, identifier


def fetch_catalog(source):
    repo, _ = SOURCES[source]
    base = f"https://api.github.com/repos/{repo}"
    with open_github(f"{base}/commits/main") as response:
        details = json.load(response)
    commit = details["sha"]
    tree_sha = details["commit"]["tree"]["sha"]
    if not valid_sha(commit) or not valid_sha(tree_sha):
        raise ValueError("GitHub returned an invalid revision")
    with open_github(f"{base}/git/trees/{tree_sha}?recursive=1") as response:
        tree = json.load(response)
    if tree["truncated"] or not isinstance(tree["tree"], list):
        raise ValueError("GitHub returned an incomplete wallpaper catalog")
    return commit, tree["tree"]


def valid_sha(value):
    return isinstance(value, str) and re.fullmatch(r"[0-9a-f]{40}", value) is not None


def local_parts(source, remote, revision=""):
    if source == WAIFU:
        import waifu
        return waifu.parts(remote) if revision == "mp4" else ()
    if source == WALLHAVEN:
        return wallhaven_file(remote, revision)
    if source == KONACHAN:
        return konachan_file(remote, revision)
    if source not in SOURCES or not isinstance(remote, str):
        return ()
    _, prefix = SOURCES[source]
    if not remote.startswith(prefix):
        return ()
    parts = remote[len(prefix):].split("/")
    if len(parts) < 2 or any(not part or part.startswith(".") or "\0" in part for part in parts):
        return ()
    if source == "Joao Wallpapers" and parts[0] == "assets":
        return ()
    if Path(parts[-1]).suffix.lower() not in IMAGE_EXTENSIONS:
        return ()
    return (source, *parts)


def entry(source, remote, commit, size):
    if source == WAIFU:
        import waifu
        return waifu.card(remote, size=size)
    if source == WALLHAVEN:
        return wallhaven_entry(remote, commit, size)
    if source == KONACHAN:
        _, category, name = konachan_file(remote, commit)
        return {"source": source, "category": category, "name": name, "remote": remote,
                "url": "", "size": size, "path": "", "thumb": "", "width": 0, "height": 0}
    parts = local_parts(source, remote)
    repo, _ = SOURCES[source]
    quoted = urllib.parse.quote(remote, safe="/")
    return {"source": source, "category": parts[1], "name": parts[-1], "remote": remote,
            "url": f"https://raw.githubusercontent.com/{repo}/{commit}/{quoted}",
            "size": size, "path": "", "thumb": "", "width": 0, "height": 0}


def clone_or_copy(media, target):
    # Linux FICLONE shares extents while keeping independent inodes and ownership.
    try:
        fcntl.ioctl(target.fileno(), getattr(fcntl, "FICLONE", 0x40049409), media.fileno())
    except OSError as error:
        if error.errno not in (errno.EOPNOTSUPP, errno.EXDEV, errno.ENOTTY, errno.EINVAL, errno.ENOSYS):
            raise
        shutil.copyfileobj(media, target)


CachedOriginal = namedtuple("CachedOriginal", "card revision path identity")


def copy_original(path, target, cached=None):
    flags = os.O_RDONLY | os.O_NONBLOCK
    if cached:
        flags |= os.O_NOFOLLOW
    with os.fdopen(os.open(path, flags), "rb") as media:
        info = os.fstat(media.fileno())
        if not stat.S_ISREG(info.st_mode) or not info.st_size:
            raise ValueError("Select a readable wallpaper file.")
        if cached and fingerprint(info) != cached.identity:
            raise ValueError("The cached wallpaper changed. Preview it again.")
        clone_or_copy(media, target)
        if fingerprint(os.fstat(media.fileno())) != fingerprint(info):
            raise ValueError("The wallpaper changed while it was being copied.")


def sorted_items(items):
    return sorted(items, key=lambda item: (-item.get("addedNs", 0), item["source"], item["category"].casefold(),
                                           item["name"].casefold(), item["remote"]))


def in_collection(collection, source):
    if collection == LOCAL_PACKS:
        return source in SOURCES
    if collection == SAVED:
        return source in ONLINE_SOURCES
    return collection == DOWNLOADED or collection == source


def trash_identity(info):
    # Match the scanner's GNU find %i-%s-%T@ without rounding through a QML number.
    seconds, nanos = divmod(info.st_mtime_ns, 1_000_000_000)
    return f"{info.st_ino}-{info.st_size}-{seconds}.{nanos:09d}0"


def fingerprint(info):
    return info.st_dev, info.st_ino, info.st_mtime_ns, info.st_size


def file_stat(directory, name):
    try:
        return os.stat(name, dir_fd=directory, follow_symlinks=False)
    except FileNotFoundError:
        return None


def filesystem_id(directory):
    # Btrfs can assign a different st_dev to the same subvolume on every boot.
    # Store the filesystem ID as text because it can exceed SQLite's signed range.
    value = os.fstatvfs(directory).f_fsid
    return str(value) if value else None


def matches_metadata(info, row):
    return (info is not None and stat.S_ISREG(info.st_mode) and
            (info.st_ino, info.st_mtime_ns, info.st_size) == (row["inode"], row["mtime"], row["size"]))


def owns_file(directory, info, row):
    if not matches_metadata(info, row):
        return False
    if "fsid" in row.keys() and row["fsid"] is not None:
        return info.st_dev == os.fstat(directory).st_dev and row["fsid"] == filesystem_id(directory)
    return info.st_dev == row["device"]


def media_digest(directory, name, info):
    # Only read the original when registering or deleting it, never when browsing.
    fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
    with os.fdopen(fd, "rb") as media:
        if fingerprint(os.fstat(fd)) != fingerprint(info):
            raise OSError("Wallpaper changed before verification")
        digest = hashlib.file_digest(media, "sha256").hexdigest()
        current = file_stat(directory, name)
        if current is None or fingerprint(current) != fingerprint(info):
            raise OSError("Wallpaper changed during verification")
        return digest


def safe_to_remove(directory, name, row):
    info = file_stat(directory, name)
    if not owns_file(directory, info, row):
        return False
    # Legacy rows retain the original exact device check until explicit recovery.
    if row["digest"] is None:
        return row["fsid"] is None
    return media_digest(directory, name, info) == row["digest"]


def available_filename(directory, name):
    stem, extension = os.path.splitext(name)
    limit = os.fpathconf(directory, "PC_NAME_MAX")
    for index in count(1):
        suffix = extension if index == 1 else f" ({index}){extension}"
        while len(os.fsencode(stem + suffix)) > limit:
            stem = stem[:-1]
        candidate = stem + suffix
        if file_stat(directory, candidate) is None:
            return candidate


def liked_name(row):
    name = row["filename"]
    return name if name and Path(name).name == name and "\0" not in name and name != ".." else ""


def preview_file(directory, filename):
    if not filename or not matches(r"[0-9a-f]{32}\.(jpg|jpeg|png|webp|avif|webm)", filename):
        return None
    info = file_stat(directory, filename)
    return info if info and stat.S_ISREG(info.st_mode) else None


def cached_file(directory, filename, card):
    info = preview_file(directory, filename)
    if not info or not 0 < info.st_size <= PREVIEW_FILE_LIMIT:
        return None
    # Older history rows from before cache reuse may lack size and stamp.
    if card.get("size", info.st_size) != info.st_size:
        return None
    if card.get("cacheStamp") and card["cacheStamp"] != list(fingerprint(info)[1:]):
        return None
    return info


class Library:
    def __init__(self):
        self.home = Path.home()
        self.root_parts = ("Pictures", "wallpapers", DOWNLOADED)
        self.root = self.home.joinpath(*self.root_parts)
        self.liked_parts = (*self.root_parts[:-1], LIKED)
        self.liked_root = self.home.joinpath(*self.liked_parts)
        self.cache = Path(os.environ.get("XDG_CACHE_HOME") or self.home / ".cache") / "lucid/wallpaper-library"
        self.state = Path(os.environ.get("XDG_STATE_HOME") or self.home / ".local/state") / "lucid/wallpaper-library"
        self.database = self.state / "downloads.sqlite3"
        self.preview_cache = self.cache / "previews"
        self.history_state = self.state / "preview-history"
        self.thumbnail_slots = threading.Semaphore(2)

    @staticmethod
    def check_rating(source, purity):
        if source in RATED_SOURCES and purity != "sfw":
            raise ValueError("Only verified safe wallpapers are available.")

    def hidden_keys(self):
        keys, paths = set(), set()
        history = self.history_state / "history.sqlite3"
        if history.is_file():
            with closing(sqlite3.connect(f"{history.absolute().as_uri()}?mode=ro", uri=True)) as db:
                if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='history'").fetchone():
                    rows = db.execute("""
                        SELECT key, json_extract(card, '$.path') FROM history
                        WHERE json_extract(card, '$.source') IN (?, ?)
                              AND json_extract(card, '$.purity') IS NOT 'sfw'
                    """, (KONACHAN, WALLHAVEN))
                    for key, path in rows:
                        keys.add(key)
                        if path:
                            paths.add(path_key(path))
        records = [(liked, root, row, identity_key(f"{row['source']}/{row['remote']}"))
                   for liked, root in ((True, self.liked_root), (False, self.root))
                   for row in self.records(liked=liked) if row["source"] in RATED_SOURCES]
        keys.update(key for _, _, row, key in records if saved_purity(row) != "sfw")
        for liked, root, row, key in records:
            if key not in keys:
                continue
            parts = ((liked_name(row),) if liked else
                     local_parts(row["source"], row["remote"], row["revision"]))
            if parts and parts[-1]:
                paths.add(path_key(str(root.joinpath(*parts))))
        return keys, paths

    def public_item(self, source, remote="", *, path="", key="", hidden=None):
        keys, paths = self.hidden_keys() if hidden is None else hidden
        return not ((remote and identity_key(f"{source}/{remote}") in keys) or
                    (key and key in keys) or (path and path_key(path) in paths))

    @contextmanager
    def directory(self, parents, create=False, *, root_parts=None):
        # A directory descriptor keeps each operation anchored even if a path is moved.
        current = os.open(self.home, DIRECTORY_FLAGS)
        try:
            for name in (*(self.root_parts if root_parts is None else root_parts), *parents):
                if create:
                    try:
                        os.mkdir(name, dir_fd=current)
                    except FileExistsError:
                        pass
                descendant = os.open(name, DIRECTORY_FLAGS, dir_fd=current)
                os.close(current)
                current = descendant
            yield current
        finally:
            os.close(current)

    @contextmanager
    def write_state(self):
        self.state.mkdir(parents=True, exist_ok=True)
        with (self.state / "lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            with closing(sqlite3.connect(self.database)) as db:
                db.row_factory = sqlite3.Row
                db.execute("""CREATE TABLE IF NOT EXISTS downloads (
                    source TEXT, remote TEXT, revision TEXT,
                    device INTEGER, inode INTEGER, mtime INTEGER, size INTEGER,
                    width INTEGER, height INTEGER, PRIMARY KEY (source, remote)
                )""")
                db.execute("""CREATE TABLE IF NOT EXISTS likes (
                    like_key TEXT PRIMARY KEY, source TEXT, category TEXT, remote TEXT,
                    name TEXT, filename TEXT, device INTEGER, inode INTEGER, mtime INTEGER,
                    size INTEGER, width INTEGER, height INTEGER
                )""")
                with db:
                    for table in ("downloads", "likes"):
                        columns = {row["name"] for row in db.execute(f"PRAGMA table_info({table})")}
                        for column in ("fsid", "digest", "konachan_purity"):
                            if column not in columns:
                                db.execute(f"ALTER TABLE {table} ADD COLUMN {column} TEXT")
                        if table == "likes":
                            if "shuffle_enabled" not in columns:
                                db.execute("ALTER TABLE likes ADD COLUMN shuffle_enabled INTEGER NOT NULL DEFAULT 1")
                            if "added_ns" not in columns:
                                db.execute("ALTER TABLE likes ADD COLUMN added_ns INTEGER NOT NULL DEFAULT 0")
                yield db

    def recover(self):
        # Explicit one-time enrollment only. Never adopt an unknown file during
        # a list, unlike or pack removal, or rebind an already enrolled record.
        result = {"downloads": 0, "likes": 0, "skipped": 0, "error": ""}
        with self.write_state() as db, db:
            for table, root in (("downloads", self.root_parts), ("likes", self.liked_parts)):
                rows = db.execute(f"SELECT rowid, * FROM {table} WHERE fsid IS NULL AND digest IS NULL").fetchall()
                for row in rows:
                    parts = ((liked_name(row),) if table == "likes" else
                             local_parts(row["source"], row["remote"], row["revision"]))
                    if not parts or not parts[-1]:
                        result["skipped"] += 1
                        continue
                    try:
                        with self.directory(parts[:-1], root_parts=root) as directory:
                            info = file_stat(directory, parts[-1])
                            fsid = filesystem_id(directory)
                            if (not fsid or not matches_metadata(info, row)
                                    or info.st_dev != os.fstat(directory).st_dev):
                                result["skipped"] += 1
                                continue
                            digest = media_digest(directory, parts[-1], info)
                    except OSError:
                        result["skipped"] += 1
                        continue
                    # Keep the original device field: existing Liked thumbnail keys include it.
                    db.execute(f"UPDATE {table} SET fsid=?, digest=? WHERE rowid=?", (fsid, digest, row["rowid"]))
                    result[table] += 1
        return result

    def records(self, *, liked=False, shuffle_only=False, source=None, remotes=None, like_key=None):
        if not self.database.is_file():
            return []
        try:
            with closing(sqlite3.connect(f"{self.database.absolute().as_uri()}?mode=ro", uri=True)) as db:
                db.row_factory = sqlite3.Row
                table = "likes" if liked else "downloads"
                if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone():
                    return []
                if liked:
                    if like_key:
                        return db.execute("SELECT * FROM likes WHERE like_key=?", (like_key,)).fetchall()
                    query = "SELECT * FROM likes"
                    if shuffle_only and any(c["name"] == "shuffle_enabled" for c in db.execute("PRAGMA table_info(likes)")):
                        query += " WHERE shuffle_enabled = 1"
                    return db.execute(query).fetchall()
                if source and source != DOWNLOADED and remotes and len(remotes) <= 100:
                    # A preview or a search page only needs its own indexed rows.
                    slots = ",".join("?" for _ in remotes)
                    return db.execute(f"SELECT * FROM downloads WHERE source=? AND remote IN ({slots})",
                                      (source, *remotes)).fetchall()
                return db.execute("SELECT * FROM downloads").fetchall()
        except sqlite3.OperationalError:
            if self.database.is_file():
                raise
            return []

    def verify_wallhaven_ratings(self):
        # Verify metadata only. Don't hold the library lock across network requests.
        pending = {row["remote"] for liked in (True, False) for row in self.records(liked=liked)
                   if row["source"] == WALLHAVEN and saved_purity(row) == "unknown"
                   and matches(WALLHAVEN_ID, row["remote"])}
        verified = {}
        for remote in sorted(pending)[:30]:
            try:
                data = wallhaven_api("w/" + remote).get("data")
            except WallhavenError as error:
                if "rate limit" in str(error).lower():
                    break
                continue
            if isinstance(data, Mapping) and data.get("id") == remote:
                rating = data.get("purity")
                if isinstance(rating, str) and rating:
                    verified[remote] = "sfw" if rating == "sfw" else "not-safe"
        if verified:
            with self.write_state() as db, db:
                for table in ("downloads", "likes"):
                    db.executemany(f"UPDATE {table} SET konachan_purity=? WHERE source=? AND remote=? "
                                   "AND konachan_purity IS NULL",
                                   ((rating, WALLHAVEN, remote) for remote, rating in verified.items()))
        return {"verified": len(verified), "remaining": len(pending) - len(verified), "error": ""}

    def catalog_path(self, source):
        repo, _ = SOURCES[source]
        return self.cache / (repo.split("/")[-1] + ".json")

    def saved_catalog(self, source):
        try:
            with self.catalog_path(source).open() as catalog:
                commit, files = json.load(catalog)
                if valid_sha(commit) and isinstance(files, list):
                    return commit, files, os.fstat(catalog.fileno()).st_mtime
        except (OSError, ValueError, TypeError):
            pass
        return "", [], 0

    def catalog(self, source, refresh=False):
        cache_file = self.catalog_path(source)
        saved, old_files, modified = self.saved_catalog(source)
        if saved and not refresh and time.time() - modified < CACHE_AGE:
            return saved, old_files, ""
        try:
            commit, tree = fetch_catalog(source)
            files = {}
            for blob in tree:
                if (not isinstance(blob, Mapping) or blob.get("type") != "blob" or
                        blob.get("mode") not in {"100644", "100755"}):
                    continue
                remote, size = blob.get("path"), blob.get("size")
                if local_parts(source, remote) and type(size) is int and size > 0:
                    files[remote] = size
            files = list(files.items())
            if not files:
                raise ValueError("GitHub returned an empty wallpaper catalog")
        except (OSError, ValueError, KeyError, TypeError, HTTPException) as error:
            if saved:
                return saved, old_files, f"Using cached wallpapers. {error}"
            return "", [], f"Could not load wallpapers. {error}"
        try:
            self.cache.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(mode="w", dir=self.cache, delete=False) as cache:
                temporary = Path(cache.name)
                try:
                    json.dump([commit, files], cache)
                    cache.flush()
                    temporary.replace(cache_file)
                finally:
                    temporary.unlink(missing_ok=True)
        except OSError:
            pass
        return commit, files, ""

    def remote_items(self, source, category, refresh=False, remote_id=""):
        commit, files, error = self.catalog(source, refresh)
        items = []
        for item in files:
            if not isinstance(item, (list, tuple)) or len(item) != 2:
                continue
            remote, size = item
            if remote_id and remote != remote_id:
                continue
            parts = local_parts(source, remote)
            if parts and type(size) is int and size > 0 and (not category or category == parts[1]):
                items.append(entry(source, remote, commit, size))
        return commit, items, error

    def thumb_path(self, source, remote, revision):
        key = hashlib.sha256(f"{source}\0{remote}\0{revision}".encode()).hexdigest()
        return self.cache / "thumbs" / f"{key}.jpg"

    def local_items(self, source, category, remotes=None):
        items = []
        hidden = self.hidden_keys()
        for row in self.records(source=source, remotes=remotes):
            if remotes is not None and row["remote"] not in remotes:
                continue
            if saved_purity(row) not in ("", "sfw"):
                continue
            parts = local_parts(row["source"], row["remote"], row["revision"])
            if (not parts or (parts[0] in SOURCES and not valid_sha(row["revision"])) or
                    not in_collection(source, parts[0]) or (category and category != parts[1])):
                continue
            path = str(self.root.joinpath(*parts))
            if not self.public_item(parts[0], row["remote"], path=path, hidden=hidden):
                continue
            try:
                with self.directory(parts[:-1]) as directory:
                    info = file_stat(directory, parts[-1])
                    if not owns_file(directory, info, row):
                        continue
            except (FileNotFoundError, NotADirectoryError):
                continue
            card = entry(parts[0], row["remote"], row["revision"], row["size"])
            if parts[0] in RATED_SOURCES:
                card["purity"] = saved_purity(row)
            thumb = self.thumb_path(parts[0], row["remote"], row["revision"])
            card.update(path=path, thumb=str(thumb) if thumb.is_file() else "",
                        width=row["width"], height=row["height"], modifiedAt=row["mtime"] / 1e9,
                        trashIdentity=trash_identity(info))
            items.append(card)
        return items

    def list(self, source, category, refresh=False):
        if source in (DOWNLOADED, LOCAL_PACKS, SAVED) or source in ONLINE_SOURCES:
            return {"items": sorted_items(self.local_items(source, category)), "error": ""}
        _, catalog, error = self.remote_items(source, category, refresh)
        hidden = self.hidden_keys()
        items = {item["remote"]: item for item in catalog
                 if self.public_item(source, item["remote"], hidden=hidden)}
        items.update((item["remote"], item) for item in self.local_items(source, category))
        return {"items": sorted_items(items.values()), "error": error}

    def add_saved_paths(self, source, cards):
        if cards:
            for saved in self.local_items(source, "", remotes=cards):
                card = cards[saved["remote"]]
                # Search pages outlive Saved deletions. Keep their provider thumbnails independent.
                card["path"] = saved["path"]

    def search_waifu(self, filters):
        import waifu
        try:
            result = waifu.search(filters)
            hidden = self.hidden_keys()
            result["items"] = [item for item in result["items"]
                               if self.public_item(WAIFU, item["remote"], hidden=hidden)]
            self.add_saved_paths(WAIFU, {item["remote"]: item for item in result["items"]})
            return result
        except OP_ERRORS as error:
            return {"items": [], "page": 1, "lastPage": 1, "total": None, "seed": "",
                    "error": str(error) if isinstance(error, ValueError) else "Could not load WallpaperWaifu."}

    def search_konachan(self, filters):
        result = {"items": [], "page": 1, "lastPage": 1, "seed": "", "total": None, "error": ""}
        try:
            if not isinstance(filters, Mapping) or filters.get("purity", "100") != "100":
                raise ValueError("Choose safe Konachan search filters.")
            query = filters.get("q", "")
            if not matches(r"[^\x00-\x1f\x7f:]{0,500}", query):
                raise ValueError("Enter Konachan tags separated by spaces.")
            words = query.split()
            if not all(matches(r"-?[\w.()'!+-]+", word) for word in words):
                raise ValueError("Enter Konachan tags separated by spaces. Use underscores within tags.")
            tags = [*words, "rating:safe"]
            page = filters.get("page", 1)
            if type(page) is not int or not 1 <= page <= 999999:
                raise ValueError("Enter a valid Konachan page number.")
            result["page"] = page
            minimum = filters.get("atleast", "")
            width = height = 0
            if minimum:
                if not matches(MINIMUM_SIZE, minimum):
                    raise ValueError("Enter a valid Konachan minimum resolution.")
                width, height = map(int, minimum.split("x"))
                tags.extend((f"width:>={width}", f"height:>={height}"))
            ratio = filters.get("ratios", "")
            if ratio:
                if not matches(RATIO, ratio):
                    raise ValueError("Choose a single Konachan aspect ratio.")
                tags.append("ratio:" + ratio.replace("x", ":"))
            sorting = filters.get("sorting", "date_added")
            if sorting not in ("date_added", "favorites"):
                raise ValueError("Choose Latest or Popular for Konachan.")
            if sorting == "favorites":
                tags.append("order:score")
            posts = konachan_posts(" ".join(tags), page, KONACHAN_PAGE_SIZE)
            cards = {}
            hidden = self.hidden_keys()
            for post in posts:
                found = konachan_card(post)
                if found:
                    card, _ = found
                    if (card["width"] >= width and card["height"] >= height and
                            self.public_item(KONACHAN, card["remote"], hidden=hidden)):
                        cards[card["remote"]] = card
            pending = [card for card in cards.values() if card["thumb"].startswith("https://")]
            if pending:
                images = konachan_fetch([card["thumb"] for card in pending], 1024 * 1024)
                for card, image in zip(pending, images):
                    card["thumb"] = ("data:image/jpeg;base64," + base64.b64encode(image).decode("ascii")
                                     if image.startswith(b"\xff\xd8\xff") else "")
            self.add_saved_paths(KONACHAN, cards)
            total = int(posts.get("count"))
            result.update(items=list(cards.values()), total=total,
                          lastPage=max(1, (total + KONACHAN_PAGE_SIZE - 1) // KONACHAN_PAGE_SIZE))
        except ValueError as error:
            result["error"] = str(error)
        except OP_ERRORS:
            result["error"] = "Could not read the managed wallpaper library."
        return result

    def search_wallhaven(self, filters):
        result = {"items": [], "page": 1, "lastPage": 1, "seed": "", "total": None, "error": ""}
        try:
            params = wallhaven_search_params(filters)
            result["page"] = params["page"]
            endpoint = "search"
            categories = tuple(WALLHAVEN_CATEGORIES)
            collection = filters.get("collection")
            if collection:
                username, identifier = wallhaven_collection(collection)
                endpoint = f"collections/{username}/{identifier}"
                collections = wallhaven_api(f"collections/{username}").get("data")
                if not isinstance(collections, list) or not any(
                    isinstance(item, Mapping) and str(item.get("id")) == identifier and item.get("public") == 1
                    for item in collections
                ):
                    raise WallhavenError("Wallhaven could not find this public collection.")
                params = {name: params[name] for name in ("page", "purity")}
            else:
                categories = [name for name, enabled in zip(WALLHAVEN_CATEGORIES, params["categories"])
                              if enabled == "1"]
            response = wallhaven_api(endpoint, params)
            items, meta = response.get("data"), response.get("meta")
            if not isinstance(items, list) or not isinstance(meta, Mapping):
                raise WallhavenError("Wallhaven returned an invalid search page.")
            cards = {}
            hidden = self.hidden_keys()
            for data in items:
                if not isinstance(data, Mapping) or data.get("category") not in categories:
                    continue
                found = wallhaven_card(data)
                if found and self.public_item(WALLHAVEN, found[0]["remote"], hidden=hidden):
                    card, _ = found
                    cards[card["remote"]] = card
            self.add_saved_paths(WALLHAVEN, cards)
            total = meta.get("total")
            if type(total) is int and total >= 0:
                result["total"] = total
            result["items"] = list(cards.values())
            for name, field in (("page", "current_page"), ("lastPage", "last_page")):
                value = meta.get(field)
                if type(value) is int and value > 0:
                    result[name] = value
            if params.get("sorting") == "random":
                seed = meta.get("seed")
                result["seed"] = seed if matches(WALLHAVEN_SEED, seed) else params.get("seed", "")
        except ValueError as error:
            result["error"] = str(error)
        except OP_ERRORS:
            result["error"] = "Could not read the managed wallpaper library."
        return result

    @contextmanager
    def history_storage(self):
        self.history_state.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.cache.mkdir(parents=True, exist_ok=True)
        self.preview_cache.mkdir(mode=0o700, exist_ok=True)
        directory = os.open(self.preview_cache, DIRECTORY_FLAGS)
        try:
            for folder in (self.history_state.lstat(), os.fstat(directory)):
                if not stat.S_ISDIR(folder.st_mode) or folder.st_uid != os.getuid() or folder.st_mode & 0o077:
                    raise OSError("Preview history storage must be accessible only to your account.")
            with (self.history_state / "lock").open("a") as lock:
                fcntl.flock(lock, fcntl.LOCK_EX)
                with closing(sqlite3.connect(self.history_state / "history.sqlite3")) as db:
                    db.row_factory = sqlite3.Row
                    db.execute("""CREATE TABLE IF NOT EXISTS history (
                        key TEXT PRIMARY KEY, seen REAL NOT NULL, card TEXT NOT NULL, cached TEXT NOT NULL
                    )""")
                    yield db, directory
        finally:
            os.close(directory)

    def prune_history(self, db, directory):
        db.execute("DELETE FROM history WHERE seen <= ?", (time.time() - PREVIEW_AGE,))
        owned = {row["cached"] for row in db.execute("SELECT cached FROM history WHERE cached != ''")}
        # An interrupted preview can leave a staged image or an uncommitted cache entry.
        # The history lock means no other preview can still be writing either file.
        for name in os.listdir(directory):
            if name not in owned and (preview_file(directory, name) or matches(r"\.lucid-[0-9a-f]{16}\.part", name)):
                try:
                    os.unlink(name, dir_fd=directory)
                except FileNotFoundError:
                    pass

    def make_cache_space(self, db, directory, needed):
        rows = db.execute("SELECT key, cached FROM history WHERE cached != '' ORDER BY seen").fetchall()
        files = [(row, preview_file(directory, row["cached"])) for row in rows]
        available = PREVIEW_CACHE_LIMIT - sum(info.st_size for _, info in files if info)
        for row, info in files:
            if available >= needed:
                break
            if info:
                os.unlink(row["cached"], dir_fd=directory)
                available += info.st_size
            db.execute("UPDATE history SET cached='' WHERE key=?", (row["key"],))

    @contextmanager
    def preview_sample(self, directory, sample, original, notify, folder):
        # This file is never a history entry or a source for Like, Apply or Export.
        if sample and notify:
            url, size = sample
            try:
                # Consume the whole bounded frame even if metadata is stale, so
                # the original can still use this browser session.
                image, = konachan_fetch([url], KONACHAN_SAMPLE_LIMIT, prefetch=original)
            except (ValueError, OSError):
                image = b""
            if len(image) == size and image.startswith(b"\xff\xd8\xff"):
                with self.temporary_image(directory, mode=0o600) as (name, target):
                    target.write(image)
                    target.flush()
                    notify({"sample": str(folder / name)})
                    yield
                return
        yield

    def cache_preview(self, db, directory, card, notify):
        clip = card["source"] == WAIFU
        extension = ".webm" if clip else Path(card["name"]).suffix.lower()
        filename = secrets.token_hex(16) + extension
        sample = card.pop("sample", None)

        def report(received):
            notify({"received": received, "total": card["size"]})

        with self.temporary_image(directory, mode=0o600) as (name, target):
            if clip:
                import waifu
                waifu.preview(card["remote"], target, notify)
                card["size"] = target.tell()
                self.make_cache_space(db, directory, card["size"])
            else:
                if card["size"] > min(PREVIEW_FILE_LIMIT, PREVIEW_CACHE_LIMIT):
                    raise ValueError("This wallpaper exceeds the preview size limit.")
                self.make_cache_space(db, directory, card["size"])
                with self.preview_sample(directory, sample, card["url"], notify, self.preview_cache):
                    self.write_download(target, card, report if notify else None)
            target.flush()
            os.fsync(target.fileno())
            if not os.path.samestat(os.fstat(directory), self.preview_cache.lstat()):
                raise OSError("The preview cache moved while saving the image.")
            os.link(name, filename, src_dir_fd=directory, dst_dir_fd=directory, follow_symlinks=False)
        return filename

    def github_cache_revision(self, source, remote, card, check_catalog=True):
        repo, _ = SOURCES[source]
        url = card.get("url", "")
        revision = url.removeprefix(f"https://raw.githubusercontent.com/{repo}/").partition("/")[0]
        if not valid_sha(revision) or not local_parts(source, remote):
            return ""
        if entry(source, remote, revision, 0)["url"] != url:
            return ""
        if check_catalog and self.saved_catalog(source)[0] not in ("", revision):
            return ""
        return revision

    def cached_originals(self, source, category, remote):
        # Preview publishes the completed file and history row under the same
        # lock. A concurrent save waits here, never opening an in-flight .part.
        # Waifu preview clips have a different format and resolution from originals.
        if source in ("Local", WAIFU) or not self.history_state.exists():
            return {}
        query = "SELECT card, cached FROM history WHERE seen > ? AND cached != ''"
        params = [time.time() - PREVIEW_AGE]
        if remote:
            query += " AND key=?"
            params.append(hashlib.sha256(f"{source}/{remote}".encode()).hexdigest())
        hits = {}
        hidden = self.hidden_keys()
        with self.history_storage() as (db, directory):
            for row in db.execute(query, params):
                card = json.loads(row["card"])
                if card.get("source") != source or (category and category != card.get("category")):
                    continue
                item = card.get("remote")
                if not item or (remote and remote != item):
                    continue
                if (source in RATED_SOURCES and card.get("purity") != "sfw" or
                        not self.public_item(source, item, hidden=hidden)):
                    continue
                info = cached_file(directory, row["cached"], card)
                if not info:
                    continue
                card["size"] = info.st_size
                extension = Path(row["cached"]).suffix[1:]
                if source == KONACHAN:
                    revision = extension
                elif source == WALLHAVEN:
                    revision = f"{card['category'].lower()}.{extension}"
                elif source in SOURCES:
                    # Batch installs compare against their catalog once it is loaded.
                    revision = self.github_cache_revision(source, item, card, check_catalog=bool(remote))
                    if not revision:
                        continue
                else:
                    continue
                parts = local_parts(source, item, revision)
                if not parts or parts[1] != card["category"] or parts[-1] != card["name"]:
                    continue
                hits[item] = CachedOriginal(card, revision, self.preview_cache / row["cached"], fingerprint(info))
        return hits

    def preview_row(self, row):
        if not isinstance(row, Mapping):
            raise ValueError("Select a wallpaper to preview.")
        fields = ("source", "category", "remote", "path", "thumb", "likeKey", "purity")
        card = {field: row.get(field, "") for field in fields}
        if not all(isinstance(value, str) and "\0" not in value for value in card.values()):
            raise ValueError("Select a valid wallpaper to preview.")
        path = card["path"]
        extension = Path(path).suffix.lower()
        if not path or not self.preview_local_path(path) or extension not in IMAGE_EXTENSIONS | VIDEO_EXTENSIONS:
            card["path"] = ""
        card["video"] = extension in VIDEO_EXTENSIONS
        for field in ("width", "height"):
            value = row.get(field)
            card[field] = value if type(value) is int and value > 0 else 0
        source, remote = card["source"], card["remote"]
        if source == "Local":
            if not card["path"]:
                raise ValueError("The local wallpaper is unavailable.")
            card.update(name=Path(path).name, remote="", category="", purity="")
            identity = card["likeKey"] if os.path.isabs(card["likeKey"]) else path
        elif source == WAIFU:
            import waifu
            video = waifu.card(remote, card["category"])
            card.update(name=video["name"], category=video["category"], video=True, purity="", path="")
            identity = f"{source}/{remote}"
        elif ((source == WALLHAVEN and matches(WALLHAVEN_ID, remote)
               and card["category"] in WALLHAVEN_CATEGORIES.values()) or
              (source == KONACHAN and matches(KONACHAN_ID, remote) and card["category"] == "Anime")):
            self.check_rating(source, card["purity"] or "sfw")
            card.update(path="", thumb="", purity="sfw", video=False)
            identity = f"{source}/{remote}"
        else:
            parts = local_parts(source, remote)
            if not parts:
                raise ValueError("Select a wallpaper from a supported source.")
            identity = f"{source}/{remote}"
            card.update(name=parts[-1], category=parts[1], purity="")
        thumb = card["thumb"]
        if thumb and not self.preview_local_path(thumb):
            valid = ((source == WALLHAVEN and matches(
                rf"https://th\.wallhaven\.cc/(lg|small|orig)/{remote[:2]}/{remote}\.(jpg|png|webp)", thumb
            )) or (source == KONACHAN and konachan_thumb(thumb)) or (source == WAIFU and waifu.thumbnail(thumb)))
            if not valid:
                card["thumb"] = ""
        key = hashlib.sha256(identity.encode()).hexdigest()
        return key, card

    def preview_local_path(self, path):
        if not path or not os.path.isabs(path):
            return False
        location = Path(path)
        return location.is_file() and not location.resolve().is_relative_to(self.preview_cache.resolve())

    def preview(self, row, notify=None, retry=False):
        response = {"error": "", "path": ""}
        try:
            key, card = self.preview_row(row)
            with self.history_storage() as (db, directory), db:
                if not self.public_item(card["source"], card["remote"], path=card["path"], key=key):
                    raise ValueError("Only verified safe wallpapers are available.")
                self.prune_history(db, directory)
                prior = db.execute("SELECT card, cached FROM history WHERE key=?", (key,)).fetchone()
                previous = json.loads(prior["card"]) if prior else {}
                cached = prior["cached"] if prior and cached_file(directory, prior["cached"], previous) else ""
                if cached and card["source"] in SOURCES and not self.github_cache_revision(
                        card["source"], card["remote"], previous):
                    cached = ""
                source, category, remote = (card[field] for field in ("source", "category", "remote"))
                if source in ONLINE_SOURCES:
                    # Use only files tracked by the library for online entries.
                    saved = self.local_items(source, category, remotes={remote})
                    if saved:
                        card.update(saved[0])
                    elif liked := self.liked_original(source, category, remote):
                        card.update(liked.card, path=str(liked.path))
                if card["path"]:
                    path = card["thumb"] if card["video"] and source != WAIFU else card["path"]
                    if not self.preview_local_path(path):
                        raise ValueError("The video preview is unavailable.")
                elif cached and not retry:
                    path = str(self.preview_cache / cached)
                    for field in ("name", "thumb", "width", "height", "purity", "url", "size", "cacheStamp"):
                        if field in previous:
                            card[field] = previous[field]
                else:
                    resolved, _ = self.like_selection(source, category, remote, "")
                    if card["source"] == WAIFU and not resolved["path"]:
                        resolved.update(thumb=card["thumb"], width=card["width"], height=card["height"])
                    card.update(resolved)
                    if card["source"] == KONACHAN and not card["path"]:
                        card["thumb"] = ""  # Use the cached preview for history, never a direct .com request.
                    existing = card["path"]
                    if existing:
                        path = existing
                    else:
                        cached = self.cache_preview(db, directory, card, notify)
                        card["cacheStamp"] = fingerprint(preview_file(directory, cached))[1:]
                        path = str(self.preview_cache / cached)
                db.execute("INSERT OR REPLACE INTO history VALUES (?, ?, ?, ?)",
                           (key, time.time(), json.dumps(card), cached))
                response["path"] = path
                response["historyKey"] = key
        except OP_ERRORS as error:
            response["error"] = str(error) if isinstance(error, ValueError) else "Could not load the wallpaper preview."
        return response

    def history(self):
        try:
            with self.history_storage() as (db, directory), db:
                hidden = self.hidden_keys()
                self.prune_history(db, directory)
                items = []
                rows = [(row, json.loads(row["card"])) for row in db.execute("SELECT * FROM history ORDER BY seen DESC")]
                remotes = {card["remote"] for _, card in rows if card["remote"]}
                downloads = {(card["source"], card["remote"]): card
                             for card in self.local_items(DOWNLOADED, "", remotes=remotes)} if remotes else {}
                for row, card in rows:
                    if not self.public_item(card["source"], card["remote"], path=card["path"], key=row["key"], hidden=hidden):
                        continue
                    if not self.preview_local_path(card["path"]):
                        card["path"] = ""
                        if card["source"] == "Local":
                            continue
                        saved = downloads.get((card["source"], card["remote"]))
                        if saved:
                            card["path"] = saved["path"]
                            card["thumb"] = saved["thumb"] or card["thumb"]
                    path = str(self.preview_cache / row["cached"]) if cached_file(directory, row["cached"], card) else ""
                    card.update(historyKey=row["key"], previewPath=path,
                                thumb=card["thumb"] or ("" if card.get("video") else path))
                    items.append(card)
            return {"items": items, "error": ""}
        except OP_ERRORS:
            return {"items": [], "error": "Could not load preview history."}

    def forget_preview(self, key, clear=False):
        if not clear and not matches(r"[0-9a-f]{64}", key):
            return {"error": "Select a preview to remove."}
        try:
            with self.history_storage() as (db, directory), db:
                self.prune_history(db, directory)
                rows = db.execute("SELECT key, cached FROM history") if clear else db.execute(
                    "SELECT key, cached FROM history WHERE key=?", (key,)
                )
                for row in rows.fetchall():
                    if preview_file(directory, row["cached"]):
                        os.unlink(row["cached"], dir_fd=directory)
                    db.execute("DELETE FROM history WHERE key=?", (row["key"],))
            return {"error": ""}
        except OP_ERRORS:
            return {"error": "Could not remove preview history."}

    def make_thumbnail(self, image, thumb, *, video=False):
        executable = shutil.which("ffmpeg" if video else "magick")
        if not executable:
            return 0, 0
        source = f"/proc/self/fd/{image}"
        try:
            thumb.parent.mkdir(parents=True, exist_ok=True)
            with self.thumbnail_slots, tempfile.NamedTemporaryFile(suffix=".jpg", dir=thumb.parent) as temporary:
                if video:
                    args = ["-v", "error", "-y", "-threads", "1", "-i", source, "-map", "0:v:0",
                            "-frames:v", "1", "-vf", "scale=640:400:force_original_aspect_ratio=decrease",
                            temporary.name]
                else:
                    args = ["-limit", "thread", "1", f"{source}[0]", "-auto-orient",
                            "-format", "%w %h", "-write", "info:-", "-thumbnail", "640x400", "-strip",
                            "-quality", "82", temporary.name]
                result = subprocess.run([executable, *args], capture_output=True, check=True,
                                        timeout=20, pass_fds=(image,))
                if not os.stat(temporary.name).st_size:
                    return 0, 0
                width, height = (0, 0) if video else map(int, result.stdout.split())
                try:
                    os.link(temporary.name, thumb)
                except FileExistsError:
                    pass
                return width, height
        except (OSError, ValueError, subprocess.SubprocessError):
            return 0, 0

    def write_download(self, target, card, progress=None):
        source = card["source"]
        if source == WAIFU:
            import waifu
            card["width"], card["height"] = waifu.download(card["remote"], target, progress)
            return
        if source == KONACHAN:
            konachan_fetch([card["url"]], card["size"], target, progress)
            if target.tell() != card["size"]:
                raise ValueError("Download size did not match the catalog")
        else:
            open_image = open_wallhaven if source == WALLHAVEN else open_github
            with open_image(card["url"]) as response:
                remaining = card["size"]
                while remaining:
                    chunk = response.read(min(remaining, 256 * 1024))
                    if not chunk:
                        break
                    target.write(chunk)
                    remaining -= len(chunk)
                    if progress:
                        progress(card["size"] - remaining)
                if remaining or response.read(1):
                    raise ValueError("Download size did not match the catalog")
        if source in ONLINE_SOURCES:
            target.seek(0)
            header = target.read(12)
            extension = Path(card["name"]).suffix
            if extension == ".png":
                valid = header.startswith(b"\x89PNG\r\n\x1a\n")
            elif extension == ".webp":
                valid = header.startswith(b"RIFF") and header[8:] == b"WEBP"
            else:
                valid = header.startswith(b"\xff\xd8\xff")
            if not valid:
                raise ValueError(f"{source} returned an invalid image.")

    @contextmanager
    def temporary_image(self, directory, *, mode=0o644):
        name = f".lucid-{secrets.token_hex(8)}.part"
        fd = os.open(name, os.O_CREAT | os.O_EXCL | os.O_RDWR, mode, dir_fd=directory)
        try:
            with os.fdopen(fd, "w+b") as image:
                yield name, image
        finally:
            os.unlink(name, dir_fd=directory)

    def export_waifu(self, remote, folder):
        import waifu
        try:
            card = waifu.card(remote)
            if not Path(folder).is_absolute() or not Path(folder).is_dir():
                raise ValueError("Choose an existing folder.")
            saved = self.local_items(WAIFU, "", remotes={remote})
            if saved:
                return self.export(saved[0]["path"], folder, card["name"])
            liked = self.liked_original(WAIFU, "", remote)
            if liked:
                return self.export(str(liked.path), folder, card["name"])
            with tempfile.TemporaryDirectory(dir=folder) as tmp:
                path = Path(tmp) / card["name"]
                with path.open("w+b") as target:
                    self.write_download(target, card)
                return self.export(str(path), folder, card["name"])
        except OP_ERRORS as error:
            return {"path": "", "error": str(error) if isinstance(error, ValueError) else "Could not export this video."}

    def export(self, source, folder, suggested_name):
        source_path = Path(source)
        extension = source_path.suffix
        media_extensions = IMAGE_EXTENSIONS | VIDEO_EXTENSIONS
        name = suggested_name.strip() or source_path.name
        if not source_path.is_absolute() or extension.lower() not in media_extensions:
            return {"error": "Choose a wallpaper image or video to download.", "path": ""}
        if not Path(folder).is_absolute():
            return {"error": "Choose an existing folder.", "path": ""}
        if "/" in name or "\0" in name or name in {".", ".."}:
            return {"error": "The wallpaper name is invalid.", "path": ""}
        if Path(name).suffix.lower() in media_extensions:
            name = Path(name).stem
        name += extension

        try:
            with open(source, "rb", opener=lambda path, flags: os.open(path, flags | os.O_NONBLOCK)) as original:
                initial = os.fstat(original.fileno())
                if not stat.S_ISREG(initial.st_mode):
                    return {"error": "The wallpaper is unavailable.", "path": ""}
                directory = os.open(folder, os.O_RDONLY | os.O_DIRECTORY)
                try:
                    with self.temporary_image(directory, mode=0o600) as (temporary, target):
                        clone_or_copy(original, target)
                        if fingerprint(os.fstat(original.fileno())) != fingerprint(initial):
                            raise OSError("The wallpaper changed during copying.")
                        target.flush()
                        os.fsync(target.fileno())
                        if not os.path.samestat(os.fstat(directory), os.stat(folder)):
                            raise OSError("The chosen folder moved during copying.")
                        while True:
                            filename = available_filename(directory, name)
                            try:
                                # Publish the complete file without replacing any existing entry.
                                os.link(temporary, filename, src_dir_fd=directory,
                                        dst_dir_fd=directory, follow_symlinks=False)
                                break
                            except FileExistsError:
                                continue
                finally:
                    os.close(directory)
        except OSError as error:
            return {"error": f"Could not save wallpaper. {error.strerror or error}", "path": ""}
        return {"error": "", "path": str(Path(folder) / filename)}

    @contextmanager
    def fetch_file(self, card, revision, cached, progress):
        parts = local_parts(card["source"], card["remote"], revision)
        with self.directory(parts[:-1], create=True) as directory:
            with self.temporary_image(directory) as (name, target):
                if cached:
                    copy_original(cached.path, target, cached)
                else:
                    if card["source"] == WAIFU:
                        self.write_download(target, card, progress)
                    else:
                        self.write_download(target, card)
                target.flush()
                fd = target.fileno()
                os.fsync(fd)
                target.seek(0)
                thumb = self.thumb_path(card["source"], card["remote"], revision)
                if card.get("video"):
                    width, height = self.make_thumbnail(fd, thumb, video=True)
                else:
                    width, height = self.make_thumbnail(fd, thumb)
                if card["source"] in ONLINE_SOURCES and not (width and height):
                    width, height = card["width"], card["height"]
                yield directory, name, os.fstat(fd), width, height

    def install(self, card, revision, db, cached=None, progress=None):
        parts = local_parts(card["source"], card["remote"], revision)
        with self.directory(parts[:-1], create=True) as directory:
            existing = file_stat(directory, parts[-1])
            if existing is not None:
                record = db.execute("SELECT * FROM downloads WHERE source=? AND remote=?",
                                    (card["source"], card["remote"])).fetchone()
                if record and owns_file(directory, existing, record):
                    return 0, str(self.root.joinpath(*parts)), record["width"], record["height"]
                raise FileExistsError("A personal file already uses this path")
        with self.fetch_file(card, revision, cached, progress) as (directory, temp, info, width, height):
            with self.directory(parts[:-1]) as current:
                if not os.path.samestat(os.fstat(directory), os.fstat(current)):
                    raise OSError("The download folder moved during the download")
                # Write the ownership record first. An interruption leaves a retryable missing file.
                with db:
                    db.execute("""INSERT OR REPLACE INTO downloads
                                  (source, remote, revision, device, inode, mtime, size, width, height, fsid, digest, konachan_purity)
                                  VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                               (parts[0], card["remote"], revision, *fingerprint(info), width, height,
                                filesystem_id(current), media_digest(current, temp, info),
                                card.get("purity") if parts[0] in RATED_SOURCES else None))
                # A hard link publishes atomically and refuses to overwrite a personal file.
                os.link(temp, parts[-1], src_dir_fd=directory, dst_dir_fd=current, follow_symlinks=False)
                os.fsync(current)
        return 1, str(self.root.joinpath(*parts)), width, height

    def download(self, source, category, remote="", progress=None):
        if source in ONLINE_SOURCES:
            return self.download_online(source, category, remote, progress)
        if source not in SOURCES:
            return {"count": 0, "error": "Choose a GitHub collection to download wallpapers"}
        originals = self.cached_originals(source, category, remote)
        if remote in originals:
            cached = originals[remote]
            revision, items, catalog_error = cached.revision, [cached.card], ""
        else:
            revision, items, catalog_error = self.remote_items(source, category, remote_id=remote)
        if not items:
            return {"count": 0, "error": catalog_error or "No matching wallpapers in the catalog"}
        count, path, failures = 0, "", []
        with self.write_state(), ThreadPoolExecutor(max_workers=DOWNLOAD_WORKERS) as workers:
            # Each worker owns its database connection. The outer lock serializes CLI mutations.
            def install(card):
                with closing(sqlite3.connect(self.database, timeout=30)) as db:
                    db.row_factory = sqlite3.Row
                    cached = originals.get(card["remote"])
                    if cached and (cached.revision != revision or cached.card["size"] != card["size"]):
                        cached = None
                    return self.install(card, revision, db, cached)

            jobs = {workers.submit(install, card): card for card in items}
            for done, job in enumerate(as_completed(jobs), start=1):
                try:
                    added, path, width, height = job.result()
                    count += added
                except OP_ERRORS as error:
                    failures.append(f"{jobs[job]['name']}: {error}")
                if progress:
                    progress(done, len(items))
        error = f"{len(failures)} download(s) failed. {failures[0]}" if failures else ""
        response = {"count": count, "error": error}
        if remote and not failures:
            response.update(path=path, width=width, height=height)
        return response

    def wallhaven_selection(self, category, remote):
        if not matches(WALLHAVEN_ID, remote):
            raise WallhavenError("Select a Wallhaven wallpaper to download.")
        data = wallhaven_api(f"w/{remote}").get("data")
        found = wallhaven_card(data)
        if not found:
            raise WallhavenError("Wallhaven returned invalid wallpaper information.")
        card, revision = found
        if card["remote"] != remote or (category and card["category"] != category):
            raise WallhavenError("The selected Wallhaven wallpaper changed. Refresh your search.")
        return card, revision

    def konachan_selection(self, category, remote):
        if not matches(KONACHAN_ID, remote) or category not in ("", "Anime"):
            raise ValueError("Select a Konachan wallpaper.")
        posts = konachan_posts(f"rating:safe id:{remote}", 1, 1)
        if len(posts) == 1 and posts[0].get("id") == remote:
            found = konachan_card(posts[0])
            if found:
                found[0]["sample"] = konachan_sample(posts[0])
                return found
        raise ValueError("The selected Konachan wallpaper is unavailable.")

    def liked_original(self, source, category, remote):
        # Online Apply also registers a Saved copy when only Liked has the bytes.
        rows = self.records(liked=True, like_key=f"{source}/{remote}")
        if not rows:
            return None
        row = rows[0]
        if row["source"] != source or row["remote"] != remote or (category and row["category"] != category):
            return None
        if source in RATED_SOURCES and saved_purity(row) != "sfw":
            return None
        filename = liked_name(row)
        extension = Path(filename).suffix[1:].lower()
        revision = extension if source in (KONACHAN, WAIFU) else f"{row['category'].lower()}.{extension}"
        if not filename or not local_parts(source, remote, revision):
            return None
        try:
            with self.directory((), root_parts=self.liked_parts) as directory:
                info = file_stat(directory, filename)
                if not owns_file(directory, info, row):
                    return None
        except (FileNotFoundError, NotADirectoryError):
            return None
        card = entry(source, remote, revision, info.st_size)
        card.update(width=row["width"], height=row["height"], purity=saved_purity(row))
        return CachedOriginal(card, revision, self.liked_root / filename, fingerprint(info))

    def download_online(self, source, category, remote, progress=None):
        response = {"count": 0, "error": ""}
        try:
            self.check_public_write(source, remote)
            cached = self.cached_originals(source, category, remote).get(remote)
            if not cached:
                cached = self.liked_original(source, category, remote)
            if cached:
                card, revision = cached.card, cached.revision
            elif source == WAIFU:
                import waifu
                card, revision = waifu.card(remote, category), "mp4"
            elif source == KONACHAN:
                card, revision = self.konachan_selection(category, remote)
            else:
                card, revision = self.wallhaven_selection(category, remote)
            with self.write_state() as db:
                existing = self.local_items(source, "", remotes={remote})
                if existing:
                    saved = existing[0]
                    response.update(path=saved["path"], width=saved["width"], height=saved["height"])
                    return response
                count, path, width, height = self.install(card, revision, db, cached, progress)
            response.update(count=count, path=path, width=width, height=height)
        except FileExistsError:
            response["error"] = "A personal file already uses this path."
        except ValueError as error:
            response["error"] = str(error)
        except OP_ERRORS:
            response["error"] = f"Could not save the {source} wallpaper."
        return response

    def set_shuffle(self, key, state):
        if state not in ("on", "off"):
            return {"count": 0, "error": "Invalid shuffle setting."}
        try:
            with self.write_state() as db, db:
                result = db.execute("UPDATE likes SET shuffle_enabled=? WHERE like_key=?", (state == "on", key))
                if not result.rowcount:
                    return {"count": 0, "error": "Wallpaper is no longer in Liked."}
            return {"count": 1, "error": ""}
        except OP_ERRORS as error:
            return {"count": 0, "error": str(error)}

    def likes(self, shuffle_only=False):
        items = []
        try:
            hidden = self.hidden_keys()
            records = self.records(liked=True, shuffle_only=shuffle_only)
            if records:
                with self.directory((), root_parts=self.liked_parts) as directory:
                    for row in records:
                        filename = liked_name(row)
                        if not filename or not owns_file(directory, file_stat(directory, filename), row):
                            continue
                        path = str(self.liked_root / filename)
                        if (saved_purity(row) not in ("", "sfw") or not self.public_item(
                                row["source"], row["remote"], path=path, key=identity_key(row["like_key"]), hidden=hidden)):
                            continue
                        if shuffle_only:
                            items.append({"path": path,
                                          "video": Path(filename).suffix.lower() in VIDEO_EXTENSIONS,
                                          "likeKey": row["like_key"]})
                            continue
                        info = row["device"], row["inode"], row["mtime"], row["size"]
                        thumb = self.thumb_path(LIKED, row["like_key"], str(info))
                        items.append({
                            "source": row["source"], "category": row["category"],
                            "name": row["name"], "remote": row["remote"], "size": row["size"],
                            "width": row["width"], "height": row["height"], "url": "",
                            "path": path, "likeKey": row["like_key"],
                            "purity": saved_purity(row),
                            "addedNs": row["added_ns"] if "added_ns" in row.keys() else 0,
                            "shuffleEnabled": "shuffle_enabled" not in row.keys() or bool(row["shuffle_enabled"]),
                            "thumb": str(thumb) if thumb.is_file() else "",
                            "video": Path(filename).suffix.lower() in VIDEO_EXTENSIONS,
                        })
        except (FileNotFoundError, NotADirectoryError):
            pass
        except OP_ERRORS as error:
            return {"items": [], "error": str(error)}
        # Zero timestamps preserve the original source/category/name order for existing likes.
        return {"items": items if shuffle_only else sorted_items(items), "error": ""}

    def like_selection(self, source, category, remote, local):
        if source == "Local":
            name = Path(local).name
            if Path(name).suffix.lower() not in IMAGE_EXTENSIONS | VIDEO_EXTENSIONS:
                raise ValueError("Select a local image or video to like.")
            return {"source": source, "name": name, "category": "", "remote": ""}, local
        if source == WAIFU:
            import waifu
            card = waifu.card(remote, category)
            saved = self.local_items(WAIFU, "", remotes={remote})
            return (saved[0], saved[0]["path"]) if saved else (card, "")
        if source == WALLHAVEN:
            if not matches(WALLHAVEN_ID, remote) or (category and category not in WALLHAVEN_CATEGORIES.values()):
                raise ValueError("Select a Wallhaven wallpaper to like.")
        elif source == KONACHAN:
            if not matches(KONACHAN_ID, remote) or category not in ("", "Anime"):
                raise ValueError("Select a Konachan wallpaper to like.")
            category = "Anime"
        else:
            parts = local_parts(source, remote)
            if not parts or (category and parts[1] != category):
                raise ValueError("Select a GitHub wallpaper to like.")
            category = parts[1]

        available = local if local and Path(local).is_file() else ""
        saved = self.local_items(source, category, remotes={remote})
        if saved:
            return saved[0], (saved[0]["path"] if source in RATED_SOURCES else available or saved[0]["path"])
        if source == KONACHAN:
            card, _ = self.konachan_selection(category, remote)
            return card, ""
        if source == WALLHAVEN:
            card, _ = self.wallhaven_selection(category, remote)
            return card, ""
        if available:
            return {"source": source, "name": parts[-1], "category": category, "remote": remote}, available
        _, items, error = self.remote_items(source, category, remote_id=remote)
        if items:
            return items[0], ""
        raise ValueError(error or "No matching wallpaper in the catalog.")

    def check_public_write(self, source, remote, path=""):
        if not self.public_item(source, remote, path=path, key=identity_key(path) if path else ""):
            raise ValueError("Only verified safe wallpapers are available.")

    def like(self, source, category, remote, local=""):
        like_key = os.path.abspath(local) if source == "Local" and local else f"{source}/{remote}"
        response = {"count": 0, "error": "", "path": "", "likeKey": like_key}
        try:
            self.check_public_write(source, remote, path=local)
            with self.write_state() as db, self.directory((), create=True, root_parts=self.liked_parts) as directory:
                row = db.execute("SELECT * FROM likes WHERE like_key=?", (like_key,)).fetchone()
                if row is None and source == "Local" and Path(like_key).parent == self.liked_root:
                    name = Path(like_key).name
                    info = file_stat(directory, name)
                    if info:
                        row = db.execute("""SELECT * FROM likes WHERE filename=? AND inode=?
                                            AND mtime=? AND size=?""", (name, *fingerprint(info)[1:])).fetchone()
                filename = liked_name(row) if row else ""
                if filename and owns_file(directory, file_stat(directory, filename), row):
                    return {**response, "path": str(self.liked_root / filename), "likeKey": row["like_key"]}

                cached = self.cached_originals(source, category, remote).get(remote)
                if cached:
                    card, original = cached.card, cached.path
                else:
                    if local and Path(local).parent == self.preview_cache:
                        local = ""
                    card, original = self.like_selection(source, category, remote, local)
                filename = available_filename(directory, card["name"])
                with self.temporary_image(directory, mode=0o600) as (name, target):
                    if original:
                        copy_original(original, target, cached)
                    else:
                        self.write_download(target, card)
                    target.flush()
                    fd = target.fileno()
                    os.fsync(fd)
                    target.seek(0)
                    info = os.fstat(fd)
                    identity = fingerprint(info)
                    width, height = self.make_thumbnail(
                        fd, self.thumb_path(LIKED, like_key, str(identity)),
                        video=Path(filename).suffix.lower() in VIDEO_EXTENSIONS,
                    )
                    width = width or card.get("width", 0)
                    height = height or card.get("height", 0)
                    with self.directory((), root_parts=self.liked_parts) as current:
                        if not os.path.samestat(os.fstat(directory), os.fstat(current)):
                            raise OSError("The Liked folder moved while saving the wallpaper.")
                        with db:
                            db.execute("""INSERT OR REPLACE INTO likes
                                          (like_key, source, category, remote, name, filename, device, inode,
                                           mtime, size, width, height, fsid, digest, added_ns, shuffle_enabled, konachan_purity)
                                          VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                                       (like_key, source, card["category"], card["remote"], card["name"],
                                        filename, *identity, width, height, filesystem_id(current),
                                        media_digest(current, name, info), time.time_ns(),
                                        row["shuffle_enabled"] if row else 1,
                                        card.get("purity") if source in RATED_SOURCES else None))
                        os.link(name, filename, src_dir_fd=directory, dst_dir_fd=current, follow_symlinks=False)
                        os.fsync(current)
            response.update(count=1, path=str(self.liked_root / filename))
        except ValueError as error:
            response["error"] = str(error)
        except OP_ERRORS:
            response["error"] = "Could not save the liked wallpaper."
        return response

    def unlike(self, like_key, protect=""):
        response = {"count": 0, "error": "", "path": "", "likeKey": like_key}
        active = Path(os.path.realpath(protect)) if protect else None
        try:
            with self.write_state() as db:
                row = db.execute("SELECT * FROM likes WHERE like_key=?", (like_key,)).fetchone()
                if row is None:
                    return response
                filename = liked_name(row)
                if filename:
                    path = self.liked_root / filename
                    response["path"] = str(path)
                    try:
                        with self.directory((), root_parts=self.liked_parts) as directory:
                            if path == active:
                                return {**response, "error": "The current wallpaper was kept."}
                            if safe_to_remove(directory, filename, row):
                                os.unlink(filename, dir_fd=directory)
                                os.fsync(directory)
                    except (FileNotFoundError, NotADirectoryError):
                        pass
                with db:
                    db.execute("DELETE FROM likes WHERE like_key=?", (like_key,))
                info = row["device"], row["inode"], row["mtime"], row["size"]
                try:
                    self.thumb_path(LIKED, like_key, str(info)).unlink(missing_ok=True)
                except OSError:
                    pass
                response["count"] = 1
        except OP_ERRORS as error:
            response["error"] = str(error)
        return response

    def trash(self, request):
        failure = {"count": 0, "error": "Wallpaper changed or unavailable. Refresh the gallery."}
        keys = ("source", "remote", "path", "identity", "protect", "folder")
        if not isinstance(request, dict) or not all(isinstance(request.get(k, ""), str) for k in keys):
            return failure
        source, remote, raw_path, identity, protect, folder = (request.get(k, "") for k in keys)
        path = Path(raw_path)
        if not identity or not path.is_absolute() or path.suffix.lower() not in IMAGE_EXTENSIONS | VIDEO_EXTENSIONS:
            return failure
        try:
            if protect and os.path.realpath(protect) == os.path.realpath(path):
                return {"count": 0, "error": "The current wallpaper was kept."}
            with self.write_state() as db:
                if source == "Local":
                    parent = path.parent.resolve(strict=True)
                    if (not folder or path.parent != Path(folder) or parent.is_relative_to(self.root.resolve())
                            or parent.is_relative_to(self.liked_root.resolve())):
                        return failure
                else:
                    row = db.execute("SELECT * FROM downloads WHERE source=? AND remote=?",
                                     (source, remote)).fetchone()
                    parts = row and local_parts(source, remote, row["revision"])
                    if not parts or path != self.root.joinpath(*parts):
                        return failure
                    with self.directory(parts[:-1]) as directory:
                        if not safe_to_remove(directory, path.name, row):
                            return failure

                info = path.lstat()
                if not stat.S_ISREG(info.st_mode) or identity != trash_identity(info):
                    return failure
                # Never fall back to unlink if the filesystem does not support Trash.
                subprocess.run(["gio", "trash", "--", str(path)], check=True, timeout=15,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                if source != "Local":
                    with db:
                        db.execute("DELETE FROM downloads WHERE source=? AND remote=?", (source, remote))
                    try:
                        self.thumb_path(source, remote, row["revision"]).unlink(missing_ok=True)
                    except OSError:
                        pass
            return {"count": 1, "error": ""}
        except (OSError, ValueError, sqlite3.Error, subprocess.SubprocessError):
            return {"count": 0, "error": "Could not move this wallpaper to Trash. Refresh the gallery."}

    def remove(self, source, category, protect=""):
        active = Path(os.path.realpath(protect)) if protect else None
        count, protected, failures = 0, False, []
        with self.write_state() as db:
            for row in db.execute("SELECT * FROM downloads").fetchall():
                parts = local_parts(row["source"], row["remote"], row["revision"])
                if (not parts or not in_collection(source, parts[0]) or
                        (category and category != parts[1])):
                    continue
                try:
                    with self.directory(parts[:-1]) as directory:
                        if self.root.joinpath(*parts) == active:
                            protected = True
                            continue
                        if not safe_to_remove(directory, parts[-1], row):
                            continue
                        os.unlink(parts[-1], dir_fd=directory)
                        os.fsync(directory)
                except (FileNotFoundError, NotADirectoryError):
                    continue
                except OSError as error:
                    failures.append(f"{parts[-1]}: {error}")
                    continue
                count += 1
                with db:
                    db.execute("DELETE FROM downloads WHERE source=? AND remote=?", (parts[0], row["remote"]))
                try:
                    self.thumb_path(parts[0], row["remote"], row["revision"]).unlink(missing_ok=True)
                except OSError:
                    pass
        messages = []
        if failures:
            messages.append(f"{len(failures)} removal(s) failed. {failures[0]}")
        if protected:
            messages.append("The current wallpaper was kept.")
        return {"count": count, "error": " ".join(messages)}


def emit(value):
    print(json.dumps(value), flush=True)


def read_card():
    line = sys.stdin.buffer.readline(16385)
    try:
        return json.loads(line) if len(line) <= 16384 else None
    except (ValueError, RecursionError):
        return None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("list", "refresh", "download", "remove", "search",
                                          "likes", "like", "unlike", "set-shuffle", "preview", "history", "forget",
                                          "export", "export-waifu", "recover", "trash", "excluded-paths", "verify-ratings"))
    parser.add_argument("source", nargs="?", default="")
    parser.add_argument("category", nargs="?", default="")
    parser.add_argument("remote", nargs="?", default="")
    parser.add_argument("--protect", default="")
    parser.add_argument("--local", default="")
    parser.add_argument("--all", action="store_true")
    parser.add_argument("--shuffle", action="store_true")
    parser.add_argument("--progressive", action="store_true")
    parser.add_argument("--retry", action="store_true")
    args = parser.parse_args()
    library = Library()
    if args.action == "verify-ratings":
        try:
            emit(library.verify_wallhaven_ratings())
        except OP_ERRORS:
            emit({"error": "Could not verify saved Wallhaven ratings."})
        return
    if args.action == "excluded-paths":
        try:
            _, paths = library.hidden_keys()
            emit({"pathKeys": sorted(paths), "error": ""})
        except OP_ERRORS:
            emit({"pathKeys": [], "error": "Could not load hidden wallpaper paths."})
        return
    if args.action == "recover":
        try:
            emit(library.recover())
        except OP_ERRORS as error:
            emit({"error": str(error)})
        return
    if args.action == "export-waifu":
        emit(library.export_waifu(args.source, args.category))
        return
    if args.action == "export":
        emit(library.export(args.source, args.category, args.remote))
        return
    if args.action in ("preview", "trash"):
        row = read_card()
        if args.action == "trash":
            emit(library.trash(row))
        else:
            emit(library.preview(row, notify=emit if args.progressive else None, retry=args.retry))
        return
    if args.action == "history":
        emit(library.history())
        return
    if args.action == "forget":
        emit(library.forget_preview(args.source, clear=args.all))
        return
    if args.action == "likes":
        emit(library.likes(shuffle_only=args.shuffle))
        return
    if args.action == "set-shuffle":
        emit(library.set_shuffle(args.source, args.category))
        return
    if args.action == "like":
        emit(library.like(args.source, args.category, args.remote, args.local))
        return
    if args.action == "unlike":
        emit(library.unlike(args.source, args.protect))
        return
    if args.action == "search":
        try:
            filters = json.loads(args.source or "{}")
        except (ValueError, RecursionError):
            filters = None
        provider = filters.get("provider", WALLHAVEN) if isinstance(filters, Mapping) else WALLHAVEN
        if provider == WAIFU:
            emit(library.search_waifu(filters))
        elif provider == KONACHAN:
            emit(library.search_konachan(filters))
        elif provider == WALLHAVEN:
            emit(library.search_wallhaven(filters))
        else:
            emit({"items": [], "page": 1, "lastPage": 1, "total": None, "seed": "",
                  "error": "Choose a supported online wallpaper source."})
        return
    if args.source == SAVED and args.action not in ("list", "refresh"):
        parser.error("Saved is a read-only collection")
    if args.source not in {*SOURCES, DOWNLOADED, LOCAL_PACKS, SAVED, *ONLINE_SOURCES}:
        parser.error("choose a wallpaper source")
    listing = args.action in {"list", "refresh"}
    try:
        if listing:
            response = library.list(args.source, args.category, refresh=args.action == "refresh")
        elif args.action == "download":
            field = "received" if args.source == WAIFU else "done"
            response = library.download(args.source, args.category, args.remote,
                                        progress=lambda done, total: emit({field: done, "total": total}))
        else:
            response = library.remove(args.source, args.category, args.protect)
    except OP_ERRORS as error:
        response = {"items": [], "error": str(error)} if listing else {"count": 0, "error": str(error)}
    emit(response)


if __name__ == "__main__":
    main()
