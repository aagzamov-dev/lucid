"""Sample NVMe traffic and cached SMART data for the Lucid activity panel."""

import argparse
from collections import Counter, defaultdict
from contextlib import closing
from datetime import datetime
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import signal
import sqlite3
import subprocess
import sys
from threading import Event
import time

SYS_BLOCK = Path("/sys/block")
CLASS_BLOCK = Path("/sys/class/block")
HWMON = Path("/sys/class/hwmon")
PROC = Path("/proc")
CGROUP = Path("/sys/fs/cgroup/user.slice") / f"user-{os.getuid()}.slice"
INTERVAL = 10
FLUSH_INTERVAL = 15 * 60
RETENTION = 120 * 86400
DAILY_LIMIT = 100_000_000_000
BURST_LIMIT = 5_000_000_000
BURST_WINDOW = 5 * 60
SERIES_POINTS = 60
UDISKS = "org.freedesktop.UDisks2"
NVME = UDISKS + ".NVMe.Controller"
NAMESPACE = re.compile(r"nvme\d+(?:c\d+)?n\d+")
DOCKER = re.compile(r"docker(?:-[a-f0-9]{64}\.scope|\.service)?")
SCOPE_LEADER = re.compile(r"-(\d+)\.scope$")
ESCAPED_UNIT = re.compile(r"\\x([0-9a-fA-F]{2})")


def read(path):
    try:
        return path.read_text(errors="replace").strip()
    except OSError:
        return ""


def integer(value):
    try:
        return int(value)
    except (ValueError, TypeError):
        return None


def command(args):
    try:
        return subprocess.run(args, check=True, capture_output=True, text=True, timeout=3).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


def root_namespaces():
    for line in reversed(read(PROC / "self/mountinfo").splitlines()):
        mount, _, filesystem = line.partition(" - ")
        fields = filesystem.split()
        if mount.split()[4:5] == ["/"] and len(fields) > 1 and fields[1].startswith("/dev/"):
            devices = [Path(fields[1]).resolve().name]
            namespaces = set()
            while devices:
                device = devices.pop()
                if match := re.fullmatch(r"(nvme\d+(?:c\d+)?n\d+)(?:p\d+)?", device):
                    namespaces.add(match[1])
                else:
                    devices.extend(slave.name for slave in (CLASS_BLOCK / device / "slaves").glob("*"))
            return namespaces
    return set()


def discover():
    sensors = {}
    for hwmon in HWMON.glob("hwmon*"):
        if read(hwmon / "name") == "nvme":
            sensors[(hwmon / "device").resolve()] = hwmon / "temp1_input"

    drives = {}
    for namespace in sorted(SYS_BLOCK.glob("nvme*")):
        if not NAMESPACE.fullmatch(namespace.name):
            continue
        device = namespace / "device"
        controller = device.resolve()
        serial = read(device / "serial")
        nqn = read(device / "subsysnqn")
        model = read(device / "model") or controller.name
        identity = "\0".join((model, serial, nqn or ("" if serial else controller.name)))
        drive_id = hashlib.blake2s(identity.encode(), digest_size=8).hexdigest()
        temp_path = sensors.get(controller)
        temperature = integer(read(temp_path)) if temp_path else None
        drive = drives.setdefault(drive_id, {
            "id": drive_id, "model": model, "serial": serial, "nqn": nqn,
            "temp": None, "devices": {},
        })
        if temperature is not None and (drive["temp"] is None or temperature / 1000 > drive["temp"]):
            drive["temp"] = temperature / 1000
        dev = read(namespace / "dev")
        if dev:
            drive["devices"][dev] = namespace
    root = root_namespaces()
    return sorted(drives.values(), key=lambda drive:
                  not any(path.name in root for path in drive["devices"].values()))


