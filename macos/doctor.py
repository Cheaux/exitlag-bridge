#!/usr/bin/env python3
"""Read-only macOS port diagnostics. Does not enable PF or modify a prefix."""
import argparse
from collections import Counter
import csv
import ctypes
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time

from wow_sockets import outside_ranges, public_peer


def transfer_counts(listing, protocol, port, sample):
    """Match both endpoints in lsof and nettop. Return unknown on socket churn."""
    wanted = set()
    for line in listing.splitlines():
        peer = public_peer(line)
        if peer and peer[2] == port:
            (host, local_port), remote, service = peer
            key = f'{protocol} {host}:{local_port}<->{remote}:{service}'
            if key in wanted:
                return None
            wanted.add(key)
    if not wanted or not sample:
        return None
    rows = csv.reader(sample.splitlines())
    header = next(rows, [])
    if header[:3] != ['', 'bytes_in', 'bytes_out']:
        return None
    received = sent = 0
    seen = set()
    for row in rows:
        if not row or row[0] not in wanted:
            continue
        if (row[0] in seen or len(row) < 3 or
                not all(n.isdecimal() and len(n) <= 20 for n in row[1:3])):
            return None
        seen.add(row[0])
        received += int(row[1])
        sent += int(row[2])
    return dict(received=received, sent=sent) if seen == wanted else None


def wow_connections(tcp, udp, table):
    """Count socket pairs. A local proxy can still fall back to a direct connection."""
    def peers(listing):
        for line in listing.splitlines():
            peer = public_peer(line)
            if peer:
                (host, port), remote, service = peer
                yield f'{host}.{port}', remote, service

    # Darwin netstat uses a dot before the port. Compare whole source tuples,
    # since ports alone can collide across interfaces or processes.
    proxy = Counter()
    for line in table.splitlines():
        fields = line.split()
        if (len(fields) >= 6 and fields[0] == 'tcp4' and fields[3] == '127.0.0.1.51901'
                and fields[5] == 'ESTABLISHED'):
            proxy[fields[4]] += 1
    game, outside = Counter(), Counter()
    tcp_hosts = set()
    for source, remote, service in peers(tcp):
        if service == 3724:
            game[source] += 1
            tcp_hosts.add(remote)
            if outside_ranges(remote):
                outside[source] += 1
    paired = sum((proxy & game).values())
    # With a source shared by peers inside and outside the ranges we cannot
    # tell which one reached the proxy. Never guess based on listing order.
    ambiguous = any(count < game[src] and 0 < proxy[src] < game[src]
                    for src, count in outside.items())
    datagrams = list(peers(udp))
    udp_hosts = [remote for _, remote, service in datagrams if service == 29503]
    return {
        'tcp_3724': sum(game.values()),
        'tcp_3724_at_bridge': paired,
        'tcp_3724_without_bridge_pair': sum(game.values()) - paired,
        'tcp_3724_outside_ranges': sum(outside.values()),
        'tcp_3724_outside_unpaired': None if ambiguous else sum((outside - proxy).values()),
        'connected_udp': len(datagrams),
        'connected_udp_29503': len(udp_hosts),
        'udp_29503_other_host': sum(host not in tcp_hosts for host in udp_hosts) if tcp_hosts else None,
    }


def bridge_counts(status, pid):
    """Accept only bounded counters from the private, user-writable status file."""
    games = status.get('tcp_3724_by_pid')
    if not isinstance(games, dict):
        return None
    keys = ('relays', 'bidirectional', 'outside_bidirectional', 'direct')
    counts = games.get(str(pid), dict.fromkeys(keys, 0))
    if not isinstance(counts, dict) or any(type(counts.get(k)) is not int or
                                           not 0 <= counts[k] <= 64 for k in keys):
        return None
    if (not counts['outside_bidirectional'] <= counts['bidirectional'] <= counts['relays']
            or counts['relays'] + counts['direct'] > 64):
        return None
    return {k: counts[k] for k in keys}


