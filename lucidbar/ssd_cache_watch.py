"""Detect lifecycle changes in explicitly configured cache directories."""

import ctypes
from dataclasses import dataclass
import errno
import hashlib
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import time

SWEEP = 15 * 60
RECOVERY_SWEEP = 30
FAILED_SWEEP = 60
DU_TIMEOUT = 45
SHRINK = 1_000_000_000
REGROWTH = 256_000_000
MOUNTINFO = Path("/proc/self/mountinfo")
BOOT_ID = Path("/proc/sys/kernel/random/boot_id")
ESCAPE = re.compile(r"\\([0-7]{3})")

AT_FDCWD = -100
AT_SYMLINK_NOFOLLOW = 0x100
AT_NO_AUTOMOUNT = 0x800
STATX_TYPE = 0x0001
STATX_INO = 0x0100
STATX_SIZE = 0x0200
STATX_BTIME = 0x0800
STATX_FIELDS = STATX_TYPE | STATX_INO | STATX_SIZE


class Timestamp(ctypes.Structure):
    _fields_ = [("seconds", ctypes.c_int64), ("nanoseconds", ctypes.c_uint32), ("reserved", ctypes.c_int32)]


class Statx(ctypes.Structure):
    # The Linux statx structure is 256 bytes. Only the fields used below are named.
    _fields_ = [
        ("mask", ctypes.c_uint32), ("unused_header", ctypes.c_uint8 * 24),
        ("mode", ctypes.c_uint16), ("unused_mode", ctypes.c_uint16),
        ("ino", ctypes.c_uint64), ("size", ctypes.c_uint64),
        ("unused_size", ctypes.c_uint64 * 2),
        ("atime", Timestamp), ("btime", Timestamp), ("ctime", Timestamp), ("mtime", Timestamp),
        ("unused_rdev", ctypes.c_uint32 * 2), ("major", ctypes.c_uint32), ("minor", ctypes.c_uint32),
        ("unused_tail", ctypes.c_uint8 * 112),
    ]


STATX = getattr(ctypes.CDLL(None, use_errno=True), "statx", None)
if STATX:
    STATX.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_uint, ctypes.POINTER(Statx)]
    STATX.restype = ctypes.c_int


def read(path):
    try:
        return path.read_text(errors="surrogateescape").strip()
    except OSError:
        return ""


def mounts():
    result = []
    for line in read(MOUNTINFO).splitlines():
        mount, _, filesystem = line.partition(" - ")
        fields = mount.split()
        fs = filesystem.split()
        if len(fields) < 5 or len(fs) < 2:
            continue
        point = Path(ESCAPE.sub(lambda match: chr(int(match[1], 8)), fields[4]))
        identity = "\0".join((fields[3], fields[4], fs[0], fs[1]))
        digest = hashlib.blake2s(identity.encode(errors="surrogateescape"), digest_size=12).hexdigest()
        result.append((point, [len(point.parts), digest, fields[0]]))
    return result


def directory_status(path):
    """Return (identity, directory size), (None, None) for absent, or None for unknown."""
    try:
        for parent in reversed(path.parents):
            if not stat.S_ISDIR(parent.lstat().st_mode):
                return None
        if STATX:
            info = Statx()
            status = STATX(AT_FDCWD, os.fsencode(path), AT_SYMLINK_NOFOLLOW | AT_NO_AUTOMOUNT,
                           STATX_FIELDS | STATX_BTIME, ctypes.byref(info))
            if status == 0 and info.mask & STATX_FIELDS == STATX_FIELDS:
                if not stat.S_ISDIR(info.mode):
                    return None
                birth = None
                if info.mask & STATX_BTIME:
                    birth = info.btime.seconds * 1_000_000_000 + info.btime.nanoseconds
                return [os.makedev(info.major, info.minor), info.ino, birth], info.size
            if status != 0:
                error = ctypes.get_errno()
                if error not in (errno.ENOSYS, errno.EINVAL):
                    raise OSError(error, os.strerror(error))
        info = path.lstat()
        if stat.S_ISDIR(info.st_mode):
            return [info.st_dev, info.st_ino, getattr(info, "st_birthtime_ns", None)], info.st_size
    except FileNotFoundError:
        return None, None
    except OSError:
        pass
    return None


def same_directory(first, second, same_boot=True):
    return (first[1] == second[1] and (not same_boot or first[0] == second[0])
            and (first[2] is None or second[2] is None or first[2] == second[2]))


def event(now, name, kind, size=None):
    return {"time": now, "name": name, "kind": kind, "bytes": size if size and size > 0 else None}


def record_size(record, name, now, size, directory_size):
    previous = record.get("size")
    record["size"] = size
    record["sampled"] = now
    if record.get("loss") == "directory":
        if size > directory_size:
            record.pop("loss")
            return event(now, name, "regenerated", size)
        return None

    if previous is not None and previous - size >= SHRINK:
        record["loss"] = "size"
        record["low"] = min(size, record.get("low", size))
        return event(now, name, "shrunk", previous - size)
    if record.get("loss") == "size":
        lowest = min(size, record.get("low", size))
        record["low"] = lowest
        if size - lowest >= REGROWTH:
            record.pop("loss")
            record.pop("low")
            return event(now, name, "regenerated", size - lowest)
    return None