def smart_readings(drives):
    objects = {}
    interfaces = properties = None
    for line in command(["udisksctl", "dump"]).splitlines():
        if line.startswith("/"):
            path = line.rstrip(":")
            interfaces = objects.setdefault(path, {}) if "/drives/" in path else None
            properties = None
        elif line.startswith("  org.") and interfaces is not None:
            properties = interfaces.setdefault(line.strip().rstrip(":"), {})
        elif line.startswith("    ") and properties is not None:
            field, _, value = line.strip().partition(":")
            properties[field] = value.strip()

    readings = {}
    for drive in drives:
        for path, interfaces in objects.items():
            if NVME not in interfaces:
                continue
            model = interfaces.get(UDISKS + ".Drive", {})
            nvme = interfaces[NVME]
            same_nqn = drive["nqn"] and nvme.get("SubsystemNQN") == drive["nqn"]
            same_serial = (drive["serial"] and model.get("Serial") == drive["serial"]
                           and model.get("Model") == drive["model"])
            if not (same_nqn or same_serial):
                continue
            data = command(["busctl", "--system", "--allow-interactive-authorization=no", "--json=short",
                            "call", UDISKS, path, NVME, "SmartGetAttributes", "a{sv}", "0"])
            try:
                values = json.loads(data)["data"][0]
                used, lifetime, errors = (
                    integer(values.get(key, {}).get("data"))
                    for key in ("percent_used", "total_data_written", "media_errors")
                )
            except (ValueError, IndexError, KeyError, TypeError, AttributeError):
                used = lifetime = errors = None
            kelvin = integer(nvme.get("SmartTemperature"))
            readings[drive["id"]] = {
                "health": None if used is None else max(0, 100 - used),
                "used": used, "lifetime": lifetime, "errors": errors,
                "temp": round(kelvin - 273.15, 1) if kelvin else None,
            }
            break
    return readings


def block_counters(drive):
    counters = {}
    for dev, namespace in drive["devices"].items():
        fields = read(namespace / "stat").split()
        if len(fields) > 6:
            sectors_read, sectors_written = integer(fields[2]), integer(fields[6])
            if sectors_read is not None and sectors_written is not None:
                counters[(dev, namespace.name)] = (sectors_read * 512, sectors_written * 512)
    return counters


def app_name(directory, proc):
    unit = directory.name
    if DOCKER.fullmatch(unit):
        return "Docker"
    if unit.startswith(("user@", "session-")) or not unit.endswith((".scope", ".service")):
        return None
    name = ESCAPED_UNIT.sub(lambda match: chr(int(match[1], 16)), unit.rsplit(".", 1)[0])
    if name.startswith("app-"):
        name = name[4:]
    name = re.sub(r"-\d+$", "", name).split("@", 1)[0]
    if "org.chromium.Chromium" in name:
        members = read(directory / "cgroup.procs").split()
        leader = SCOPE_LEADER.search(unit)
        if leader and leader[1] in members:
            members.remove(leader[1])
            members.insert(0, leader[1])
        if any(read(proc / pid / "comm") == "ChatGPT" for pid in members if pid.isdecimal()):
            return "ChatGPT"
        return "Chromium"
    return {"com.google.Chrome": "Chrome", "code-oss": "Code - OSS"}.get(name, name)


def cgroup_counters(root, proc):
    counters = {}
    for path, subdirs, files in os.walk(root):
        directory = Path(path)
        if "io.stat" not in files:
            continue
        name = app_name(directory, proc)
        if not name:
            continue
        # io.stat includes descendants. Each selected unit owns its whole subtree.
        subdirs.clear()
        try:
            inode = directory.stat().st_ino
        except OSError:
            continue
        for line in read(directory / "io.stat").splitlines():
            dev, *fields = line.split()
            for field in fields:
                if field.startswith("wbytes="):
                    written = integer(field.partition("=")[2])
                    if written is not None:
                        counters[(inode, dev)] = (name, written)
                    break
    return counters


def delta(current, previous):
    if previous is None or current < previous:
        return None
    return current - previous


