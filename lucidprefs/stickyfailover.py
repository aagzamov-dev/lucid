#!/usr/bin/env python3
"""Keep NetworkManager's active Wi-Fi route preferred after Ethernet fails."""
import json
import re
import subprocess
import sys

from netinfo import nmcli, route_metrics, split_row


def transition(armed, held, ethernet, wifi):
    """Unknown reachability is distinct from a confirmed failure."""
    return armed or ethernet is True, held or (armed and ethernet is False and wifi is True)


def active_links():
    output = nmcli(["-t", "-f", "UUID,TYPE,DEVICE,ACTIVE-PATH", "connection", "show", "--active"])
    links = {"ethernet": [], "wifi": []}
    for uuid, kind, name, path in (row for line in output.splitlines()
                                   if len(row := split_row(line)) == 4):
        if kind in ("802-3-ethernet", "ethernet"):
            links["ethernet"].append((uuid, name, path))
        if kind in ("802-11-wireless", "wifi"):
            links["wifi"].append((uuid, name, path))
    return links


def health(link):
    path = nmcli(["-g", "GENERAL.DBUS-PATH", "device", "show", link[1]]).strip()
    if not re.fullmatch(r"/org/freedesktop/NetworkManager/Devices/\d+", path):
        return None
    try:
        output = subprocess.check_output(
            ["busctl", "--system", "--timeout=2s", "get-property", "org.freedesktop.NetworkManager",
             path, "org.freedesktop.NetworkManager.Device", "Ip4Connectivity", "Ip6Connectivity"],
            text=True, stderr=subprocess.DEVNULL, timeout=3,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    states = re.findall(r"^u (\d+)$", output, re.M)
    if "4" in states:
        return True
    if states == ["1", "1"] or any(state in ("2", "3") for state in states):
        return False
    return None


def apply_metrics(device, values):
    try:
        return subprocess.run(
            ["nmcli", "--wait", "5", "device", "modify", device,
             "ipv4.route-metric", values[0], "ipv6.route-metric", values[1]],
            capture_output=True, timeout=8,
        ).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def ethernet_first_metrics(device, saved):
    values = []
    found = False
    for family, original in zip(("-4", "-6"), saved):
        try:
            output = subprocess.check_output(
                ["ip", "-j", family, "route", "show", "default", "dev", device],
                text=True, stderr=subprocess.DEVNULL, timeout=3,
            )
            routes = json.loads(output)
        except (OSError, ValueError, subprocess.SubprocessError):
            return ()
        metrics = [route.get("metric", 0) for route in routes if route.get("type", "unicast") == "unicast"]
        if metrics:
            found = True
            values.append(str(max(int(original), min(metrics) + 1)))
        else:
            values.append(original)
    return tuple(values) if found else ()


def update(armed, held, applied, action):
    links = active_links()
    wired, wireless = links["ethernet"], links["wifi"]
    result = {"armed": armed, "held": held, "applied": applied}
    if len(wired) > 1 or len(wireless) > 1:
        return {**result, "error": "ambiguous"}
    wifi = wireless[0] if wireless else None
    wired_health = health(wired[0]) if wired else False

    if action in ("release", "disable"):
        if action == "release" and wired_health is not True:
            return {**result, "error": "ethernet"}
        if held and wifi:
            values = route_metrics(wifi[0])
            if values and action == "release":
                values = ethernet_first_metrics(wired[0][1], values)
            if not values or not apply_metrics(wifi[1], values):
                return {**result, "error": "apply"}
        return {"armed": wired_health is True, "held": False, "applied": ""}

    wifi_health = health(wifi) if wifi else False
    armed, wanted = transition(armed, held, wired_health, wifi_health)
    result["armed"] = armed
    if wanted and wifi_health is True and wifi[2] != applied:
        if not wifi[2] or not apply_metrics(wifi[1], ("0", "1")):
            return {**result, "error": "apply"}
        result.update(held=True, applied=wifi[2])
    # If a held profile disconnects, its runtime metric has gone with it.
    if not wifi:
        result["applied"] = ""
    return result


if __name__ == "__main__":
    operation, was_armed, was_held, applied_path = sys.argv[1:]
    if operation not in ("tick", "release", "disable"):
        sys.exit(2)
    print(json.dumps(update(was_armed == "true", was_held == "true", applied_path, operation)))
