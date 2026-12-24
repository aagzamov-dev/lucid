"""Compact system counters and on-demand process statistics for Lucid."""
from contextlib import closing
from functools import lru_cache
import json
import math
import os
from pathlib import Path
import re
import sqlite3
import sys
import time

if __name__ == "__main__" and not __package__:
    import ssd_monitor
else:
    from lucidbar import ssd_monitor

PROC = Path("/proc")
DRM = Path("/sys/class/drm")
HWMON = Path("/sys/class/hwmon")
CPU_SYS = Path("/sys/devices/system/cpu")
SYS_NET = Path("/sys/class/net")
BTRFS = Path("/sys/fs/btrfs")
CLASS_BLOCK = Path("/sys/class/block")
PAGE = os.sysconf("SC_PAGE_SIZE")
TICKS = os.sysconf("SC_CLK_TCK")
DETAIL_TABS = ("cpu", "ram", "disk", "gpu", "network")
SSD_PEAK_WRITE = {"GP-GSM2NE3512GNTD": 1550}
DOCKER_CGROUP = re.compile(r"/(?:docker/[a-f0-9]{64}(?:/|$)|docker-[a-f0-9]{64}\.scope(?:/|$))",
                           re.MULTILINE)
NVME_PARTITION = re.compile(r"(nvme\d+(?:c\d+)?n\d+)p\d+")
MOUNT_ESCAPE = re.compile(r"\\([0-7]{3})")


def read(path):
    try:
        return path.read_text(errors="replace")
    except OSError:
        return ""


def fields(text):
    return dict(line.split(":", 1) for line in text.splitlines() if ":" in line)


def number(value):
    try:
        return int(value.split()[0])
    except (ValueError, IndexError):
        return 0


def memory():
    data = fields(read(PROC / "meminfo"))
    return [number(data.get(key, "")) * 1024 for key in
            ("MemTotal", "MemAvailable", "SwapTotal", "SwapFree")]


def tmp_usage():
    try:
        fd = os.open("/tmp", os.O_PATH | os.O_CLOEXEC)
    except OSError:
        return None
    try:
        # The open directory identifies the visible mount even when /tmp is overmounted.
        mount_id = fields(read(PROC / "self" / "fdinfo" / str(fd))).get("mnt_id", "").strip()
        for line in read(PROC / "self" / "mountinfo").splitlines():
            mount, _, filesystem = line.partition(" - ")
            mount_fields = mount.split()
            if len(mount_fields) < 5 or mount_fields[0] != mount_id:
                continue
            if mount_fields[3:5] == ["/", "/tmp"] and filesystem.startswith("tmpfs "):
                info = os.fstatvfs(fd)
                return (info.f_blocks - info.f_bfree) * info.f_frsize
            break
    except OSError:
        pass
    finally:
        os.close(fd)
    return None


def cpu():
    data = list(map(int, read(PROC / "stat").splitlines()[0].split()[1:9]))
    return sum(data), data[3] + data[4]


def cpu_frequency():
    frequencies = []
    for line in read(PROC / "cpuinfo").splitlines():
        field, _, value = line.partition(":")
        if field.strip() != "cpu MHz":
            continue
        try:
            mhz = float(value)
        except ValueError:
            continue
        if mhz > 0 and math.isfinite(mhz):
            frequencies.append(mhz / 1000)
    if not frequencies:
        for path in CPU_SYS.glob("cpufreq/policy*/scaling_cur_freq"):
            khz = number(read(path))
            if khz > 0:
                frequencies.append(khz / 1_000_000)
    return round(sum(frequencies) / len(frequencies), 2) if frequencies else None


def cpu_temperature():
    temperatures = []
    for sensor in HWMON.glob("hwmon*"):
        driver = read(sensor / "name").strip()
        if driver not in ("coretemp", "k10temp", "k8temp", "zenpower", "cpu_thermal", "cpu-thermal"):
            continue
        preferred = []
        fallback = []
        for path in sensor.glob("temp*_input"):
            label = read(path.with_name(path.name.replace("_input", "_label"))).strip()
            if label == "Tdie" or label.startswith("Package id"):
                values = preferred
            elif path.name == "temp1_input" or label == "Tctl":
                values = fallback
            else:
                continue
            value = ssd_monitor.integer(read(path).strip())
            if value is not None:
                values.append(value / 1000)
        temperatures.extend(preferred or fallback)
    return max(temperatures, default=None)


def load(current, previous):
    if previous is None:
        return None
    total = current[0] - previous[0]
    idle = max(0, current[1] - previous[1])
    return round(100 * max(0, total - idle) / max(1, total))


