"""Stream a 60-second, in-memory investigation of writes to one NVMe drive."""

import argparse
from collections import Counter, defaultdict
from itertools import islice
import json
import os
from pathlib import Path
import re
import signal
import stat
import sys
import time

if __package__:
    from . import ssd_monitor as monitor
else:
    import ssd_monitor as monitor

DURATION = 60
INTERVAL = 2
GROUP_ROOT = Path("/sys/fs/cgroup")
BTRFS = Path("/sys/fs/btrfs")
PROC = monitor.PROC
MAX_PROCESSES = 4096
MAX_GROUPS = 2048
MAX_FILE_PROCESSES = 64
MAX_FDS = 96
MAX_REMEMBERED = 8192
CONTAINER = re.compile(r"(?:docker-)?([a-f0-9]{64})(?:\.scope)?")
MOUNT_ESCAPE = re.compile(r"\\([0-7]{3})")
NAMESPACE = re.compile(r"(nvme\d+(?:c\d+)?n\d+)(?:p\d+)?")


def ranked(values, limit=None):
    return sorted(values, key=lambda name: (-values[name], name))[:limit]


def rows(values, limit=None):
    return [{"name": name, "written": values[name]} for name in ranked(values, limit) if values[name]]


def counter_changes(current, before):
    changes = {}
    for key, value in current.items():
        change = monitor.delta(value, before.get(key, 0))
        if change:
            changes[key] = change
    return changes


def bounded(values, limit):
    result = monitor.attributed(limit, values)
    result.pop("Unattributed", None)
    return result


def split_writes(written, user_apps, system_services, container_bytes, *, root, users, own_user, system):
    apps = bounded(user_apps, written)
    raw_apps = sum(user_apps.values())
    remaining = written - sum(apps.values())
    services = {f"System · {name}": size for name, size in system_services.items()}
    system_named = sum(services.values())
    services["Other system services"] = max(0, system - system_named)
    groups = {
        **services,
        "User session and other": max(0, own_user - raw_apps),
        "Other users": max(0, users - max(own_user, raw_apps)),
    }
    # The root counter covers the whole device. Its excess over named
    # cgroups cannot distinguish kernel activity from other missing owners.
    grouped_budget = remaining if root is None else max(0, min(written, root) - sum(apps.values()))
    breakdown = bounded({name: size for name, size in groups.items() if size}, grouped_budget)
    unassigned = remaining - sum(breakdown.values())
    if unassigned:
        breakdown["Kernel / unassigned"] = unassigned
    docker_budget = apps.get("Docker", 0) + breakdown.get("System · Docker", 0)
    containers = bounded(container_bytes, docker_budget)
    return breakdown, apps, containers


def io_stat(directory, devices):
    totals = {}
    for line in monitor.read(directory / "io.stat").splitlines():
        dev, *fields = line.split()
        if dev in devices:
            for field in fields:
                if field.startswith("wbytes="):
                    value = monitor.integer(field.partition("=")[2])
                    if value is not None:
                        totals[dev] = value
                    break
    return totals


def container_id(path):
    if path.name.startswith("docker-") or path.parent.name == "docker":
        found = CONTAINER.fullmatch(path.name)
        if found:
            return found[1]
    return None


def group_rows(root, devices, *, include_units=False):
    units, containers = {}, {}
    for path, directories, _ in islice(os.walk(root), MAX_GROUPS):
        directory = Path(path)
        if directory == root:
            continue
        container = container_id(directory)
        named_parent = any(name.endswith((".scope", ".service", ".mount"))
                           for name in directory.relative_to(root).parts[:-1])
        if container:
            directories.clear()

        app = None
        if include_units and not named_parent and directory.name.endswith((".service", ".scope", ".mount")):
            app = "Docker" if monitor.DOCKER.fullmatch(directory.name) else directory.name

        if app or container:
            try:
                inode = directory.stat().st_ino
            except OSError:
                continue
            for device, written in io_stat(directory, devices).items():
                if app:
                    units[(inode, device)] = (app, written)
                if container:
                    containers[(inode, device)] = (container, written)
    return units, containers


def group_changes(current, before):
    values = {key: size for key, (_, size) in current.items()}
    previous = {key: size for key, (_, size) in before.items()}
    groups = defaultdict(Counter)
    for (inode, device), change in counter_changes(values, previous).items():
        name = current[(inode, device)][0]
        groups[device][name] += change
    return groups


