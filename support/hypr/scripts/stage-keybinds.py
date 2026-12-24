#!/usr/bin/env python3
"""Add or upgrade Lucid shortcuts without replacing user assignments."""
import json
import os
from pathlib import Path
import sys
import tempfile

MODE_IDS = {"desktop-mode-tiling", "desktop-mode-floating", "desktop-mode-stage"}
LEGACY_PICKER_ACTION = 'function() require("modules.desktop_workspaces").open_at_cursor("desktoppicker") end'
LEGACY_PICKER_DESC = "Mission Control preview on one monitor (tap Super)"


def chord(keys):
    return tuple(sorted(part.strip().upper() for part in keys.split("+"))) if isinstance(keys, str) else ()


def merge(data, defaults, ids_to_add=MODE_IDS):
    binds = data.get("binds")
    if not isinstance(binds, list):
        raise ValueError("Expected a keybind list")
    entries = [entry for entry in binds if isinstance(entry, dict)]
    ids = {entry.get("id") for entry in entries}
    # Preserve disabled assignments too, so enabling an existing bind is safe.
    occupied = {chord(entry.get("keys")) for entry in entries}
    added = []
    for entry in defaults["binds"]:
        if entry.get("id") in ids_to_add and entry["id"] not in ids and chord(entry["keys"]) not in occupied:
            binds.append(dict(entry))
            ids.add(entry["id"])
            occupied.add(chord(entry["keys"]))
            added.append(entry["id"])
    return added


def upgrade_launcher_tap(data, defaults):
    binds = data["binds"]
    entries = [entry for entry in binds if isinstance(entry, dict)]
    old = [entry for entry in entries if entry.get("id") == "overview-tap"]
    if len(old) != 1 or old[0].get("type") != "lua" or old[0].get("lua") != LEGACY_PICKER_ACTION:
        return False
    target = next((entry for entry in defaults["binds"] if entry.get("id") == "launcher-tap"), None)
    if target is None:
        return False

    legacy = old[0]
    existing = [entry for entry in entries if entry.get("id") == target["id"]]
    if any(chord(entry.get("keys")) == chord(legacy.get("keys")) for entry in existing):
        # The exact retired picker is redundant on this key. Keep the launcher
        # assignment and its options intact.
        binds.remove(legacy)
    else:
        if not existing:
            legacy["id"] = target["id"]
        legacy["lua"] = target["lua"]
        if not legacy.get("desc") or legacy["desc"] == LEGACY_PICKER_DESC:
            legacy["desc"] = target["desc"]
    return True


def upgrade_show_desktop(data, defaults):
    binds = data["binds"]
    shipped = {entry["id"]: entry for entry in defaults["binds"]}
    target = shipped.get("show-desktop")
    tap = shipped.get("launcher-tap")
    if not target or not tap or tap not in binds:
        return False
    # Only retire the redundant default when tap Super still opens the launcher.
    stock = dict(target, id="launcher", desc="App launcher", lua=tap["lua"])
    if stock not in binds or any(isinstance(b, dict) and b.get("id") == target["id"] for b in binds):
        return False
    binds[binds.index(stock)] = target.copy()
    return True


def main():
    path, shipped = map(Path, sys.argv[1:3])
    data = json.loads(path.read_text(encoding="utf-8"))
    defaults = json.loads(shipped.read_text(encoding="utf-8"))
    added = merge(data, defaults, MODE_IDS.union(sys.argv[3:]))
    upgraded = upgrade_launcher_tap(data, defaults)
    desktop = upgrade_show_desktop(data, defaults)
    if not added and not upgraded and not desktop:
        return
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as output:
        temporary = Path(output.name)
        try:
            json.dump(data, output, ensure_ascii=False, indent=2)
            output.write("\n")
            output.close()
            temporary.chmod(path.stat().st_mode & 0o777)
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)
    if added:
        print("Added shortcuts:", ", ".join(added))
    if desktop:
        print("Assigned Super + Space to Show Desktop")
    if upgraded:
        print("Upgraded the retired desktop picker shortcut to the launcher")


if __name__ == "__main__":
    main()
