"""Track cliphist IDs and their expiry without persisting clipboard contents."""
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time

MAX_AGE = 72 * 3600


def clean_previews(previews, rows):
    if previews.is_dir():
        for path in previews.iterdir():
            match = re.fullmatch(r"(?:full-)?([0-9]+)", path.name)
            if match and match[1] not in rows:
                path.unlink(missing_ok=True)


def paths():
    config = subprocess.check_output(["cliphist", "version"], stderr=subprocess.STDOUT)
    options = dict(line.split(b"\t", 1) for line in config.splitlines() if b"\t" in line)
    return Path(os.fsdecode(options[b"db-path"])), Path(os.fsdecode(options[b"config-path"]))


def stamp(path):
    try:
        info = path.stat()
    except FileNotFoundError:
        return None
    return info.st_dev, info.st_ino, info.st_mtime_ns, info.st_ctime_ns


def history(previews, now, db, version):
    state = db.with_name(db.name + ".lucid-times")
    if version is None:
        state.unlink(missing_ok=True)
        clean_previews(previews, {})
        return {"database": "", "listing": "", "expires": 0}

    device, inode = version[:2]
    try:
        saved = json.loads(state.read_bytes())
        # Earlier Lucid timestamps only recorded the inode.
        same = saved["inode"] == inode and saved.get("device", device) == device
        times = saved["times"] if same else {}
    except (FileNotFoundError, ValueError, KeyError, TypeError):
        times = {}

    listing = subprocess.check_output(["cliphist", "-db-path", db, "list"])
    rows = {}
    for line in listing.split(b"\n"):
        key, sep, _ = line.partition(b"\t")
        if sep and key.isdigit():
            rows[key.decode()] = line + b"\n"

    current = {key: times.get(key, now) for key in rows}
    expired = [key for key, first in current.items() if now - first >= MAX_AGE]
    if stamp(db) != version:
        raise RuntimeError("cliphist changed during refresh")
    if expired:
        subprocess.run(["cliphist", "-db-path", db, "delete"], input="\n".join(expired).encode(), check=True)
        for key in expired:
            del current[key]
            del rows[key]

    if current != times:
        temp = state.with_suffix(".lucid-times.tmp")
        temp.write_text(json.dumps({"device": device, "inode": inode, "times": current}))
        temp.replace(state)
    clean_previews(previews, rows if times else {})
    return {"database": f"{device}:{inode}", "listing": b"".join(rows.values()).decode(errors="replace"),
            "expires": min(current.values()) + MAX_AGE if current else 0}


def serve(previews):
    db, config = paths()
    config_stamp = stamp(config)
    previous = None
    expires = 0
    while True:
        now = int(time.time())
        try:
            if config_stamp != stamp(config):
                db, config = paths()
                config_stamp = stamp(config)
                previous = None
            version = stamp(db)
            result = None
            if previous != (db, version) or (expires and now >= expires):
                result = history(previews, now, db, version)
                previous = (db, version)
                expires = result["expires"]
        except (OSError, RuntimeError, subprocess.CalledProcessError):
            result = {"retry": True}
        print(json.dumps(result, ensure_ascii=False), flush=True)
        if not sys.stdin.readline():
            return


if __name__ == "__main__":
    os.umask(0o077)
    serve(Path(sys.argv[1]))