def docker_names():
    names = monitor.command(["docker", "ps", "--no-trunc", "--format", "{{.ID}}\t{{.Names}}"])
    return dict(line.split("\t", 1) for line in names.splitlines() if "\t" in line)


def backing_namespaces(name):
    pending = [name]
    devices = set()
    seen = set()
    while pending:
        node = pending.pop()
        if node in seen:
            continue
        seen.add(node)
        match = NAMESPACE.fullmatch(node)
        if match:
            devices.add(match[1])
        else:
            children = list((monitor.CLASS_BLOCK / node / "slaves").glob("*"))
            if not children:
                return set()
            pending.extend(path.name for path in children)
    return devices


def btrfs_filesystems(root, selected):
    sources = {}
    commits = []
    for directory in root.glob("*/devices"):
        try:
            devices = {device.name: backing_namespaces(device.name) for device in directory.iterdir()}
        except OSError:
            continue
        all_namespaces = set().union(*devices.values())
        if any(not names for names in devices.values()):
            all_namespaces.add("unknown")
        for name in devices:
            sources[name] = all_namespaces
        if all_namespaces and all_namespaces <= selected:
            commits.append(directory.parent / "commit_stats")
    return sources, commits


def mount_ids(mountinfo, selected, btrfs_sources):
    accepted = set()
    for line in mountinfo.splitlines():
        mount, _, filesystem = line.partition(" - ")
        fields = filesystem.split()
        if len(fields) < 2 or not fields[1].startswith("/dev/"):
            continue
        source = MOUNT_ESCAPE.sub(lambda match: chr(int(match[1], 8)), fields[1])
        device = Path(source).resolve().name
        drives = btrfs_sources.get(device) if fields[0] == "btrfs" else None
        if drives is None:
            drives = backing_namespaces(device)
        if drives and drives <= selected:
            accepted.add(mount.split()[0])
    return accepted


def open_files(process, allowed, limit):
    files = []
    try:
        with os.scandir(process / "fd") as entries:
            for entry in islice(entries, limit):
                details = dict(line.split(":\t", 1) for line in
                               monitor.read(process / "fdinfo" / entry.name).splitlines() if ":\t" in line)
                if details.get("mnt_id") not in allowed:
                    continue
                try:
                    mode = int(details.get("flags", ""), 8) & os.O_ACCMODE
                    if mode not in (os.O_WRONLY, os.O_RDWR):
                        continue
                    target = os.readlink(entry.path)
                    info = entry.stat()
                    if not stat.S_ISREG(info.st_mode):
                        continue
                    inode = monitor.integer(details.get("ino"))
                    if inode is not None and inode != info.st_ino:
                        continue
                    if (target.startswith("/") and not target.endswith(" (deleted)")
                            and target == os.readlink(entry.path)):
                        files.append(((info.st_dev, info.st_ino), info.st_mtime_ns, target))
                except (OSError, ValueError):
                    continue
    except OSError:
        pass
    return files


