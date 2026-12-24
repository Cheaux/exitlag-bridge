"""Shared IPv4 socket filters for the WoW helper and read-only diagnostics."""
import ipaddress
import re

TARGETS = ['64.224.24.0/21:3724', '24.105.0.0/18:3724']
BASE_NETWORKS = tuple(ipaddress.IPv4Network(t.split(':')[0]) for t in TARGETS)


def outside_ranges(address):
    return not any(address in network for network in BASE_NETWORKS)


def recent_servers(previous, current, now):
    """Keep at most 16 additional WoW peers for 30 minutes in this session."""
    latest = dict(previous)
    latest.update((ip, now) for ip in current)
    ordered = sorted(latest.items(), key=lambda pair: (-pair[1], pair[0]))
    return {ip: stamp for ip, stamp in ordered[:16] if now - stamp < 1800}


def public_peer(line):
    """Parse one numeric lsof name. Ignore bound, private and non-unicast peers."""
    match = re.fullmatch(r'n([0-9.]+):([0-9]{1,5})->([0-9.]+):([0-9]{1,5})', line)
    if not match:
        return None
    try:
        local = ipaddress.IPv4Address(match[1])
        remote = ipaddress.IPv4Address(match[3])
    except ipaddress.AddressValueError:
        return None
    port, service = int(match[2]), int(match[4])
    if (remote.is_global and not remote.is_multicast and not remote.is_reserved
            and 0 < port <= 65535 and 0 < service <= 65535):
        return (str(local), port), remote, service
    return None
