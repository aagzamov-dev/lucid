"""Private per-user history of file writes reported by a protected Lucid socket."""
from collections import Counter
from contextlib import closing, suppress
import argparse
import json
import os
from pathlib import Path
import socket
import sqlite3
import struct
import sys
from threading import Thread
import time

if __package__:
    from . import ssd_monitor as monitor, ssd_trace as trace
else:
    import ssd_monitor as monitor
    import ssd_trace as trace

RETENTION = monitor.RETENTION
PAGE = 50


def open_history(path):
    path.parent.mkdir(mode=0o700, exist_ok=True, parents=True)
    fd = os.open(path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    os.close(fd)
    db = sqlite3.connect(path, timeout=10)
    db.executescript("""
        PRAGMA journal_mode=WAL;
        PRAGMA synchronous=NORMAL;
        CREATE TABLE IF NOT EXISTS writes (
            drive TEXT, time INTEGER, name TEXT, path TEXT, written INTEGER
        );
        CREATE INDEX IF NOT EXISTS writes_time ON writes(time);
        CREATE TABLE IF NOT EXISTS samples (
            drive TEXT, time INTEGER, lost INTEGER, PRIMARY KEY (drive, time)
        ) WITHOUT ROWID;
        CREATE INDEX IF NOT EXISTS samples_time ON samples(time);
        CREATE TABLE IF NOT EXISTS diagnostics (drive TEXT PRIMARY KEY, stats TEXT);
        CREATE TABLE IF NOT EXISTS cleared (drive TEXT PRIMARY KEY, time INTEGER);
    """)
    return db


def generation(db, drive):
    row = db.execute("SELECT time FROM cleared WHERE drive=?", (drive,)).fetchone()
    return row[0] if row else 0


def save(db, drive, now, rows, lost, stats=None, generation=None):
    totals = Counter()
    for row in rows:
        totals[row["name"], row["path"]] += row["written"]
    with db:
        db.execute("DELETE FROM writes WHERE time < ?", (now - RETENTION,))
        db.execute("DELETE FROM samples WHERE time < ?", (now - RETENTION,))
        cleared = db.execute("SELECT time FROM cleared WHERE drive=?", (drive,)).fetchone()
        if generation is not None and generation != (cleared[0] if cleared else 0):
            return False  # Reconnect so even buffered pre-clear data is discarded.
        db.executemany("INSERT INTO writes VALUES (?,?,?,?,?)",
                       ((drive, now, name, path, size) for (name, path), size in totals.items()))
        db.execute("INSERT OR REPLACE INTO diagnostics VALUES (?,?)", (drive, json.dumps(stats or {})))
        db.execute("INSERT OR REPLACE INTO samples VALUES (?,?,?)", (drive, now, lost))


def clear(path, drive, now):
    if not path.exists():
        return
    with closing(open_history(path)) as db, db:
        db.execute("PRAGMA secure_delete=ON")
        db.execute("DELETE FROM writes WHERE drive=?", (drive,))
        db.execute("DELETE FROM samples WHERE drive=?", (drive,))
        db.execute("DELETE FROM diagnostics WHERE drive=?", (drive,))
        db.execute("INSERT OR REPLACE INTO cleared VALUES (?,?)", (drive, max(now, generation(db, drive)+1)))


def purpose(path):
    if "/.codex/" in path and ".sqlite" in path:
        return "Codex database log" if path.endswith("-wal") else "Codex database"
    if "/.codex/cache/" in path:
        return "Codex cache"
    if path.endswith(("-wal", "-shm")):
        return "SQLite write-ahead log" if path.endswith("-wal") else "SQLite shared memory"
    for part, label in (("/.gradle/caches/", "Gradle cache"), ("/.gradle/wrapper/", "Gradle distribution"),
                        ("/.codex/sessions/", "Codex session"), ("/.pub-cache/", "Dart package cache"),
                        ("/.cache/", "Application cache"), ("/var/log/", "System log")):
        if part in path:
            return label
    return ""


def query(path, drive, hours, now, offset=0, search=""):
    start = max(now - RETENTION, now - hours * 3600 if hours else monitor.midnight(now))
    empty = {"rows": [], "more": False, "lost": 0, "latest": None, "samples": 0}
    if not path.is_file():
        return empty
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("BEGIN")
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='samples'").fetchone():
            return empty
        stats = db.execute("SELECT stats FROM diagnostics WHERE drive=?", (drive,)).fetchone()
        count, last, lost = db.execute("""
            SELECT count(*), max(time), sum(lost) FROM samples
            WHERE drive=? AND time BETWEEN ? AND ?
        """, (drive, start, now)).fetchone()
        rows = db.execute("""
            SELECT name, path, sum(written), min(time), max(time) FROM writes
            WHERE drive=? AND time BETWEEN ? AND ?
              AND (?='' OR instr(lower(name), lower(?)) OR instr(lower(path), lower(?)))
            GROUP BY name, path ORDER BY 3 DESC, name, path LIMIT ? OFFSET ?
        """, (drive, start, now, search, search, search, PAGE + 1, offset)).fetchall()
        return {"stats": json.loads(stats[0]) if stats else {},
                "rows": [{"name": name, "hint": purpose(file), "path": file, "written": size, "first": first, "last": last_seen}
                         for name, file, size, first, last_seen in rows[:PAGE]],
                "more": len(rows) > PAGE, "lost": lost or 0, "latest": last, "samples": count}


def socket_path(drive):
    return Path("/run") / (trace.socket_name(trace.helper_path(drive), os.getuid()) + ".sock")


def collect(connection, db, drive, started=None):
    if started is None:
        started = generation(db, drive)
    previous_lost = 0
    with connection.makefile("r", encoding="ascii") as lines:
        for report in trace.reports(lines, limit=None):
            if report["elapsed"]:
                lost = report["lost"]
                if save(db, drive, int(time.time()), report["files"], max(0, lost - previous_lost),
                        report["stats"], started) is False:
                    return True
                previous_lost = lost


class Recorder(Thread):
    def __init__(self, path, drive, stop):
        super().__init__(daemon=True)
        self.path = path
        self.drive = drive
        self.stop = stop
        self.connection = None

    def run(self):
        while not self.stop.is_set():
            try:
                current = next((d for d in monitor.discover() if d["id"] == self.drive), None)
                if current is None:
                    return
                address = socket_path(current)
                with closing(open_history(self.path)) as db:
                    started = generation(db, self.drive)
                with socket.socket(socket.AF_UNIX) as client:
                    self.connection = client
                    client.settimeout(75)
                    client.connect(str(address))
                    _, uid, _ = struct.unpack("3i", client.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
                    if uid != 0 or self.stop.is_set():
                        return
                    with closing(open_history(self.path)) as db:
                        try:
                            if collect(client, db, self.drive, started):
                                client.shutdown(socket.SHUT_RDWR)
                                self.stop.wait(1)
                                continue
                        except ValueError:
                            pass
                        if not self.stop.is_set():
                            with db:
                                db.execute("INSERT OR REPLACE INTO diagnostics VALUES (?,?)",
                                           (self.drive, json.dumps({"error": "Trace ended. Check the kernel helper."})))
                            self.stop.wait(105)
            except (OSError, ValueError, sqlite3.Error) as exc:
                if not self.stop.is_set():
                    print(f"SSD file recorder: {type(exc).__name__}", file=sys.stderr)
            finally:
                self.connection = None
            self.stop.wait(15)

    def close(self):
        client = self.connection
        if client:
            with suppress(OSError):
                client.shutdown(socket.SHUT_RDWR)
        self.join(timeout=2)


def configured(drive):
    try:
        return socket_path(drive).is_socket()
    except (OSError, ValueError):
        # A namespace or Btrfs member can disappear during discovery.
        return False


def start_recorders(folder, stop):
    recorders = []
    for drive in monitor.discover():
        if configured(drive):
            recorder = Recorder(folder / "ssd-files.sqlite3", drive["id"], stop)
            recorder.start()
            recorders.append(recorder)
    return recorders


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["report", "clear"])
    parser.add_argument("drive")
    parser.add_argument("hours", type=int, choices=[0, 1, 168, 720, 2880])
    parser.add_argument("offset", type=int, nargs="?", default=0)
    parser.add_argument("search", nargs="?", default="")
    parser.add_argument("--stdin", action="store_true")
    args = parser.parse_args()
    path = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state").absolute() / "lucid/ssd-files.sqlite3"
    if args.action == "clear":
        clear(path, args.drive, int(time.time()))
        return
    result = query(path, args.drive, args.hours, int(time.time()), args.offset, sys.stdin.read(4096) if args.stdin else args.search)
    drive = next((d for d in monitor.discover() if d["id"] == args.drive), None)
    result["configured"] = bool(drive and configured(drive))
    print(json.dumps(result, separators=(",", ":")))


if __name__ == "__main__":
    main()
