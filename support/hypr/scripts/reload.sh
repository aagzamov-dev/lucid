#!/bin/sh
# SUPER+SHIFT+R: reload Hyprland, then restart the shell the way a login starts it,
# through launch-shell.sh, so it comes back on the same render backend
conf="$HOME/.config/quickshell"
mode=${1:-}
LUCID_WAYLAND_TRACE=0
case "$mode" in
    "") ;;
    --shell-only) ;;
    --trace) LUCID_WAYLAND_TRACE=1 ;;
    *) printf 'Usage: %s [--shell-only | --trace]\n' "$0" >&2; exit 2 ;;
esac
export LUCID_WAYLAND_TRACE

systemd-cat -t lucid-shell printf 'Lucid reload requested (mode=%s)\n' "${mode:-full}" 2>/dev/null || true

# in turn with the pointer's setcursors: a reload can set the cursor plugin
# loading its copy of the theme, and a setcursor meanwhile takes Hyprland down
if [ -z "$mode" ]; then
    ct="$conf/lucidprefs/cursortheme.py"
    if [ -f "$ct" ] && command -v python3 >/dev/null 2>&1; then
        python3 "$ct" reload >/dev/null 2>&1
    else
        hyprctl reload
    fi
fi

shell_running() {
    qs list 2>/dev/null | grep -F "Config path: $conf/shell.qml" >/dev/null
}

qs kill -p "$conf" >/dev/null 2>&1
# a second instance must not start while the first still holds its surfaces
i=0
while [ $i -lt 30 ] && shell_running; do
    sleep 0.1
    i=$((i + 1))
done
if shell_running; then
    printf 'Lucid shell did not stop. Check journalctl --user -t lucid-shell.\n' >&2
    exit 1
fi

launcher="$HOME/.config/lucid/launch-shell.sh"
if [ -x "$launcher" ]; then
    setsid "$launcher" -n >/dev/null 2>&1 &
else
    setsid quickshell -n >/dev/null 2>&1 &
fi