def emit(data):
    print(json.dumps(data, separators=(",", ":")), flush=True)


def compact():
    previous = None
    last_report = None
    while True:
        current = cpu()
        capacity, available, _, _ = memory()
        report = {"cpu": load(current, previous),
                  "ram": round(100 * (capacity - available) / max(capacity, 1))}
        if report != last_report:
            emit(report)
            last_report = report
        previous = current
        time.sleep(2)


def disk_counters():
    drives = {}
    for line in read(PROC / "diskstats").splitlines():
        row = line.split()
        if len(row) <= 10:
            continue
        device = Path("/sys/block") / row[2]
        if (device / "device").exists():
            drives[row[2]] = (int(row[5]) * 512, int(row[9]) * 512)
    return drives


def network_counters():
    interfaces = {}
    for line in read(PROC / "net" / "dev").splitlines()[2:]:
        name, separator, data = line.rpartition(":")
        values = data.split()
        if separator and name.strip() != "lo" and len(values) >= 9:
            interfaces[name.strip()] = (int(values[0]), int(values[8]))
    return interfaces


def network_connection(interfaces):
    routes = []
    for line in read(PROC / "net/route").splitlines()[1:]:
        fields = line.split()
        if len(fields) < 8 or fields[0] not in interfaces or (fields[1], fields[7]) != ("00000000", "00000000"):
            continue
        try:
            flags, metric = int(fields[3], 16), int(fields[6])
        except ValueError:
            continue
        if flags & 1 and not flags & 0x200:
            routes.append((metric, fields[0]))
    if not routes:
        for line in read(PROC / "net/ipv6_route").splitlines():
            fields = line.split()
            if len(fields) < 10 or fields[-1] not in interfaces or fields[:2] != ["0" * 32, "00"]:
                continue
            try:
                flags, metric = int(fields[8], 16), int(fields[5], 16)
            except ValueError:
                continue
            if flags & 1 and not flags & 0x200:
                routes.append((metric, fields[-1]))
    if routes:
        name = min(routes)[1]
    else:
        active = [name for name in interfaces if read(SYS_NET / name / "operstate").strip() == "up"]
        if not active:
            return None
        name = min(active, key=lambda name: (not (SYS_NET / name / "device").exists(), name))
    interface = SYS_NET / name
    if (interface / "wireless").exists() or (interface / "phy80211").exists():
        return "Wi-Fi"
    if read(interface / "type").strip() == "1" and ((interface / "device").exists() or name.startswith(("eth", "en"))):
        return "Ethernet"
    return name


def filesystem_usage(disk):
    return {"total": disk.f_frsize * disk.f_blocks, "free": disk.f_frsize * disk.f_bavail,
            "used": disk.f_frsize * (disk.f_blocks - disk.f_bfree)}


def drive_filesystems(drives, root_usage):
    namespace_ids = {path.name: drive["id"] for drive in drives for path in drive["devices"].values()}
    if not namespace_ids:
        return {}
    btrfs_sources = {}
    for directory in BTRFS.glob("*/devices"):
        members = tuple(sorted(path.name for path in directory.glob("*")))
        btrfs_sources.update((name, members) for name in members)

    mounts = {}
    for line in read(PROC / "self/mountinfo").splitlines():
        mount, _, filesystem = line.partition(" - ")
        fields, fs = mount.split(), filesystem.split()
        if len(fields) < 5 or len(fs) < 2:
            continue
        path = MOUNT_ESCAPE.sub(lambda match: chr(int(match[1], 8)), fields[4])
        mounts[path] = fs[:2]

    seen = set()
    best = {}
    for mountpoint in sorted(mounts, key=lambda path: (len(path), path)):
        kind, source = mounts[mountpoint]
        if not source.startswith("/dev/"):
            continue
        source = MOUNT_ESCAPE.sub(lambda match: chr(int(match[1], 8)), source)
        device = Path(source).resolve().name
        members = btrfs_sources.get(device, (device,)) if kind == "btrfs" else (device,)
        if members in seen:
            continue
        seen.add(members)
        nodes = list(members)
        visited = set()
        ids = set()
        while nodes:
            node = nodes.pop()
            if node in visited:
                continue
            visited.add(node)
            match = NVME_PARTITION.fullmatch(node)
            drive_id = namespace_ids.get(match[1] if match else node)
            if drive_id:
                ids.add(drive_id)
            else:
                children = list((CLASS_BLOCK / node / "slaves").glob("*"))
                if not children:
                    ids.add(None)
                nodes.extend(child.name for child in children)
        if len(ids) != 1 or None in ids:
            continue
        drive_id = ids.pop()
        current = best.get(drive_id)
        if current and current[0] == "/":
            continue
        try:
            usage = root_usage if mountpoint == "/" else filesystem_usage(os.statvfs(mountpoint))
        except OSError:
            continue
        if not current or usage["total"] > current[1]["total"]:
            best[drive_id] = mountpoint, usage
    return best