def wow_report(*, measure_bytes=True):
    """An on-demand IPv4 snapshot. Never collect payloads or print addresses."""
    if sys.platform != 'darwin' or os.geteuid() == 0:
        return {'error': 'Run as the game user on macOS'}
    from auto_common import read_private, runtime_for
    from bridge import NativeIdentity, load_identities

    uid = os.getuid()
    result = {'bridge_relays_all_games': None, 'extra_tcp_servers': None, 'games': []}
    active = {}
    try:
        path = runtime_for(uid) / 'status.json'
        try:
            status, _ = read_private(path, uid)
        except BlockingIOError:
            # The helper takes a brief exclusive lock to publish its counters.
            # Retry once, without carrying old counts across a reconnect.
            time.sleep(.01)
            status, _ = read_private(path, uid)
        if (0 <= time.time() - status['updated_at'] < 3 and status.get('routing') is True
                and status.get('shim_connected') is True and type(status.get('relay_active')) is int
                and 0 <= status['relay_active'] <= 64):
            active = status
            extra = status.get('extra_tcp_servers')
            if type(extra) is int and 0 <= extra <= 16:
                result['extra_tcp_servers'] = extra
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
            sample = ''
            if measure_bytes and ('->' in tcp or '->' in udp):
                try:
                    sample = subprocess.check_output(
                        ['/usr/bin/nettop', '-n', '-x', '-L', '1', '-p', str(pid), '-J', 'bytes_in,bytes_out'],
                        text=True, timeout=3, stderr=subprocess.DEVNULL)
                except (OSError, ValueError, subprocess.SubprocessError):
                    pass
            if resolver.path(pid) == native:
                name = 'Forever' if '/_forever_/' in native else 'Classic Era'
                result['games'].append(dict(game=name, bridge_tcp_3724=bridge_counts(active, pid),
                                            tcp_3724_bytes=transfer_counts(tcp, 'tcp4', 3724, sample),
                                            udp_29503_bytes=transfer_counts(udp, 'udp4', 29503, sample),
                                            **wow_connections(tcp, udp, table)))
    except (OSError, ValueError, subprocess.SubprocessError):
        return {'error': 'Could not read the live WoW connection list'}
    return result


def wow_summary(report):
    """Show route changes without printing a line for every byte counter update."""
    if 'error' in report:
        return report['error']
    if not report['games']:
        return 'Waiting for WoW Forever or Classic Era'
    lines = []
    for game in report['games']:
        parts = [game['game'], f"TCP 3724 · {game['tcp_3724']} established"]
        counts = game['bridge_tcp_3724']
        if counts is None:
            parts.append('relay counts unavailable')
        elif counts['relays'] + counts['direct'] != game['tcp_3724_at_bridge']:
            # The helper and macOS publish independently. During reconnects
            # an old relay can outlive its socket by a sample or two.
            parts.append('waiting for matching bridge counts')
        else:
            parts.append(f"{counts['bidirectional']} relayed both ways")
            if counts['relays'] > counts['bidirectional']:
                parts.append(f"{counts['relays'] - counts['bidirectional']} awaiting traffic")
            if counts['direct']:
                parts.append(f"{counts['direct']} direct via fallback")
        if game['tcp_3724_without_bridge_pair']:
            parts.append(f"{game['tcp_3724_without_bridge_pair']} without a bridge match")
        if game['tcp_3724_outside_ranges']:
            parts.append(f"{game['tcp_3724_outside_ranges']} outside initial ranges")
        parts.append(f"UDP 29503 · {game['connected_udp_29503']} direct")
        if game['udp_29503_other_host']:
            parts.append(f"{game['udp_29503_other_host']} on a different host")
        lines.append(' | '.join(parts))
    if report.get('extra_tcp_servers'):
        lines.append(f"Additional TCP servers learned for reconnects · {report['extra_tcp_servers']}")
    return '\n'.join(lines)


def watch_wow(*, summary=False):
    """Emit changes through login, world entry and reconnects."""
    start = time.monotonic()
    previous = None
    while True:
        report = wow_report(measure_bytes=not summary)
        view = wow_summary(report) if summary else report
        if view != previous:
            elapsed = int(time.monotonic() - start)
            print(f'+{elapsed}s  {view}' if summary else json.dumps(dict(elapsed_seconds=elapsed, **report)),
                  flush=True)
            previous = view
        if 'error' in report:
            raise SystemExit(1)
        time.sleep(2)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wine", type=Path)
    parser.add_argument("--prefix", type=Path)
    parser.add_argument("--wow", action="store_true", help="Show IPv4 game and proxy socket counts only")
    parser.add_argument("--watch", action="store_true", help="With --wow, print only changes every two seconds")
    parser.add_argument("--summary", action="store_true", help="With --wow, show routing counts without byte totals")
    args = parser.parse_args()
    if args.summary and not args.wow:
        parser.error("--summary requires --wow")
    if args.watch:
        if not args.wow:
            parser.error("--watch requires --wow")
        try:
            watch_wow(summary=args.summary)
        except KeyboardInterrupt:
            return
    if args.wow:
        report = wow_report(measure_bytes=not args.summary)
        print(wow_summary(report) if args.summary else json.dumps(report, indent=2))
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