class FileChanges:
    def __init__(self):
        self.last = {}
        self.counts = Counter()

    def add(self, observed):
        for key, (mtime, name, path) in observed.items():
            previous = self.last.pop(key, None)
            if previous and previous[0] != mtime and previous[2] == path:
                self.counts[(name, path)] += 1
            self.last[key] = (mtime, name, path)
        while len(self.last) > MAX_REMEMBERED:
            self.last.pop(next(iter(self.last)))
        if len(self.counts) > MAX_REMEMBERED:
            self.counts = Counter(dict(self.counts.most_common(MAX_REMEMBERED // 2)))

    def rows(self):
        return [{"name": name, "path": path, "changes": count}
                for (name, path), count in self.counts.most_common(20)]


def processes(proc):
    table = {}
    try:
        directories = islice((entry for entry in proc.iterdir() if entry.name.isdecimal()), MAX_PROCESSES)
        for directory in directories:
            pid = int(directory.name)
            prefix, _, fields = monitor.read(directory / "stat").rpartition(")")
            _, _, name = prefix.partition("(")
            fields = fields.split()
            if len(fields) < 20:
                continue
            parent = monitor.integer(fields[1])
            started = monitor.integer(fields[19])
            if parent is None or started is None:
                continue
            written = None
            for line in monitor.read(directory / "io").splitlines():
                if line.startswith("write_bytes:"):
                    written = monitor.integer(line.partition(":")[2].strip())
                    break
            table[pid] = {"pid": pid, "name": name, "parent": parent, "started": started, "written": written}
    except OSError:
        pass
    return table


def process_changes(current, before, since):
    known = {}
    for pid, process in current.items():
        written = process["written"]
        if written is None:
            continue
        prior = before.get(pid)
        baseline = None
        if prior and prior["started"] == process["started"]:
            baseline = prior["written"]
        elif process["started"] >= since:
            baseline = 0
        written = monitor.delta(written, baseline)
        if not written:
            continue
        parent_pid = process["parent"]
        parent = current.get(parent_pid)
        label = f"{parent['name']} ({parent_pid})" if parent else str(parent_pid) if parent_pid else ""
        known[(pid, process["started"])] = {
            "pid": pid, "name": process["name"], "parent": label, "written": written,
        }
    return known


def process_name(directory, proc, fallback, containers, known_apps):
    for record in monitor.read(directory / "cgroup").splitlines():
        if not record.startswith("0::"):
            continue
        path = GROUP_ROOT / record[4:].lstrip("/")
        for unit in (path, *path.parents):
            ident = container_id(unit)
            if ident:
                return containers.get(ident, ident[:12])
            if unit not in known_apps:
                known_apps[unit] = monitor.app_name(unit, proc)
            if known_apps[unit]:
                return known_apps[unit]
    return fallback


def commit_counters(paths):
    counts = {}
    for path in paths:
        for line in monitor.read(path).splitlines():
            if line.startswith("commits "):
                value = monitor.integer(line.split()[-1])
                if value is not None:
                    counts[path] = value
                break
    return counts


class Investigation:
    def __init__(self, drive, proc=PROC, group_root=GROUP_ROOT, btrfs=BTRFS):
        self.drive = drive
        self.proc = proc
        self.group_root = group_root
        self.user_root = group_root / "user.slice" / monitor.CGROUP.name
        self.device_ids = set(drive["devices"])
        self.namespaces = {device.name for device in drive["devices"].values()}
        self.btrfs_mounts, self.commit_paths = btrfs_filesystems(btrfs, self.namespaces)
        self.container_names = {}
        self.file_cursor = 0
        self.files = FileChanges()
        self.written = 0
        self.apps = Counter()
        self.breakdown = Counter()
        self.containers = Counter()
        self.processes = {}
        self.spikes = []

    def snapshot(self):
        roots = {"root": self.group_root, "users": self.group_root / "user.slice",
                 "own_user": self.user_root, "system": self.group_root / "system.slice"}
        # Use the same top-level user app boundaries as the monitor.
        apps = monitor.cgroup_counters(self.user_root, self.proc)
        system, system_docker = group_rows(roots["system"], self.device_ids, include_units=True)
        _, user_docker = group_rows(self.user_root, self.device_ids)
        return {
            "block": monitor.block_counters(self.drive),
            "totals": {name: io_stat(path, self.device_ids) for name, path in roots.items()},
            "apps": apps, "system": system, "docker": {**system_docker, **user_docker},
            "processes": processes(self.proc), "commits": commit_counters(self.commit_paths),
            "boot_ticks": int(time.clock_gettime(time.CLOCK_BOOTTIME) * os.sysconf("SC_CLK_TCK")),
        }

    def file_observations(self, current, writers):
        selected = sorted({entry["pid"] for entry in writers.values()},
                          key=lambda pid: -writers[(pid, current[pid]["started"])]["written"])
        selected = selected[:MAX_FILE_PROCESSES // 2]
        pids = sorted(current)
        if pids:
            start = self.file_cursor % len(pids)
            selected.extend((pids[start:] + pids[:start])[:MAX_FILE_PROCESSES - len(selected)])
            self.file_cursor += MAX_FILE_PROCESSES // 2

        observed = {}
        mount_cache = {}
        app_cache = {}
        deadline = time.monotonic() + 0.45
        for pid in dict.fromkeys(selected):
            if time.monotonic() >= deadline:
                break
            directory = self.proc / str(pid)
            mounts = monitor.read(directory / "mountinfo")
            if mounts not in mount_cache:
                mount_cache[mounts] = mount_ids(mounts, self.namespaces, self.btrfs_mounts)
            if not mount_cache[mounts]:
                continue
            files = open_files(directory, mount_cache[mounts], MAX_FDS)
            if files:
                name = process_name(directory, self.proc, current[pid]["name"],
                                    self.container_names, app_cache)
                for key, mtime, path in files:
                    observed.setdefault(key, (mtime, name, path))
        return observed

    def record(self, current, before, timestamp):
        groups = {name: group_changes(current[name], before[name]) for name in ("apps", "system", "docker")}
        totals = {name: counter_changes(counters, before["totals"][name])
                  for name, counters in current["totals"].items()}
        written = 0
        contributors = Counter()
        for key, block in current["block"].items():
            prior = before["block"].get(key)
            change = monitor.delta(block[1], prior[1] if prior else None)
            if not change:
                continue
            device = key[0]
            sources = {name: counters.get(device, 0) for name, counters in totals.items()}
            root = current["totals"]["root"]
            previous_root = before["totals"]["root"]
            sources["root"] = (monitor.delta(root[device], previous_root[device])
                               if device in root and device in previous_root else None)
            breakdown, apps, containers = split_writes(change, groups["apps"][device],
                                                       groups["system"][device], groups["docker"][device],
                                                       **sources)
            written += change
            self.breakdown.update(breakdown)
            contributors.update(apps)
            for ident, size in containers.items():
                self.containers[self.container_names.get(ident, ident[:12])] += size

        self.written += written
        self.apps.update(contributors)
        writers = process_changes(current["processes"], before["processes"], before["boot_ticks"])
        for key, process in writers.items():
            total = self.processes.get(key, {}).get("written", 0)
            self.processes[key] = {**process, "written": process["written"] + total}
        if len(self.processes) > MAX_REMEMBERED:
            largest = sorted(self.processes, key=lambda key: -self.processes[key]["written"])
            self.processes = {key: self.processes[key] for key in largest[:MAX_REMEMBERED // 2]}
        self.files.add(self.file_observations(current["processes"], writers))
        if written:
            commits = {path: count for path, count in current["commits"].items() if path in before["commits"]}
            top_apps = rows(contributors, 5)
            self.spikes.append({
                "time": timestamp, "written": written, "name": top_apps[0]["name"] if top_apps else "Unattributed",
                "commits": sum(counter_changes(commits, before["commits"]).values()) if commits else None,
                "apps": top_apps,
            })
            self.spikes.sort(key=lambda row: -row["written"])
            del self.spikes[8:]

    def report(self, elapsed):
        return {
            "elapsed": elapsed, "written": self.written, "unattributed": sum(self.breakdown.values()),
            "breakdown": rows(self.breakdown), "apps": rows(self.apps), "containers": rows(self.containers),
            "processes": sorted(self.processes.values(), key=lambda row: (-row["written"], row["pid"]))[:20],
            "files": self.files.rows(), "spikes": self.spikes,
        }


class Stopped(KeyboardInterrupt):
    """The parent stopped the investigation."""


def stop(*_):
    raise Stopped


def stream(investigation, duration=DURATION, interval=INTERVAL):
    def emit(report):
        print(json.dumps(report, separators=(",", ":")), flush=True)

    started = time.monotonic()
    last = investigation.report(0)
    try:
        emit(last)
        previous = investigation.snapshot()
        if previous["docker"]:
            investigation.container_names = docker_names()
        investigation.files.add(investigation.file_observations(previous["processes"], {}))
        for offset in range(interval, duration + interval, interval):
            due = min(offset, duration)
            time.sleep(max(0, started + due - time.monotonic()))
            current = investigation.snapshot()
            investigation.record(current, previous, int(time.time()))
            last = investigation.report(due)
            emit(last)
            previous = current
            if due == duration:
                break
    except Stopped:
        elapsed = min(duration, int(time.monotonic() - started))
        emit({**last, "elapsed": elapsed})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("drive_id")
    args = parser.parse_args()
    drive = next((drive for drive in monitor.discover() if drive["id"] == args.drive_id), None)
    if drive is None:
        parser.error("Unknown NVMe drive")
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    try:
        stream(Investigation(drive))
    except (Stopped, BrokenPipeError):
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