@dataclass
class Scan:
    name: str
    identity: list
    mount: list
    process: subprocess.Popen
    deadline: float
    expired: bool = False


class CacheWatch:
    def __init__(self, targets):
        self.targets = {name: Path(os.path.abspath(path)) for name, path in targets.items()}
        self.boot = read(BOOT_ID)
        self.scan = None
        self.retry = {}
        du = shutil.which("du")
        self.command = []
        if du:
            for program, arguments in (("nice", ("-n", "19")), ("ionice", ("-c", "3"))):
                binary = shutil.which(program)
                if binary:
                    self.command.extend((binary, *arguments))
            self.command.extend((du, "--dereference-args", "--apparent-size", "--block-size=1",
                                 "--one-file-system", "--summarize", "--"))

    def _start(self, name, identity, mount):
        if not self.command:
            return
        fd = None
        try:
            # Pin the probed directory so du cannot follow a replacement at the original path.
            fd = os.open(self.targets[name], os.O_PATH | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
            current = os.fstat(fd)
            if (current.st_dev, current.st_ino) != tuple(identity[:2]):
                return
            process = subprocess.Popen([*self.command, f"/proc/self/fd/{fd}"], pass_fds=(fd,),
                                       stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
            self.scan = Scan(name, identity, mount, process, time.monotonic() + DU_TIMEOUT)
        except OSError:
            self.retry[name] = time.monotonic() + FAILED_SWEEP
        finally:
            if fd is not None:
                os.close(fd)

    def _finish(self, now, state, observed):
        scan = self.scan
        if scan is None:
            return
        result = scan.process.poll()
        if result is None:
            if not scan.expired and time.monotonic() >= scan.deadline:
                scan.expired = True
                scan.process.kill()
            return
        self.scan = None
        with scan.process.stdout as output:
            text = output.read(256) if result == 0 and not scan.expired else b""
        try:
            size = int(text.split(b"\t", 1)[0])
        except ValueError:
            self.retry[scan.name] = time.monotonic() + FAILED_SWEEP
            return
        observation = observed.get(scan.name)
        if observation is None:
            return
        identity, directory_size, mount = observation
        if mount == scan.mount and same_directory(identity, scan.identity):
            return record_size(state[scan.name], scan.name, now, size, directory_size)

    def poll(self, now, state):
        if not self.targets:
            return []
        table = mounts()
        events = []
        observed = {}
        for name, path in self.targets.items():
            matched = [mount for point, mount in table if path.is_relative_to(point)]
            if not matched:
                continue
            mount = max(reversed(matched), key=lambda item: item[0])
            record = state.setdefault(name, {})
            target = hashlib.blake2s(os.fsencode(path), digest_size=12).hexdigest()
            if record.get("target", target) != target:
                record.clear()
            previous_mount = record.get("mount")
            if previous_mount and mount[0] < previous_mount[0]:
                # An unavailable mount would otherwise look like cache-wide deletion.
                continue
            status = directory_status(path)
            if status is None:
                continue
            identity, size = status
            same_boot = self.boot == record.get("boot")
            if previous_mount and (previous_mount[1] != mount[1]
                                   or (same_boot and previous_mount[2] != mount[2])):
                record.clear()
            old = record.get("identity")
            if old is not None and (identity is None or not same_directory(old, identity, same_boot)):
                if record.get("loss") != "directory":
                    kind = "deleted" if identity is None else "replaced"
                    events.append(event(now, name, kind, record.get("size")))
                record.clear()
                record["loss"] = "directory"
                self.retry.pop(name, None)
            record.update(target=target, mount=mount, identity=identity, boot=self.boot)
            if identity is not None:
                observed[name] = identity, size, mount

        completed = self._finish(now, state, observed)
        if completed:
            events.append(completed)
        if self.scan is None:
            due = []
            ticks = time.monotonic()
            for name, (identity, _, mount) in observed.items():
                record = state[name]
                interval = RECOVERY_SWEEP if record.get("loss") else SWEEP
                next_scan = record.get("sampled", now - interval) + interval
                if next_scan <= now and self.retry.get(name, 0) <= ticks:
                    due.append((next_scan, not record.get("loss"), name, identity, mount))
            if due:
                _, _, name, identity, mount = min(due)
                self._start(name, identity, mount)
        return events

    def close(self):
        scan = self.scan
        self.scan = None
        if scan is not None:
            try:
                if scan.process.poll() is None:
                    scan.process.kill()
                scan.process.wait(timeout=1)
            except (OSError, subprocess.TimeoutExpired):
                pass
            finally:
                scan.process.stdout.close()
