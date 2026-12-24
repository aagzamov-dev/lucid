"""One Qt WebEngine session per gallery command. No background service."""
import atexit
import fcntl
import hashlib
import json
import os
from pathlib import Path
import shlex
import subprocess
import tempfile
import time


def executable(provider="Konachan", filename="konachan-web.cpp"):
    source = Path(__file__).with_name(filename)
    cache = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "lucid" / provider.lower()
    try:
        version = subprocess.check_output(["pkg-config", "--modversion", "Qt6WebEngineWidgets"])
        binary = cache / ("browser-" + hashlib.sha256(source.read_bytes() + version).hexdigest()[:16])
        if not binary.is_file():
            cache.mkdir(mode=0o700, parents=True, exist_ok=True)
            flags = subprocess.check_output(["pkg-config", "--cflags", "--libs", "Qt6WebEngineWidgets"], text=True)
            with tempfile.TemporaryDirectory(dir=cache) as tmp:
                output = Path(tmp) / "browser"
                subprocess.run(["g++", "-fPIC", "-std=c++20", str(source), "-o", str(output),
                                *shlex.split(flags)], check=True, timeout=90)
                output.replace(binary)
        return binary
    except (OSError, subprocess.SubprocessError):
        raise ValueError(f"{provider} needs Qt WebEngine, g++ and pkg-config. Check your installation.") from None


def lock_profile(lock, mode):
    deadline = time.monotonic() + 8
    while True:
        try:
            fcntl.flock(lock, mode | fcntl.LOCK_NB)
            return
        except BlockingIOError:
            if time.monotonic() >= deadline:
                raise ValueError("Konachan is busy. Please try again.") from None
            time.sleep(0.1)


class Browser:
    def __init__(self):
        profile = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state") / "lucid/konachan"
        profile.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.lock = (profile / "browser.lock").open("a")
        try:
            lock_profile(self.lock, fcntl.LOCK_EX)
            binary = executable()
            self.process = subprocess.Popen([binary, profile], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        except (OSError, ValueError):
            self.lock.close()
            raise

    def close(self):
        with self.lock, self.process:
            self.process.stdin.close()
            try:
                self.process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                self.process.kill()

    def fetch(self, urls, limit, target=None, progress=None, prefetch=None):
        # Original transfers can send progress before the length-prefixed reply.
        request = {"urls": urls, "prefetch": prefetch} if prefetch is not None else urls
        self.process.stdin.write(json.dumps(request).encode() + b"\n")
        self.process.stdin.flush()
        stream = self.process.stdout
        results = []
        error = ""
        for _ in urls:
            received = 0
            while True:
                header = stream.readline(512)
                if not header.startswith(b"PROGRESS "):
                    break
                count = header[9:-1]
                if (len(urls) != 1 or not header.endswith(b"\n") or
                        not count.isdigit() or not received < int(count) <= limit):
                    raise ValueError("Konachan returned an invalid response. Try refreshing.")
                received = int(count)
                if progress is not None:
                    progress(received)
            if header.startswith(b"ERR "):
                error = header[4:].decode(errors="replace").strip()
                results.append(b"")
                continue
            if (not header.endswith(b"\n") or not header[:-1].isdigit() or
                    not max(1, received) <= int(header) <= limit):
                raise ValueError("Konachan returned an invalid response. Try refreshing.")
            remaining = int(header)
            data = bytearray()
            while remaining:
                chunk = stream.read(min(remaining, 256 * 1024))
                if not chunk:
                    raise ValueError("Konachan transfer was interrupted.")
                if target is None:
                    data.extend(chunk)
                else:
                    target.write(chunk)
                remaining -= len(chunk)
            results.append(data)
        if error and not any(results):
            raise ValueError(error)
        return results


_session = None


def fetch(urls, limit, target=None, progress=None, prefetch=None):
    global _session
    if _session is None:
        _session = Browser()
        atexit.register(_session.close)
    return _session.fetch(urls, limit, target, progress, prefetch)
