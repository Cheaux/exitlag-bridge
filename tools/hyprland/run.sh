#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-only
set -euo pipefail

here=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
if (( EUID == 0 )) || [[ -z ${HYPRLAND_INSTANCE_SIGNATURE:-} || -z ${DISPLAY:-} || -z ${XDG_RUNTIME_DIR:-} ]]; then
    echo 'Run this as your desktop user in a Hyprland session with XWayland.' >&2
    exit 1
fi

session="$XDG_RUNTIME_DIR/hypr/$HYPRLAND_INSTANCE_SIGNATURE"
exec 9>"$session/exitlag-bridge-tray.lock"
flock -n -E 75 9 || {
    status=$?
    if (( status == 75 )); then exit 0; fi
    exit "$status"
}

cache="${XDG_CACHE_HOME:-$HOME/.cache}/exitlag-bridge/hyprland"
mkdir -p -- "$cache"
listener="$cache/minimize-listener"
if [[ ! -x "$listener" || "$here/minimize-listener.c" -nt "$listener" ]]; then
    build=$(mktemp "$cache/minimize-listener.XXXXXX")
    trap 'unlink "$build" 2>/dev/null || true' EXIT
    "${CC:-cc}" -std=c11 -Wall -Wextra -O2 -o "$build" "$here/minimize-listener.c" -lX11
    mv -f -- "$build" "$listener"
fi

QT_QPA_PLATFORM=wayland exec python3 -I "$here/tray.py" "$listener"
