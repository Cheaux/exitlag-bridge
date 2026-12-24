#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-only
set -euo pipefail
repo="$(cd -- "$(dirname -- "$0")/../.." && pwd)"
out="$repo/build/forever"
mkdir -p "$out"
printf 'LIBRARY KERNEL32.dll\nEXPORTS\n GetEnvironmentVariableW\n OpenProcess\n QueryFullProcessImageNameW\n CloseHandle\n ExitProcess\n' > "$out/kernel32.def"
llvm-dlltool -m i386:x86-64 -d "$out/kernel32.def" -l "$out/kernel32.lib"
llvm-dlltool -m i386:x86-64 -d "$repo/shim/nfapi/iphlpapi.def" -l "$out/iphlpapi.lib"
clang --target=x86_64-pc-windows-msvc -Wall -Wextra -Werror -O2 -fno-stack-protector \
  -c "$repo/installers/linux/forever-owner.c" -o "$out/owner.obj"
lld-link /entry:entry /subsystem:windows /nodefaultlib /timestamp:0 \
  "/out:$out/ForeverOwner.exe" "$out/owner.obj" "$out/kernel32.lib" "$out/iphlpapi.lib"
