"""WallpaperWaifu's public gallery, preview clips and official MP4 download action."""
from html.parser import HTMLParser
import json
import os
import re
import subprocess
import tempfile
import urllib.parse
import urllib.request

ORIGIN = "https://wallpaperwaifu.com/"
SOURCE = "WallpaperWaifu"
CATEGORIES = frozenset("abstract animals anime fantasy games landscape lifestyle movies others pixel-art sci-fi vehicles".split())
MAX_VIDEO = 128 * 1024 * 1024
MAX_CLIP = 24 * 1024 * 1024


def parts(remote):
    if not isinstance(remote, str) or len(remote) > 220:
        return ()
    category, _, slug = remote.partition("/")
    if category not in CATEGORIES or not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*-live-wallpaper-[0-9]{1,9}", slug):
        return ()
    title = "Sci-Fi" if category == "sci-fi" else category.replace("-", " ").title()
    return SOURCE, title, slug + ".mp4"


def card(remote, category="", size=0):
    fields = parts(remote)
    if not fields or (category and fields[1] != category):
        raise ValueError("Select a valid WallpaperWaifu video.")
    return dict(source=SOURCE, category=fields[1], remote=remote, name=fields[-1], video=True,
                url=ORIGIN + remote + "/", path="", thumb="", width=0, height=0, size=size)


def thumbnail(url):
    return bool(re.fullmatch(r"https://wallpaperwaifu\.com/wp-content/uploads/\d{4}/\d{2}/[\w.-]+\.(?:jpe?g|webp|png)", url))


class Listing(HTMLParser):
    def __init__(self):
        super().__init__()
        self.items = {}
        self.last = 1
        self.total = None
        self.current = None

    def handle_starttag(self, tag, attributes):
        attrs = dict(attributes)
        if tag == "article":
            dims = re.search(r"\bresolutions-(\d{3,5})x(\d{3,5})\b", attrs.get("class") or "")
            self.current = dict(width=int(dims[1]), height=int(dims[2])) if dims else None
        elif tag == "a":
            href = attrs.get("href") or ""
            page = re.search(r"/page/(\d{1,5})/", href)
            if page:
                self.last = max(self.last, int(page[1]))
            if self.current and href.startswith(ORIGIN):
                remote = href[len(ORIGIN):].rstrip("/")
                if parts(remote):
                    self.current["remote"] = remote
        elif tag == "img" and self.current:
            url = attrs.get("data-src") or attrs.get("src") or ""
            if thumbnail(url):
                self.current["thumb"] = url
        elif tag == "span":
            count = attrs.get("data-wpc-total-found-posts") or ""
            if re.fullmatch(r"[0-9]{1,8}", count):
                self.total = int(count)

    def handle_endtag(self, tag):
        if tag == "article":
            if self.current and "remote" in self.current and "thumb" in self.current:
                remote = self.current["remote"]
                self.items[remote] = card(remote) | self.current
            self.current = None


def page_text(url):
    with open_public(url) as response:
        data = response.read(2_000_001)
    if len(data) > 2_000_000:
        raise ValueError("WallpaperWaifu returned an oversized page.")
    return data.decode("utf-8", "replace")


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def open_public(url):
    if not url.startswith(ORIGIN):
        raise ValueError("Unexpected WallpaperWaifu address.")
    request = urllib.request.Request(url, headers={"User-Agent": "Lucid-Wallpaper-Gallery/1.0"})
    return urllib.request.build_opener(NoRedirect()).open(request, timeout=15)


def search(filters):
    page = filters.get("page", 1)
    category = filters.get("category", "")
    query = filters.get("q", "")
    if type(page) is not int or not 1 <= page <= 9999 or not isinstance(category, str) or (category and category not in CATEGORIES):
        raise ValueError("Choose a valid WallpaperWaifu page and category.")
    if not isinstance(query, str) or not re.fullmatch(r"[^\x00-\x1f]{0,300}", query):
        raise ValueError("Enter a shorter wallpaper search.")
    minimum = filters.get("atleast") or "0x0"
    if not isinstance(minimum, str) or not re.fullmatch(r"\d{1,5}x\d{1,5}", minimum):
        raise ValueError("Choose a valid resolution.")
    width, height = map(int, minimum.split("x"))
    url = ORIGIN
    query = query.strip()
    if category and not query:
        url += f"category/{category}/"
    if page > 1:
        url += f"page/{page}/"
    if query:
        params = {"s": query}
        if category:
            params["category_name"] = category
        url += "?" + urllib.parse.urlencode(params)
    listing = Listing()
    listing.feed(page_text(url))
    listing.close()
    if not listing.items and listing.total != 0:
        raise ValueError("WallpaperWaifu returned an unexpected listing. Try refreshing.")
    items = [r for r in listing.items.values() if r["width"] >= width and r["height"] >= height
             and (not category or r["remote"].startswith(category + "/"))]
    # Site totals include resolutions filtered locally.
    return dict(items=items, page=page, lastPage=max(page, listing.last), seed="", error="",
                total=None if width or height else listing.total)


