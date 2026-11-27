#!/usr/bin/env bash
# Configure Microsoft's WebView2 Fixed Version Runtime for ExitLag on Linux.
# SPDX-License-Identifier: GPL-3.0-only
set -euo pipefail

repo_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
prefix="${EXITLAG_PREFIX:-$repo_root/runtime/prefix-game}"
wine="${EXITLAG_WINE:-$repo_root/wine-wbemprox/runtime-staging/x86_64-unix/wine}"

if [[ $# != 1 ]]; then
    echo "Usage: $0 /path/to/extracted/WebView2-runtime" >&2
    exit 2
fi
if (( EUID == 0 )); then
    echo 'Run this as the user who runs ExitLag.' >&2
    exit 1
fi
if [[ ! -f "$1/msedgewebview2.exe" ]]; then
    echo 'Choose the extracted WebView2 folder containing msedgewebview2.exe.' >&2
    exit 1
fi
if [[ ! -f "$prefix/system.reg" ]]; then
    echo 'Set EXITLAG_PREFIX to the existing prefix used by ExitLag.' >&2
    exit 1
fi
if ! command -v -- "$wine" >/dev/null; then
    echo 'Set EXITLAG_WINE to the Wine executable used by ExitLag.' >&2
    exit 1
fi

runtime_dir="$(cd -P -- "$1" && pwd)"
prefix="$(cd -P -- "$prefix" && pwd)"
wine_cmd=(env -u WINEDLLPATH -u WINELOADER "WINEPREFIX=$prefix" WINEDEBUG=-all "$wine")
windows_dir="$("${wine_cmd[@]}" winepath.exe -w "$runtime_dir")"
windows_dir="${windows_dir%$'\r'}"
if [[ -z "$windows_dir" ]]; then
    echo 'Wine could not map the WebView2 runtime folder to a Windows path.' >&2
    exit 1
fi

dll_overrides='HKCU\Software\Wine\AppDefaults\msedgewebview2.exe\DllOverrides'
browser_policy='HKCU\Software\Policies\Microsoft\Edge\WebView2\BrowserExecutableFolder'
"${wine_cmd[@]}" reg add "$dll_overrides" /v d3d11 /t REG_SZ /d builtin /f
"${wine_cmd[@]}" reg add "$dll_overrides" /v dxgi /t REG_SZ /d builtin /f
"${wine_cmd[@]}" reg add "$browser_policy" /v ExitLag.exe /t REG_SZ /d "$windows_dir" /f

echo 'WebView2 is configured. Close and reopen the ExitLag login challenge.'