def attributed(written, apps):
    total = sum(apps.values())
    if total <= written:
        result = dict(apps)
        if written > total:
            result["Unattributed"] = written - total
        return result
    # The physical counter bounds attribution, including during writeback.
    shares = {name: divmod(value * written, total) for name, value in apps.items()}
    result = {name: share for name, (share, _) in shares.items()}
    leftover = written - sum(result.values())
    ordered = sorted(result, key=lambda name: (-shares[name][1], name))
    for name in ordered[:leftover]:
        result[name] += 1
    return {name: size for name, size in result.items() if size}


def open_database(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path, timeout=5)
    db.executescript("""
        CREATE TABLE IF NOT EXISTS traffic (
            time INTEGER, drive TEXT, read INTEGER, written INTEGER, apps TEXT, minute INTEGER,
            PRIMARY KEY (drive, minute)
        );
        CREATE INDEX IF NOT EXISTS traffic_drive_time ON traffic(drive, time);
        CREATE INDEX IF NOT EXISTS traffic_time ON traffic(time);
        CREATE TABLE IF NOT EXISTS history (
            time INTEGER, drive TEXT, health INTEGER, lifetime INTEGER, errors INTEGER
        );
        CREATE INDEX IF NOT EXISTS history_drive_time ON history(drive, time);
        CREATE TABLE IF NOT EXISTS cache_events (
            time INTEGER, name TEXT, kind TEXT, bytes INTEGER
        );
        CREATE INDEX IF NOT EXISTS cache_event_time ON cache_events(time);
        CREATE TABLE IF NOT EXISTS state (key TEXT PRIMARY KEY, value TEXT);
    """)
    return db


def state(db, key, default):
    value = db.execute("SELECT value FROM state WHERE key = ?", (key,)).fetchone()
    return json.loads(value[0]) if value else default


def empty_batch(number):
    return {"batch": number, "traffic": [], "history": [], "live": {}, "alerts": {}}


def flush(db, batch, now):
    cutoff = now - RETENTION
    with db:
        if batch["batch"] > state(db, "batch", 0):
            buckets = {}
            for ts, drive, read_bytes, written, apps in batch["traffic"]:
                if ts < cutoff:
                    continue
                minute = ts // 60
                key = (drive, minute)
                if key not in buckets:
                    existing = db.execute("""
                        SELECT time, read, written, apps FROM traffic WHERE drive = ? AND minute = ?
                    """, key).fetchone()
                    if existing:
                        old_ts, old_read, old_written, old_apps = existing
                        buckets[key] = (old_ts, old_read, old_written, Counter(json.loads(old_apps)))
                    else:
                        buckets[key] = (ts, 0, 0, Counter())
                last, total_read, total_written, names = buckets[key]
                names.update(apps)
                buckets[key] = (max(last, ts), total_read + read_bytes, total_written + written, names)
            db.executemany("INSERT OR REPLACE INTO traffic VALUES (?, ?, ?, ?, ?, ?)", [
                (ts, drive, read_bytes, written, json.dumps(names, separators=(",", ":")), minute)
                for (drive, minute), (ts, read_bytes, written, names) in buckets.items()
            ])
            db.executemany("INSERT INTO history VALUES (?, ?, ?, ?, ?)",
                           [row for row in batch["history"] if row[0] >= cutoff])
            db.executemany("INSERT INTO cache_events VALUES (:time, :name, :kind, :bytes)",
                           [event for event in batch.get("cacheEvents", []) if event["time"] >= cutoff])
            db.executemany("INSERT OR REPLACE INTO state VALUES (?, ?)", [
                ("batch", json.dumps(batch["batch"])), ("alerts", json.dumps(batch["alerts"])),
            ])
        db.execute("DELETE FROM traffic WHERE time < ?", (cutoff,))
        db.execute("DELETE FROM history WHERE time < ?", (cutoff,))
        db.execute("DELETE FROM cache_events WHERE time < ?", (cutoff,))


def publish(path, batch, now):
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps({**batch, "updated": now}, separators=(",", ":")))
    temporary.replace(path)