def preview(remote, target, notify):
    detail = page_text(card(remote)["url"]).replace(r"\/", "/")
    clip = re.search(r'"src"\s*:\s*"(/wp-content/uploads/preview/[\w/-]+\.webm)"', detail)
    if not clip:
        raise ValueError("WallpaperWaifu has no compatible preview for this video.")
    with open_public(ORIGIN + clip[1][1:]) as response:
        total = int(response.headers.get("Content-Length", 0))
        if total > MAX_CLIP:
            raise ValueError("WallpaperWaifu preview is too large.")
        while chunk := response.read(128 * 1024):
            if target.tell() + len(chunk) > MAX_CLIP:
                raise ValueError("WallpaperWaifu preview is too large.")
            target.write(chunk)
            if notify and total:
                notify({"received": target.tell(), "total": total})
    if not target.tell() or (total and target.tell() != total):
        raise ValueError("WallpaperWaifu preview was interrupted.")
    target.seek(0)
    if target.read(4) != b"\x1a\x45\xdf\xa3":
        raise ValueError("WallpaperWaifu returned an invalid preview.")
    target.seek(0, os.SEEK_END)


def transfer(stream, target, progress):
    while True:
        line = stream.readline(100)
        report = re.fullmatch(rb"PROGRESS (\d+) (\d+)\n", line)
        if not report:
            break
        received, total = map(int, report.groups())
        if not received <= total <= MAX_VIDEO:
            raise ValueError("Invalid WallpaperWaifu transfer size.")
        if progress:
            progress(received, total)
    if not re.fullmatch(rb"\d{1,9}\n", line) or not 0 < int(line) <= MAX_VIDEO:
        raise ValueError("WallpaperWaifu download unavailable or larger than 128 MiB.")
    remaining = int(line)
    while remaining:
        chunk = stream.read(min(256 * 1024, remaining))
        if not chunk:
            raise ValueError("WallpaperWaifu download was interrupted.")
        target.write(chunk)
        remaining -= len(chunk)


def download(remote, target, progress):
    from konachan_web import executable
    url = card(remote)["url"]
    binary = executable(SOURCE, "waifu-download.cpp")
    try:
        with tempfile.TemporaryDirectory(dir=binary.parent) as tmp:
            env = dict(os.environ, TMPDIR=tmp, HOME=tmp, XDG_CONFIG_HOME=tmp, XDG_CACHE_HOME=tmp,
                       XDG_DATA_HOME=tmp, QT_QPA_PLATFORM="offscreen", QTWEBENGINE_CHROMIUM_FLAGS="--disable-gpu")
            with subprocess.Popen([binary, url], stdout=subprocess.PIPE, env=env) as process:
                try:
                    transfer(process.stdout, target, progress)
                    if process.wait(timeout=8):
                        raise ValueError("WallpaperWaifu could not finish the download.")
                finally:
                    if process.poll() is None:
                        process.kill()
        target.flush()
        fd = target.fileno()
        result = subprocess.check_output(["ffprobe", "-v", "error", "-protocol_whitelist", "file",
            "-f", "mov", "-select_streams", "v:0", "-show_entries", "stream=width,height", "-of", "json",
            f"/proc/self/fd/{fd}"], pass_fds=(fd,), timeout=15)
        video = json.loads(result)["streams"][0]
        if 0 < video["width"] <= 16384 and 0 < video["height"] <= 16384:
            return video["width"], video["height"]
    except (subprocess.SubprocessError, KeyError, IndexError, TypeError, OSError):
        pass
    raise ValueError("Could not verify this MP4. Check that ffprobe is installed.")
