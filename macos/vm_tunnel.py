"""Developer-only per-game TCP tunnel to an already established private SSH forward.

This module never logs into a guest, installs PF rules or connects to a game
server directly. The guest owns the ExitLag client and makes the route decision.
SPDX-License-Identifier: GPL-3.0-only
"""
import ctypes
from dataclasses import dataclass
import ipaddress
import os
from pathlib import Path
import re
import secrets
import socket
import stat
import subprocess
import threading

from bridge import Bridge, NativeIdentity, load_identities


PRIVATE = tuple(map(ipaddress.IPv4Network, ('10.0.0.0/8', '172.16.0.0/12', '192.168.0.0/16')))


def endpoints(listing, pid, uid):
    """Parse only this user's established WoW IPv4 TCP/3724 sockets."""
    pairs = set()
    selected = owned = False
    for record in listing.splitlines():
        if record.startswith('p'):
            selected = record == 'p' + str(pid)
            owned = False
        elif record.startswith('u'):
            owned = record == 'u' + str(uid)
        elif selected and owned:
            match = re.fullmatch(r'n([0-9.]+):([0-9]+)->([0-9.]+):3724', record)
            if not match:
                continue
            try:
                source, server = map(ipaddress.IPv4Address, (match[1], match[3]))
                port = int(match[2])
            except ValueError:
                continue
            if (any(source in network for network in PRIVATE) and 0 < port <= 65535
                    and server.is_global and not server.is_multicast and not server.is_reserved):
                pairs.add((str(source), str(server)))
    return tuple(sorted(pairs))


@dataclass(frozen=True)
class GameSession:
    pid: int
    executable: str
    identity: str
    pairs: tuple


class SocketOwner:
    """Recheck a single socket in the selected game using the optional Mac library."""
    def __init__(self, library, game, proto, server):
        if os.getuid() != os.geteuid() or os.getuid() < 500:
            raise ValueError('Only the game user can start the VM test')
        library = Path(library).absolute()
        for item, kind in ((library.parent, stat.S_ISDIR), (library, stat.S_ISREG)):
            info = item.lstat()
            if not kind(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o022:
                raise ValueError('Unexpected socket check library')
        self.check = ctypes.CDLL(str(library)).vm_socket_owner
        self.check.argtypes = (ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p,
                               ctypes.c_uint16, ctypes.c_char_p, ctypes.c_uint16, ctypes.c_int)
        self.check.restype = ctypes.c_int
        self.game = game
        self.proto = proto
        self.server = server
        self.hint = -1

    def __call__(self, local):
        fd = self.check(self.game.pid, os.fsencode(self.game.executable), self.proto,
                        local[0].encode('ascii'), local[1],
                        self.server[0].encode('ascii'), self.server[1], self.hint)
        self.hint = fd
        return (self.game.pid, self.game.identity) if fd >= 0 else (0, '')


def find_game():
    """Select one running Forever client. Never accept a caller-supplied address."""
    uid = os.getuid()
    if uid < 500 or os.geteuid() != uid:
        raise ValueError('Run this check as the signed-in game user')
    allowed = load_identities(Path(__file__).with_name('games.auto.map'))
    resolver = NativeIdentity(allowed)
    pids = subprocess.check_output(['/bin/ps', '-U', str(uid), '-o', 'pid='],
                                   text=True, timeout=3, stderr=subprocess.DEVNULL)
    games = []
    for pid in map(int, pids.split()):
        path = resolver.path(pid)
        if path not in allowed or '/_forever_/' not in path:
            continue
        query = subprocess.run(['/usr/sbin/lsof', '-nP', '-a', '-p', str(pid), '-u', str(uid),
                                '-i4TCP', '-sTCP:ESTABLISHED', '-Fpun'],
                               capture_output=True, text=True, timeout=3)
        if query.returncode or resolver.path(pid) != path:
            continue
        pairs = endpoints(query.stdout, pid, uid)
        if pairs:
            games.append(GameSession(pid, path, allowed[path], pairs))
    if len(games) != 1 or len(games[0].pairs) > 4:
        raise ValueError('Open one WoW Forever session with one to four IPv4 TCP game servers')
    return games[0]


def tunnel_rules(uid, pairs, ports):
    """Build a temporary anchor for the observed endpoints only. No PF writes."""
    if type(uid) is not int or not 500 <= uid < 2**31:
        raise ValueError('Invalid UID')
    if (not 1 <= len(pairs) <= 4 or len(ports) != len(pairs)
            or len(set(ports)) != len(ports) or len(set(pairs)) != len(pairs)):
        raise ValueError('Expected a separate loopback port per WoW endpoint')
    rdr, filters = [], []
    for (src, dst), port in zip(pairs, ports):
        source, server = ipaddress.IPv4Address(src), ipaddress.IPv4Address(dst)
        if (type(port) is not int or not 1024 <= port <= 65535
                or not any(source in network for network in PRIVATE)
                or not server.is_global or server.is_multicast or server.is_reserved):
            raise ValueError('Unexpected WoW tunnel endpoint')
        flow = f'inet proto tcp from {source}/32 to {server}/32 port 3724'
        rdr.append(f'rdr pass on lo0 {flow} -> 127.0.0.1 port {port}')
        filters.append(f'pass out quick on ! lo0 route-to (lo0 127.0.0.1) {flow} '
                       f'user {uid} flags S/SA keep state')
    return '\n'.join(rdr + filters) + '\n'


def check_channel(path):
    """An SSH StreamLocal forward inside a private, user-owned directory."""
    for item, kind in ((path.parent, stat.S_ISDIR), (path, stat.S_ISSOCK)):
        info = item.lstat()
        if not kind(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
            raise ValueError('The VM tunnel must be private to the game user')


class GameTunnel(Bridge):
    """One local TCP port maps to one guest socket and one approved game PID."""
    def __init__(self, pid, executable, identity, server, channel):
        if os.geteuid() == 0 or type(pid) is not int or pid <= 0 or not identity:
            raise ValueError('Run the VM tunnel as the game user')
        self.channel = Path(channel)
        check_channel(self.channel)
        self.pid = pid
        self.executable = str(Path(executable).resolve(strict=True))
        self.identity = identity
        super().__init__(secrets.token_bytes(32), {self.executable: identity},
                         ipc_port=0, proxy_port=0,
                         test_destination=(str(ipaddress.IPv4Address(server)), 3724))
        # No local shim or third-party protocol is needed on the host.
        self.ipc.close()

    def start(self):
        thread = threading.Thread(target=self.accept_proxy, daemon=True)
        thread.start()
        self.threads.append(thread)

    def connect_route(self, pid, identity, source_ip, original):
        # A same-UID direct fallback here could re-enter the same PF anchor.
        if (pid != self.pid or identity != self.identity or original != self.test_destination
                or self.identities.path(pid) != self.executable):
            raise OSError('The connection does not belong to the selected game')
        check_channel(self.channel)
        stream = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            stream.settimeout(5)
            stream.connect(str(self.channel))
            return stream, True
        except BaseException:
            stream.close()
            raise