def pending(path):
    try:
        document = json.loads(read(path))
        if isinstance(document.get("batch"), int):
            return document
    except (ValueError, AttributeError):
        pass
    return empty_batch(0)


def running(runtime_path):
    try:
        with runtime_path.with_suffix(".lock").open("rb") as lock:
            fcntl.flock(lock, fcntl.LOCK_SH | fcntl.LOCK_NB)
    except BlockingIOError:
        return True
    except OSError:
        pass
    return False


def midnight(now):
    return int(datetime.fromtimestamp(now).replace(hour=0, minute=0, second=0, microsecond=0).timestamp())


def point_index(ts, start, duration):
    return min(SERIES_POINTS - 1, (ts - start) * SERIES_POINTS // duration)


def drive_report(db, pending_data, live, drive, start, now):
    drive_id = drive["id"]
    duration = max(1, now - start)
    read_total = written_total = 0
    series = [0] * SERIES_POINTS
    apps = Counter()
    history = []
    latest = {"health": None, "lifetime": None, "errors": None}
    latest_time = 0
    if db is not None:
        row = db.execute("""
            SELECT time, health, lifetime, errors FROM history
            WHERE drive = ? AND time <= ? AND time >= ? ORDER BY time DESC LIMIT 1
        """, (drive_id, now, now - RETENTION)).fetchone()
        if row:
            latest_time = row[0]
            latest.update(zip(latest, row[1:]))
        # Aggregate the persisted ranges without passing individual samples to Python.
        for point, read_bytes, written in db.execute("""
            SELECT min(?, (time - ?) * ? / ?), sum(read), sum(written)
            FROM traffic WHERE drive = ? AND time BETWEEN ? AND ? GROUP BY 1
        """, (SERIES_POINTS - 1, start, SERIES_POINTS, duration, drive_id, start, now)):
            read_total += read_bytes
            written_total += written
            series[point] += written
        apps.update(dict(db.execute("""
            SELECT item.key, sum(item.value) FROM traffic JOIN json_each(traffic.apps) AS item
            WHERE drive = ? AND time BETWEEN ? AND ? GROUP BY item.key
        """, (drive_id, start, now))))
        history = db.execute("""
            SELECT time, health, lifetime FROM (
                SELECT time, health, lifetime, row_number() OVER samples AS row,
                       lag(health) OVER samples AS previous
                FROM history WHERE drive = ? AND time BETWEEN ? AND ?
                WINDOW samples AS (ORDER BY time)
            ) WHERE row = 1 OR health IS NOT previous
        """, (drive_id, start, now)).fetchall()

    for ts, sample_drive, read_bytes, written, group in pending_data["traffic"]:
        if sample_drive == drive_id and start <= ts <= now:
            read_total += read_bytes
            written_total += written
            apps.update(group)
            series[point_index(ts, start, duration)] += written
    for ts, sample_drive, row_health, row_lifetime, row_errors in pending_data["history"]:
        if sample_drive != drive_id:
            continue
        if start <= ts <= now:
            history.append((ts, row_health, row_lifetime))
        if max(latest_time, now - RETENTION) <= ts <= now:
            latest_time = ts
            latest.update(health=row_health, lifetime=row_lifetime, errors=row_errors)

    changes = []
    for ts, row_health, row_lifetime in sorted(history, key=lambda row: row[0]):
        if not changes or row_health != changes[-1]["health"]:
            changes.append({"time": ts, "health": row_health, "written": row_lifetime})
    live_data = live.get(drive_id, {})
    latest.update({key: live_data[key] for key in latest if live_data.get(key) is not None})
    temperature = live_data.get("temp")

    return {
        "id": drive_id, "model": drive["model"],
        "temp": drive["temp"] if temperature is None else temperature, **latest,
        "readRate": live_data.get("readRate"), "writeRate": live_data.get("writeRate"),
        "read": read_total, "written": written_total, "series": series,
        "apps": [{"name": name, "written": written}
                 for name, written in sorted(apps.items(), key=lambda item: (-item[1], item[0]))],
        "history": changes,
    }


def report(db_path, runtime_path, drives, hours, now):
    batch = pending(runtime_path)
    active = now - batch.get("updated", 0) <= 4 * INTERVAL and running(runtime_path)
    live = batch["live"] if active else {}
    start = now - hours * 3600 if hours else midnight(now)

    def render(db):
        uncommitted = batch if db is None or batch["batch"] > state(db, "batch", 0) else empty_batch(0)
        events = [event for event in uncommitted.get("cacheEvents", []) if start <= event["time"] <= now]
        if db is not None and db.execute("SELECT 1 FROM sqlite_master WHERE name='cache_events'").fetchone():
            for ts, name, kind, size in db.execute("""
                SELECT time, name, kind, bytes FROM cache_events
                WHERE time BETWEEN ? AND ? ORDER BY time DESC, rowid DESC LIMIT 20
            """, (start, now)):
                events.append({"time": ts, "name": name, "kind": kind, "bytes": size})
        return {"running": active, "start": start, "end": now,
                "cacheEvents": sorted(events, key=lambda event: -event["time"])[:20],
                "drives": [drive_report(db, uncommitted, live, drive, start, now) for drive in drives]}

    if not db_path.is_file():
        return render(None)
    with closing(sqlite3.connect(db_path.as_uri() + "?mode=ro", uri=True, timeout=5)) as db:
        db.execute("BEGIN")
        return render(db)


def notify(title, detail):
    return command(["notify-send", "--app-name=Lucid", "--icon=drive-harddisk", title, detail])


def cache_targets(home, config):
    defaults = {
        "Gradle dependencies": ".gradle/caches/modules-2",
        "Gradle JARs": ".gradle/caches/jars-9",
        "Gradle distributions": ".gradle/wrapper/dists",
        "Android SDK": "Android/Sdk", "Android emulators": ".android/avd",
        "Dart Pub": ".pub-cache", "Maven": ".m2/repository",
        "NuGet packages": ".nuget/packages", "NuGet HTTP": ".local/share/NuGet/http-cache",
        "node-gyp": ".cache/node-gyp", "npm": ".npm/_cacache", "pnpm": ".local/share/pnpm/store", "Yarn": ".cache/yarn",
        "pip": ".cache/pip", "uv": ".cache/uv", "Cargo registry": ".cargo/registry",
        "Cargo Git": ".cargo/git", "Go build": ".cache/go-build", "Go modules": "go/pkg/mod",
        "Docker BuildKit": ".local/share/docker/buildkit",
    }
    targets = {name: home / suffix for name, suffix in defaults.items()}
    for version in (home / ".gradle/caches").glob("[0-9]*"):
        if re.fullmatch(r"[0-9]+(?:[.][0-9]+)+", version.name):
            targets[f"Gradle {version.name} transforms"] = version / "transforms"
    try:
        extra = json.loads(config.read_text())
    except (OSError, ValueError):
        return targets
    if isinstance(extra, dict):
        for name, path in list(extra.items())[:64]:
            if not isinstance(path, str) or not re.fullmatch(r"[\w .()+-]{1,72}", name):
                continue
            target = home / path.removeprefix("~/")
            if (target != home and target.is_relative_to(home) and ".." not in target.parts
                    and "\x00" not in path and target not in targets.values()):
                targets.setdefault(name, target)
    return targets


def cache_alerts(batch, events):
    if not events:
        return
    batch.setdefault("cacheEvents", []).extend(events)
    titles = {"deleted": "Development cache disappeared", "replaced": "Development cache replaced",
              "shrunk": "Development cache shrank", "regenerated": "Development cache regenerated"}
    title = titles[events[0]["kind"]] if len(events) == 1 else "Development cache changes"
    lines = []
    for event in events[:4]:
        size = event["bytes"]
        detail = {"deleted": "missing", "replaced": "replaced",
                  "shrunk": "decreased", "regenerated": "regenerated"}[event["kind"]]
        if size:
            amount = f"{size / 1e9:.2f} GB" if size >= 1e9 else f"{size / 1e6:.1f} MB" if size >= 1e6 else "under 1 MB"
            detail += f" ({amount})"
        lines.append(f"{event['name']} · {detail}")
    if len(events) > 4:
        lines.append(f"See SSD monitor for {len(events) - 4} more")
    notify(title, "\n".join(lines))


def check_alerts(batch, drive, smart, today, today_written):
    alerts = batch["alerts"].setdefault(drive["id"], {})
    model = drive["model"]
    used = smart.get("used")
    if used is not None:
        prior = alerts.get("used")
        if prior is not None and used > prior:
            notify("SSD wear increased", f"{model}: estimated endurance used increased from {prior}% to {used}%.")
        alerts["used"] = max(used, prior or 0)
    errors = smart.get("errors")
    if errors is not None and errors > alerts.get("errors", 0):
        notify("SSD media errors", f"{model}: {errors} cumulative media and data integrity errors.")
        alerts["errors"] = errors
    if today_written >= DAILY_LIMIT and alerts.get("daily") != today:
        notify("High daily SSD writes", f"{model}: at least {DAILY_LIMIT // 10**9} GB written today.")
        alerts["daily"] = today


def check_burst(batch, drive, now, written):
    # Keep the 10-second samples with the alert state. Minute buckets would
    # overcount writes at the start of a rolling window after a restart.
    alerts = batch["alerts"].setdefault(drive["id"], {})
    recent = [row for row in alerts.get("burst", []) if now - BURST_WINDOW < row[0] <= now]
    if not recent:
        alerts.pop("burstActive", None)
    if written:
        recent.append([now, written])
    alerts["burst"] = recent
    total = sum(size for _, size in recent)
    if total <= BURST_LIMIT:
        alerts.pop("burstActive", None)
    elif not alerts.get("burstActive"):
        notify("SSD write burst", f"{drive['model']}: {total / 1e9:.2f} GB written in the last 5 minutes.")
        alerts["burstActive"] = True


def drive_delta(current, before, io_writes):
    read_bytes = written = None
    names = Counter()
    for key, (read_count, write_count) in current.items():
        if key not in before:
            continue
        old_read, old_write = before[key]
        change = delta(read_count, old_read)
        if change is not None:
            read_bytes = (read_bytes or 0) + change
        change = delta(write_count, old_write)
        if change is not None:
            written = (written or 0) + change
            if change:
                names.update(attributed(change, io_writes[key[0]]))
    return read_bytes, written, names


def sample(db, batch, previous, now, ticks, refresh_smart):
    drives = discover()
    smart = smart_readings(drives) if refresh_smart else {}
    cgroups = cgroup_counters(CGROUP, PROC)
    io_writes = defaultdict(Counter)
    if previous:
        for key, (name, written) in cgroups.items():
            prior = previous["cgroups"].get(key)
            change = delta(written, prior[1] if prior else 0)
            if change:
                io_writes[key[1]][name] += change

    day = midnight(now)
    if previous.get("day") == day:
        daily = previous["daily"]
    else:
        daily = Counter(dict(db.execute("""
            SELECT drive, sum(written) FROM traffic WHERE time BETWEEN ? AND ? GROUP BY drive
        """, (day, now))))
        for ts, drive_id, _, written, _ in batch["traffic"]:
            if day <= ts <= now:
                daily[drive_id] += written

    blocks = {}
    live = {}
    elapsed = ticks - previous.get("ticks", ticks)
    for drive in drives:
        drive_id = drive["id"]
        current = block_counters(drive)
        before = previous.get("blocks", {}).get(drive_id, {})
        blocks[drive_id] = current
        read_bytes, written, names = drive_delta(current, before, io_writes)
        if read_bytes or written:
            batch["traffic"].append([now, drive_id, read_bytes or 0, written or 0, names])
            daily[drive_id] += written or 0

        cached = previous.get("smart", {}).get(drive_id, {})
        update = {key: value for key, value in smart.get(drive_id, {}).items() if value is not None}
        metrics = {**cached, **update}
        if any(key in update for key in ("health", "lifetime", "errors")):
            batch["history"].append([now, drive_id, metrics.get("health"), metrics.get("lifetime"),
                                     metrics.get("errors")])
        check_alerts(batch, drive, update, day, daily[drive_id])
        check_burst(batch, drive, now, written if elapsed <= BURST_WINDOW else None)
        live[drive_id] = {
            "health": metrics.get("health"), "lifetime": metrics.get("lifetime"),
            "errors": metrics.get("errors"),
            "temp": drive["temp"] if drive["temp"] is not None else metrics.get("temp"),
            "readRate": read_bytes / elapsed if elapsed > 0 and read_bytes is not None else None,
            "writeRate": written / elapsed if elapsed > 0 and written is not None else None,
        }
        smart[drive_id] = metrics

    batch["live"] = live
    return {"ticks": ticks, "blocks": blocks, "cgroups": cgroups, "smart": smart,
            "day": day, "daily": daily}


def run(db_path, runtime_path):
    if __package__:
        from .ssd_cache_watch import CacheWatch
        from .ssd_files import start_recorders
    else:
        from ssd_cache_watch import CacheWatch
        from ssd_files import start_recorders
    config = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "lucid/ssd-caches.json"
    runtime_path.parent.mkdir(mode=0o700, exist_ok=True)
    with runtime_path.with_suffix(".lock").open("a+b") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return
        stop = Event()
        for sig in (signal.SIGTERM, signal.SIGINT):
            signal.signal(sig, lambda *_: stop.set())
        with closing(open_database(db_path)) as db:
            flush(db, pending(runtime_path), int(time.time()))
            batch = empty_batch(state(db, "batch", 0) + 1)
            batch["alerts"] = state(db, "alerts", {})
            watcher = CacheWatch(cache_targets(Path.home(), config))
            watch_state = batch["alerts"].setdefault("cacheWatch", {})
            recorders = start_recorders(db_path.parent, stop)
            previous = {}
            last_flush = last_smart = time.monotonic()
            try:
                while not stop.is_set():
                    ticks = time.monotonic()
                    now = int(time.time())
                    refresh_smart = not previous or ticks - last_smart >= FLUSH_INTERVAL
                    previous = sample(db, batch, previous, now, ticks, refresh_smart)
                    if refresh_smart:
                        last_smart = ticks
                    cache_alerts(batch, watcher.poll(now, watch_state))
                    publish(runtime_path, batch, now)
                    if batch.get("cacheEvents") or ticks - last_flush >= FLUSH_INTERVAL:
                        flush(db, batch, now)
                        batch = {**empty_batch(batch["batch"] + 1), "alerts": batch["alerts"],
                                 "live": batch["live"]}
                        last_flush = ticks
                    stop.wait(max(0, INTERVAL - (time.monotonic() - ticks)))
            finally:
                stop.set()
                for recorder in recorders:
                    recorder.close()
                watcher.close()
                flush(db, batch, int(time.time()))
                runtime_path.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("run")
    sub.add_parser("report").add_argument("hours", type=int, choices=(0, 1, 168, 720, 2880))
    args = parser.parse_args()
    state_home = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state").absolute()
    runtime_home = Path(os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}")
    db_path = state_home / "lucid/ssd-monitor.sqlite3"
    runtime_path = runtime_home / "lucid/ssd-monitor.json"
    try:
        if args.action == "run":
            run(db_path, runtime_path)
        else:
            data = report(db_path, runtime_path, discover(), args.hours, int(time.time()))
            print(json.dumps(data, separators=(",", ":")))
    except (OSError, sqlite3.Error) as error:
        print(f"SSD monitor: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
