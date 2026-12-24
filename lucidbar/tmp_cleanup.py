"""Remove stale, regenerable caches on request from the Activity RAM tab."""

import os
from pathlib import Path
import re
import stat
import time


HASH = r"[a-f0-9]{32}"
CACHES = {
    "jest_rs": (
        (rf"haste-map-{HASH}-{HASH}-{HASH}|perf-cache-{HASH}-{HASH}",),
        (rf"jest-transform-cache-{HASH}-{HASH}", r"[a-f0-9]{2}", rf".*_{HASH}(\.map)?"),
    ),
    f"v8-compile-cache-{os.getuid()}": ((r"[\d.]+-node\.\d+", r"zS.+\.(BLOB|MAP)"),),
    "__pycache__": ((r".+\.cpython-\d+(\.opt-\d+)?\.pyc",),),
}


def open_files():
    # Other users' processes and some sandboxed apps can be unreadable.
    busy = set()
    for process in Path("/proc").iterdir():
        if not process.name.isdigit():
            continue
        try:
            for fd in (process / "fd").iterdir():
                try:
                    busy.add(os.readlink(fd))
                except OSError:
                    continue
            with (process / "maps").open("rb") as maps:
                for line in maps:
                    if b"/tmp/" in line:
                        busy.add(os.fsdecode(line.split(None, 5)[-1].rstrip()))
        except OSError:
            continue
    return busy


def clean(root):
    cutoff = time.time() - 3600
    busy = open_files()
    uid = os.getuid()

    def visit(parent, path, patterns):
        # Pin each directory and never follow a replacement symlink in shared /tmp.
        try:
            fd = os.open(path.name, os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)
        except (FileNotFoundError, NotADirectoryError, PermissionError):
            return 0
        removed = 0
        try:
            directory = os.fstat(fd)
            if (directory.st_uid != uid or directory.st_mode & 0o022
                    or directory.st_dev != os.fstat(parent).st_dev):
                return 0
            for name in os.listdir(fd):
                for pattern in patterns:
                    if not re.fullmatch(pattern[0], name):
                        continue
                    if len(pattern) > 1:
                        removed += visit(fd, path / name, [pattern[1:]])
                        break
                    try:
                        info = os.stat(name, dir_fd=fd, follow_symlinks=False)
                        if (stat.S_ISREG(info.st_mode) and info.st_uid == uid
                                and info.st_nlink == 1 and max(info.st_atime, info.st_mtime) < cutoff
                                and str(path / name) not in busy):
                            os.unlink(name, dir_fd=fd)
                            removed += info.st_blocks * 512
                    except FileNotFoundError:
                        pass
                    break
        finally:
            os.close(fd)
        return removed

    base = os.open(root, os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        return sum(visit(base, root / name, patterns) for name, patterns in CACHES.items())
    finally:
        os.close(base)


if __name__ == "__main__":
    from activity import tmp_usage

    if tmp_usage() is None:
        raise SystemExit("Expected a RAM-backed /tmp")
    print(clean(Path("/tmp")))
