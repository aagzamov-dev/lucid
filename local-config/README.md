# CachyOS desktop settings

This profile is for the two displays on this machine. The regular Lucid installer still installs the shell and its dependencies. [Desktop preferences](desktop-prefs.json) holds the machine-specific settings, and [Shortcuts](SHORTCUTS.md) lists the active desktop bindings.

| Display | Position | Mode | Scale | Workspaces |
| --- | --- | --- | --- | --- |
| DP-4, main | Right, 2133×0 | 2560×1440 at 180 Hz | 120% | 1–10 |
| HDMI-A-2 | Left, 0×0 | 2560×1440 at 144 Hz | 120% | 11–20 |

The top bar appears on both screens in notch style at 26 px. The dock is available at the bottom of both displays. Mission Control and the bottom menus follow the pointer. Tiled windows have no gap above them and keep 20 px at the sides and bottom. The specific display selectors and scale overrides live in the preference file. XWayland windows render at native pixel size to keep apps such as Codex sharp on the scaled displays.

## Current top bar

| Area | Modules |
| --- | --- |
| Left | Activity (CPU and RAM), window title, media, tray |
| Center | Start, apps, clock |
| Right | Notifications, system, power, privacy |

Click Activity to open the CPU, RAM, Disk, and GPU process tabs. With the panel closed, only total CPU and RAM are sampled every two seconds. The selected details tab samples every 1.5 seconds while the panel is open. Filter the process table by name or PID. GPU process figures depend on readable driver counters; CPU figures are shown per logical core.

## Edit in the checkout first

1. Edit `support/hypr/keybinds.json` for bindings, `support/hypr/modules/` for compositor behavior, or the relevant QML file for the shell. Review with `git diff`.
2. Copy a changed compositor module to `~/.config/hypr/modules/` or a changed QML file to the matching relative path under `~/.config/quickshell/`. For keybinds, merge the intended entries into `~/.config/lucid/keybinds.json` to keep any other live modifications.
3. Run `hyprctl reload` and `hyprctl configerrors` after compositor or shortcut changes. Quickshell reloads its watched QML and preferences.
4. Use the fork checkout for updates. The shell’s built-in updater points to the upstream repository.

For a clean install, use the fork installer. For an existing install, this merges only the profile values into the existing Lucid preferences. Run from the repository root with Lucid Settings closed.

```bash
(
  set -e
  prefs="$HOME/.config/quickshell/lucidprefs/prefs.json"
  cp -p -- "$prefs" "$prefs.before-local-config-$(date +%Y%m%d-%H%M%S)"
  temporary=$(mktemp "${prefs}.XXXXXX")
  trap 'rm -f -- "$temporary"' EXIT
  jq --slurpfile profile local-config/desktop-prefs.json '
    . + ($profile[0] | .monitorSetups |= tojson | .monitorWorkspaces |= tojson | .barLayout |= tojson)
  ' "$prefs" > "$temporary"
  chmod --reference="$prefs" "$temporary"
  mv -- "$temporary" "$prefs"
)
```

## Idle and sleep

Press **Super + I** to open Lucid Settings, then go to **System → Idle**. On this machine, idle management starts at login. Under **When You Walk Away**, **Lock the screen** is set to 5 minutes, **Turn the screen off** is set to 10 minutes, and **Suspend** and **Always-on display** are off. Media playback and apps that request the screen stay awake can delay the idle actions.

Systemd's idle action is `ignore`. The system-wide hibernation settings are applied separately with the drop-in below. To restore them on a fresh install, run:

```bash
sudo install -d /etc/systemd/sleep.conf.d
sudo tee /etc/systemd/sleep.conf.d/90-disable-hibernate.conf >/dev/null <<'EOF'
[Sleep]
AllowHibernation=no
AllowHybridSleep=no
AllowSuspendThenHibernate=no
EOF
```

Run `systemd-analyze cat-config systemd/sleep.conf` to check the drop-in and `qs ipc call idle status` to check that Lucid's idle timer is running.

## Mission Control

Press **Super + Tab** for Mission Control or **Super + Space** for the bottom launcher. Both open on the monitor under the pointer. Tap **Super** for a compact Mission Control preview at the bottom of that monitor. Drag a window thumbnail onto another desktop there to move the window. Use **Left** and **Right** to highlight a desktop, **Enter** to switch, or **Esc** or an outside click to close. Clipboard history, commands, wallpaper, theme, and the emoji picker open near the bottom of that monitor.

Each monitor starts with four desktops. Click **+** to add one and **×** to remove an empty one. Mission Control and the previous and next shortcuts use ascending desktop numbers within each monitor. Lucid saves which desktops you’ve added or removed in your live preferences.

## Focus and move windows

- **Alt + Tab** focuses the other monitor and selects the first visible window by position. If the monitor is empty, focus still moves there.
- Press Alt + the backtick key to cycle the visible windows on the focused monitor from left to right, then top to bottom for windows at the same horizontal position. If its sole window already has focus, the shortcut leaves focus there.
- Hold **Super** and drag with the left mouse button to move or rearrange a window. Toggle floating with **Super + W** first when you want to place it freely.
- Hold **Super** and drag with the right mouse button to resize. Use **Super + Shift + 1–0** to move a window to another workspace on its display.

The built-in Scratchpad is disabled in this profile. Its two shortcuts have been removed from the live keybindings.
