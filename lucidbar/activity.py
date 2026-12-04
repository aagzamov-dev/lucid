"""Compact system counters and on-demand process statistics for Lucid."""
import json
import os
from pathlib import Path
import sys
import time

PROC = Path("/proc")
PAGE = os.sysconf("SC_PAGE_SIZE")
TICKS = os.sysconf("SC_CLK_TCK")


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


def cpu():
    data = list(map(int, read(PROC / "stat").splitlines()[0].split()[1:9]))
    return sum(data), data[3] + data[4]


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
    while True:
        current = cpu()
        capacity, available, _, _ = memory()
        emit({"cpu": load(current, previous), "ram": round(100 * (capacity - available) / max(capacity, 1))})
        previous = current
        time.sleep(2)


def disk_counters():
    drives = [row for line in read(PROC / "diskstats").splitlines()
              if (row := line.split()) and len(row) > 10 and
              (Path("/sys/block") / row[2] / "device").exists()]
    return [sum(int(row[i]) for row in drives) * 512 for i in (5, 9)]


def gpu_devices():
    devices = []
    for card in sorted(Path("/sys/class/drm").glob("card[0-9]*")):
        if not card.name[4:].isdigit():
            continue
        device = card / "device"
        vendor = read(device / "vendor").strip()
        if not vendor:
            continue
        label = {"0x8086": "Intel", "0x1002": "AMD", "0x10de": "NVIDIA"}.get(vendor, card.name)
        busy = read(device / "gpu_busy_percent").strip()
        devices.append({"label": label, "busy": number(busy) if busy else None,
                        "used": number(read(device / "mem_info_vram_used")),
                        "total": number(read(device / "mem_info_vram_total"))})
    return devices


def gpu_process(path, clients):
    try:
        descriptors = list((path / "fdinfo").iterdir())
    except OSError:
        return None
    running = memory_used = 0
    found = False
    for fd in descriptors:
        data = fields(read(fd))
        driver = data.get("drm-driver", "").strip()
        client = data.get("drm-client-id", "").strip()
        key = (driver, data.get("drm-pdev", "").strip(), client)
        if not driver or not client or key in clients:
            continue
        clients.add(key)
        found = True
        running += sum(number(v) for k, v in data.items() if k.startswith("drm-engine-") and v.strip().endswith(" ns"))
        memory_used += 1024 * sum(number(data.get(k, "")) for k in ("drm-resident-vram", "drm-resident-local0"))
    return [running, memory_used] if found else None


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
            counters = gpu_process(path, clients)
            if counters is None:
                continue
        else:
            counters = [int(stat[11]) + int(stat[12]), max(0, int(stat[21])) * PAGE]
        yield (int(path.name), stat[19]), head.partition("(")[2], counters


def rate(value, previous, elapsed):
    return max(0, value - previous) / elapsed


def totals(tab, previous, elapsed):
    if tab == "cpu":
        current = cpu()
        return current, {"busy": load(current, previous), "cores": os.cpu_count(), "load": os.getloadavg()[0]}
    if tab == "ram":
        capacity, available, swap, swap_free = memory()
        return None, {"used": capacity - available, "total": capacity, "available": available,
                      "swap": swap - swap_free, "swapTotal": swap}
    if tab == "disk":
        current = disk_counters()
        speed = [round(rate(v, previous[i], elapsed)) for i, v in enumerate(current)] if previous else [0, 0]
        disk = os.statvfs("/")
        return current, {"total": disk.f_frsize * disk.f_blocks, "free": disk.f_frsize * disk.f_bavail,
                         "read": speed[0], "write": speed[1]}
    return None, {"devices": gpu_devices()}


def sample(tab, previous, previous_total, elapsed):
    current = {}
    rows = []
    for key, name, counters in processes(tab):
        last = previous.get(key) if previous is not None else None
        current[key] = counters
        delta = [rate(value, last[i], elapsed) for i, value in enumerate(counters)] if last else [0, 0]
        if tab == "cpu":
            value, other = round(100 * delta[0] / TICKS, 1), counters[1]
        elif tab == "ram":
            value, other = counters[1], 0
            if value == 0:
                continue
        elif tab == "disk":
            value, other = map(round, delta)
        else:
            value, other = round(delta[0] / 10_000_000, 1), counters[1]
        rows.append({"pid": key[0], "name": name, "value": value, "other": other})
    rows.sort(key=lambda row: (-row["value"] - (row["other"] if tab == "disk" else 0),
                               -row["other"], row["pid"]))
    current_total, summary = totals(tab, previous_total, elapsed)
    return current, current_total, {"summary": summary, "rows": rows, "ready": previous is not None or tab == "ram"}


def main():
    tab = sys.argv[1]
    if tab == "compact":
        compact()
        return
    if tab not in ("cpu", "ram", "disk", "gpu"):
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
