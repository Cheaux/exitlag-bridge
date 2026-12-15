#!/usr/bin/env python3
"""Read-only macOS port diagnostics. Does not enable PF or modify a prefix."""
import argparse
from collections import Counter
import ctypes
import ipaddress
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time


def wow_connections(tcp, udp, table):
    """Count socket pairs. A local proxy can still fall back to a direct connection."""
    def peers(listing):
        for line in listing.splitlines():
            if not line.startswith('n') or '->' not in line:
                continue
            left, right = line[1:].split('->', 1)
            try:
                src, port = left.rsplit(':', 1)
                dst, service = right.rsplit(':', 1)
                ipaddress.IPv4Address(src)
                remote = ipaddress.IPv4Address(dst)
                port, service = int(port), int(service)
            except ValueError:
                continue
            if remote.is_global and 0 < port <= 65535 and 0 < service <= 65535:
                yield f'{src}.{port}', service

    # Darwin netstat uses a dot before the port. Compare whole source tuples,
    # since ports alone can collide across interfaces or processes.
    proxy = Counter()
    for line in table.splitlines():
        fields = line.split()
        if (len(fields) >= 6 and fields[0] == 'tcp4' and fields[3] == '127.0.0.1.51901'
                and fields[5] == 'ESTABLISHED'):
            proxy[fields[4]] += 1
    game = Counter(src for src, port in peers(tcp) if port == 3724)
    paired = sum((proxy & game).values())
    return {
        'tcp_3724': sum(game.values()),
        'tcp_3724_at_bridge': paired,
        'tcp_3724_without_bridge_pair': sum(game.values()) - paired,
        'connected_udp': sum(1 for _ in peers(udp)),
    }


def wow_report():
    """An on-demand IPv4 snapshot. Never collect payloads or print addresses."""
    if sys.platform != 'darwin' or os.geteuid() == 0:
        return {'error': 'Run as the game user on macOS'}
    from auto_common import read_private, runtime_for
    from bridge import NativeIdentity, load_identities

    uid = os.getuid()
    result = {'bridge_relays_all_games': None, 'games': []}
    try:
        status, _ = read_private(runtime_for(uid) / 'status.json', uid)
        if (0 <= time.time() - status['updated_at'] < 3 and status.get('routing')
                and status.get('shim_connected') and type(status.get('relay_active')) is int):
            result['bridge_relays_all_games'] = status['relay_active']
    except (OSError, KeyError, ValueError, TypeError):
        pass

    def sockets(pid, *flags):
        query = subprocess.run(['/usr/sbin/lsof', '-nP', '-a', '-p', str(pid), '-u', str(uid),
                                '-Fn', *flags], capture_output=True, text=True, timeout=3)
        if query.returncode and (query.returncode != 1 or query.stderr):
            raise OSError('Could not inspect game sockets')
        return query.stdout

    try:
        ids = load_identities(Path(__file__).with_name('games.auto.map'))
        resolver = NativeIdentity(ids)
        pids = subprocess.check_output(['/bin/ps', '-U', str(uid), '-o', 'pid='],
                                       text=True, timeout=3, stderr=subprocess.DEVNULL)
        for pid in map(int, pids.split()):
            native = resolver.path(pid)
            if native not in ids:
                continue
            tcp = sockets(pid, '-i4TCP', '-sTCP:ESTABLISHED')
            udp = sockets(pid, '-i4UDP')
            table = subprocess.check_output(['/usr/sbin/netstat', '-an', '-p', 'tcp'],
                                            text=True, timeout=3, stderr=subprocess.DEVNULL)
            if resolver.path(pid) == native:
                name = 'Forever' if '/_forever_/' in native else 'Classic Era'
                result['games'].append(dict(game=name, **wow_connections(tcp, udp, table)))
    except (OSError, ValueError, subprocess.SubprocessError):
        return {'error': 'Could not read the live WoW connection list'}
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wine", type=Path)
    parser.add_argument("--prefix", type=Path)
    parser.add_argument("--wow", action="store_true", help="Show IPv4 game and proxy socket counts only")
    args = parser.parse_args()
    if args.wow:
        report = wow_report()
        print(json.dumps(report, indent=2))
        if 'error' in report:
            raise SystemExit(1)
        return
    here = Path(__file__).resolve().parent
    results = {"platform":sys.platform,"python":sys.version.split()[0],
        "native_tcp_bridge":(here/"bridge.py").is_file(),
        "windows_nfapi_built":(here/"build/nfapi.dll").is_file(),
        "windows_driver_stub_built":(here/"build/nfextlag.sys").is_file(),
        "pfctl":shutil.which("pfctl"),
        "administrator":os.geteuid()==0,
        "udp_routing":False,
        "live_exitlag_validation":"not performed"}
    if sys.platform=="darwin":
        try:
            ctypes.CDLL("/usr/lib/libproc.dylib")
            results["native_process_attribution"]=True
        except OSError:
            results["native_process_attribution"]=False
    if args.wine:
        try:
            p=subprocess.run([str(args.wine),"--version"],capture_output=True,text=True,timeout=5)
            results["wine_version"]=p.stdout.strip() if p.returncode==0 else "failed"
        except (OSError,subprocess.TimeoutExpired):
            results["wine_version"]="unavailable"
    if args.prefix:
        results["prefix_initialized"]=(args.prefix/"system.reg").is_file()
        programs=args.prefix/"drive_c"
        results["official_client_present"]=(programs/"ExitLag/ExitLag.exe").is_file() or any(programs.glob("Program Files*/**/ExitLag.exe"))
    print(json.dumps(results,indent=2))
    print("\nPF plan generation and loopback tests do not prove live game routing.")
    print("The official client needs a valid account and compatible Wine WMI support.")

if __name__=="__main__":
    main()