def latest_drive_health(drive_ids, db_path, runtime_path, now):
    data = {drive_id: {} for drive_id in drive_ids}
    timestamps = {}
    if db_path.is_file():
        try:
            with closing(sqlite3.connect(db_path.as_uri() + "?mode=ro", uri=True, timeout=0.1)) as db:
                for drive_id in drive_ids:
                    row = db.execute("""
                        SELECT time, health, lifetime FROM history
                        WHERE drive = ? AND time BETWEEN ? AND ? ORDER BY time DESC LIMIT 1
                    """, (drive_id, now - ssd_monitor.RETENTION, now)).fetchone()
                    if row:
                        timestamps[drive_id], health, lifetime = row
                        data[drive_id].update(health=health, lifetime=lifetime)
        except sqlite3.Error:
            pass
    batch = ssd_monitor.pending(runtime_path)
    for ts, drive_id, health, lifetime, _ in batch.get("history", []):
        if drive_id in data and max(timestamps.get(drive_id, 0), now - ssd_monitor.RETENTION) <= ts <= now:
            timestamps[drive_id] = ts
            data[drive_id].update(health=health, lifetime=lifetime)
    if 0 <= now - batch.get("updated", 0) <= 4 * ssd_monitor.INTERVAL:
        live = batch.get("live", {})
        for drive_id, metrics in data.items():
            sample = live.get(drive_id, {})
            metrics.update({key: sample[key] for key in ("health", "lifetime", "temp") if sample.get(key) is not None})
    return data


@lru_cache(maxsize=1)
def read_cached_drive_health(drive_ids, db_path, runtime_path, sample_period):
    return latest_drive_health(drive_ids, db_path, runtime_path, int(time.time()))


def cached_drive_health(drive_ids):
    state_home = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state").absolute()
    runtime_home = Path(os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}")
    return read_cached_drive_health(tuple(drive_ids), state_home / "lucid/ssd-monitor.sqlite3",
                                    runtime_home / "lucid/ssd-monitor.json", int(time.monotonic()) // 10)


def disk_drive_summary(drives, speeds, root_usage):
    filesystems = drive_filesystems(drives, root_usage)
    cached = cached_drive_health(drive["id"] for drive in drives) if drives else {}
    result = []
    for drive in drives:
        drive_id = drive["id"]
        paths = list(drive["devices"].values())
        sizes = [number(read(path / "size")) for path in paths]
        rates = [speeds[path.name] for path in paths if path.name in speeds]
        model = drive["model"]
        mount, usage = filesystems.get(drive_id, ("", {"total": None, "used": None, "free": None}))
        label = "System" if mount == "/" else Path(mount).name if mount else paths[0].name if paths else model
        health = cached.get(drive_id, {})
        result.append({
            "id": drive_id, "model": model, "label": label, "capacity": sum(sizes) * 512 if sizes and all(sizes) else None,
            "read": sum(pair[0] for pair in rates) if rates else None,
            "write": sum(pair[1] for pair in rates) if rates else None,
            "peakWrite": SSD_PEAK_WRITE.get(model.split()[-1]) if model else None,
            "health": health.get("health"), "lifetime": health.get("lifetime"),
            "temp": drive["temp"] if drive["temp"] is not None else health.get("temp"),
            **usage,
        })
    return result


def gpu_temperature(device):
    if read(device / "power" / "runtime_status").strip() == "suspended":
        return None
    for sensor in sorted(device.glob("hwmon/hwmon*/temp1_input")):
        try:
            return int(read(sensor)) / 1000
        except ValueError:
            continue
    return None


def gpu_devices(include_temperature=False):
    devices = []
    for card in sorted(DRM.glob("card[0-9]*")):
        if not card.name[4:].isdigit():
            continue
        device = card / "device"
        vendor = read(device / "vendor").strip()
        if not vendor:
            continue
        label = {"0x8086": "Intel", "0x1002": "AMD", "0x10de": "NVIDIA"}.get(vendor, card.name)
        busy = read(device / "gpu_busy_percent").strip()
        used = read(device / "mem_info_vram_used").strip()
        metrics = {"id": device.resolve().name, "label": label, "sampled": False,
                   "busy": int(busy) if busy.isdecimal() else None,
                   "used": int(used) if used.isdecimal() else None,
                   "total": number(read(device / "mem_info_vram_total"))}
        metrics["system"] = vendor == "0x8086" and not metrics["total"] and not used
        if include_temperature:
            metrics["temperature"] = gpu_temperature(device)
        devices.append(metrics)
    return devices


def gpu_clients(path, seen):
    # Read detailed counters only for DRM descriptors. Browsers can have
    # thousands of unrelated files open, including very large fdinfo records.
    try:
        with os.scandir(path / "fd") as descriptors:
            for fd in descriptors:
                try:
                    if not os.readlink(fd.path).startswith("/dev/dri/"):
                        continue
                except OSError:
                    continue
                data = fields(read(path / "fdinfo" / fd.name))
                driver = data.get("drm-driver", "").strip()
                address = data.get("drm-pdev", "").strip()
                client = data.get("drm-client-id", "").strip()
                key = (driver, address, client)
                if driver and client and key not in seen:
                    seen.add(key)
                    yield key, data
    except OSError:
        return


def gpu_resident_bytes(data, system):
    # i915 names its integrated regions system0, system1, etc. A missing
    # counter differs from a driver explicitly reporting zero resident bytes.
    prefixes = ("drm-resident-system",) if system else ("drm-resident-vram", "drm-resident-local")
    amounts = []
    for field, raw in data.items():
        if not field.startswith(prefixes):
            continue
        parts = raw.split()
        if not parts or not parts[0].isdecimal():
            continue
        scale = {"B": 1, "KiB": 1024, "MiB": 1024 ** 2}.get(parts[1] if len(parts) > 1 else "B")
        if scale is not None:
            amounts.append(int(parts[0]) * scale)
    return sum(amounts) if amounts else None


def gpu_sample(previous, elapsed):
    devices = gpu_devices(include_temperature=True)
    by_id = {device["id"]: device for device in devices}
    current, rows, loads = {}, {}, {}
    for (pid, start), name, group, client in processes("gpu"):
        (driver, address, client_id), data = client
        device = by_id.get(address)
        system = device["system"] if device else driver == "i915"
        gpu_id = address or driver
        identity = (pid, start, gpu_id)
        if identity not in rows:
            rows[identity] = {"pid": pid, "start": start, "name": name, "group": group,
                              "gpuId": gpu_id, "gpu": device["label"] if device else driver,
                              "system": system, "value": None, "other": None}
        row = rows[identity]
        memory = gpu_resident_bytes(data, system)
        if memory is not None:
            row["other"] = (row["other"] or 0) + memory
            if device and system:
                device["used"] = (device["used"] or 0) + memory

        for field, raw in data.items():
            if not field.startswith("drm-engine-") or not raw.strip().endswith(" ns"):
                continue
            engine = field.removeprefix("drm-engine-")
            key = (identity, driver, client_id, engine)
            current[key] = number(raw)
            if not previous or key not in previous or current[key] < previous[key]:
                continue
            percent = rate(current[key], previous[key], elapsed) / 10_000_000
            row["value"] = (row["value"] or 0) + percent
            capacity = max(1, number(data.get("drm-engine-capacity-" + engine, "")))
            engines = loads.setdefault(gpu_id, {})
            engines[engine] = engines.get(engine, 0) + percent / capacity

    # Concurrent render and video work overlap. Estimate load from the busiest
    # engine class, and prefer hardware-wide counters when the driver has one.
    for device in devices:
        engines = loads.get(device["id"])
        if device["busy"] is None and engines:
            device["busy"] = min(100, round(max(engines.values()), 1))
            device["sampled"] = True
    for row in rows.values():
        if row["value"] is not None:
            row["value"] = round(row["value"], 1)
    ordered = sorted(rows.values(), key=lambda row: (-(row["value"] or 0), -(row["other"] or 0), row["pid"]))
    return current, None, {"summary": {"devices": devices}, "rows": ordered, "ready": previous is not None}


def process_group(name, cgroup):
    if name in ("docker", "dockerd", "docker-proxy", "dockerd-rootless") or DOCKER_CGROUP.search(cgroup):
        return "Docker"
    return name


def processes(tab):
    clients = set()
    for path in sorted(PROC.iterdir(), key=lambda entry: entry.name):
        if not path.name.isdecimal():
            continue
        head, sep, tail = read(path / "stat").rpartition(")")
        stat = tail.split()
        if not sep or len(stat) < 22 or stat[0] == "Z":
            continue
        if tab == "disk":
            io = fields(read(path / "io"))
            if "read_bytes" not in io:
                continue
            counters = [number(io.get(k, "")) for k in ("read_bytes", "write_bytes")]
        elif tab == "gpu":
            for client in gpu_clients(path, clients):
                name = head.partition("(")[2]
                yield (int(path.name), stat[19]), name, process_group(name, read(path / "cgroup")), client
            continue
        else:
            counters = [int(stat[11]) + int(stat[12]), max(0, int(stat[21])) * PAGE]
        name = head.partition("(")[2]
        yield (int(path.name), stat[19]), name, process_group(name, read(path / "cgroup")), counters


def rate(value, previous, elapsed):
    return max(0, value - previous) / elapsed


def io_rates(current, previous, elapsed):
    previous = previous or {}
    return {name: [round(rate(value, old, elapsed)) for value, old in zip(values, previous.get(name, values))]
            for name, values in current.items()}


def totals(tab, previous, elapsed):
    if tab == "cpu":
        current = cpu()
        return current, {"busy": load(current, previous), "cores": os.cpu_count(), "load": os.getloadavg()[0],
                         "frequencyGHz": cpu_frequency(), "temperature": cpu_temperature()}
    if tab == "ram":
        capacity, available, swap, swap_free = memory()
        return None, {"used": capacity - available, "total": capacity, "available": available,
                      "swap": swap - swap_free, "swapTotal": swap, "tmp": tmp_usage()}
    if tab == "disk":
        current = disk_counters()
        speeds = io_rates(current, previous, elapsed)
        usage = filesystem_usage(os.statvfs("/"))
        ssds = [name for name in current if read(Path("/sys/block") / name / "queue/rotational").strip() == "0"]
        return current, {**usage, "read": sum(pair[0] for pair in speeds.values()),
                         "write": sum(pair[1] for pair in speeds.values()), "ssds": ssds,
                         "drives": disk_drive_summary(ssd_monitor.discover(), speeds, usage)}
    if tab == "network":
        current = network_counters()
        speeds = io_rates(current, previous, elapsed)
        return current, {"receive": sum(pair[0] for pair in speeds.values()),
                         "send": sum(pair[1] for pair in speeds.values()), "interfaces": speeds,
                         "connection": network_connection(current)}
    return None, {"devices": gpu_devices()}


def sample(tab, previous, previous_total, elapsed):
    if tab == "gpu":
        return gpu_sample(previous, elapsed)
    if tab == "overview":
        snapshots = {detail: totals(detail, (previous_total or {}).get(detail), elapsed)
                     for detail in DETAIL_TABS}
        return {}, {detail: result[0] for detail, result in snapshots.items()}, {
            "summary": {detail: result[1] for detail, result in snapshots.items()}, "rows": [], "ready": True}
    if tab == "network":
        current_total, summary = totals(tab, previous_total, elapsed)
        rows = [{"name": name, "value": speed[0], "other": speed[1]}
                for name, speed in sorted(summary["interfaces"].items())]
        return {}, current_total, {"summary": summary, "rows": rows, "ready": previous is not None}
    current = {}
    rows = []
    for key, name, group, counters in processes(tab):
        last = previous.get(key) if previous is not None else None
        current[key] = counters
        delta = [rate(value, last[i], elapsed) for i, value in enumerate(counters)] if last and tab != "ram" else [0, 0]
        if tab == "cpu":
            value, other = round(100 * delta[0] / TICKS, 1), counters[1]
        elif tab == "ram":
            value, other = counters[1], 0
            if value == 0:
                continue
        elif tab == "disk":
            value, other = map(round, delta)
        rows.append({"pid": key[0], "start": key[1], "name": name, "group": group, "value": value, "other": other})
    rows.sort(key=lambda row: (-row["value"] - (row["other"] if tab == "disk" else 0),
                               -row["other"], row["pid"]))
    current_total, summary = totals(tab, previous_total, elapsed)
    return current, current_total, {"summary": summary, "rows": rows, "ready": previous is not None or tab == "ram"}


def main():
    tab = sys.argv[1]
    if tab == "compact":
        compact()
        return
    if tab != "overview" and tab not in DETAIL_TABS:
        raise SystemExit(2)
    previous, total, timestamp = None, None, time.monotonic()
    while True:
        warming = previous is None
        now = time.monotonic()
        previous, total, report = sample(tab, previous, total, max(0.1, now - timestamp))
        emit(report)
        timestamp = now
        time.sleep(0.55 if warming else 1.5)


if __name__ == "__main__":
    main()
