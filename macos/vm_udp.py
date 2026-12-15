"""Optional single-peer WoW datagram experiment. No global UDP forwarding.

The caller supplies a private socketpair connected to tools/vm-wow-udp.c
over a separate local SSH session. The installer does not start this code.
SPDX-License-Identifier: GPL-3.0-only
"""
import ipaddress
import os
import re
import select
import socket
import struct
import subprocess
import threading
import time

from bridge import NativeIdentity, receive_exact
from vm_tunnel import PRIVATE


PORT = 29503
MAX_LENGTH = 65507


def peers(listing, pid, uid):
    """Only the connected IPv4 UDP service observed for this game."""
    found = set()
    selected = owned = False
    for line in listing.splitlines():
        if line.startswith('p'):
            selected, owned = line == f'p{pid}', False
        elif line.startswith('u'):
            owned = line == f'u{uid}'
        elif selected and owned:
            match = re.fullmatch(r'n([0-9.]+):([0-9]+)->([0-9.]+):' + str(PORT), line)
            if not match:
                continue
            try:
                source, dest = map(ipaddress.IPv4Address, (match[1], match[3]))
                sport = int(match[2])
            except ValueError:
                continue
            if (any(source in net for net in PRIVATE) and 0 < sport < 65536
                    and dest.is_global and not dest.is_multicast and not dest.is_reserved):
                found.add((str(source), sport, str(dest)))
    return found


def game_peers(game):
    uid = os.getuid()
    resolver = NativeIdentity({})
    if uid < 500 or os.geteuid() != uid or resolver.path(game.pid) != game.executable:
        return set()
    query = subprocess.run(['/usr/sbin/lsof', '-nP', '-a', '-p', str(game.pid),
                            '-u', str(uid), '-i4UDP', '-Fpun'],
                           timeout=1, text=True, capture_output=True)
    if query.returncode or resolver.path(game.pid) != game.executable:
        return set()
    return peers(query.stdout, game.pid, uid)


def candidate(game):
    endpoints = game_peers(game)
    if len(endpoints) == 1:
        source, _, dest = next(iter(endpoints))
        return source, dest
    return None


def rules(uid, pair, port):
    source, server = map(ipaddress.IPv4Address, pair)
    if (type(uid) is not int or not 500 <= uid < 2**31
            or type(port) is not int or not 1024 <= port < 65536
            or not any(source in net for net in PRIVATE)
            or not server.is_global or server.is_multicast or server.is_reserved):
        raise ValueError('Unexpected UDP endpoint')
    flow = f'inet proto udp from {source}/32 to {server}/32 port {PORT}'
    return (f'rdr pass on lo0 {flow} -> 127.0.0.1 port {port}',
            f'pass out quick on ! lo0 route-to (lo0 127.0.0.1) {flow} user {uid} '
            'keep state (udp.first 5, udp.single 5, udp.multiple 8)')


class DatagramTunnel:
    """One game socket per trial. Never change peers midstream or retry datagrams."""
    def __init__(self, game, pair, channel, owner=None):
        if os.geteuid() == 0 or channel.family != socket.AF_UNIX:
            raise ValueError('Expected a private, unprivileged SSH channel')
        self.game = game
        self.pair = pair
        self.owner = owner
        self.channel = channel
        self.channel.settimeout(2)
        self.socket = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.socket.bind(('127.0.0.1', 0))
        self.port = self.socket.getsockname()[1]
        self.peer = None
        self.expires = 0
        self.sent = self.received = self.rejected = 0
        self.done = threading.Event()
        self.thread = threading.Thread(target=self.run, daemon=True)

    def owns(self, source):
        if source[0] != self.pair[0] or (self.peer and source != self.peer):
            return False
        if self.owner is not None:
            if self.owner(source) != (self.game.pid, self.game.identity):
                return False
            self.peer = source
            return True
        if time.monotonic() >= self.expires:
            if (*source, self.pair[1]) not in game_peers(self.game):
                return False
            self.expires = time.monotonic() + 1
            self.peer = source
        return True

    def start(self):
        self.channel.settimeout(25)
        if receive_exact(self.channel, 4) != b'WUD1':
            raise ValueError('UDP endpoint did not become ready')
        self.channel.settimeout(2)
        self.thread.start()

    def run(self):
        try:
            while not self.done.is_set():
                ready, _, _ = select.select([self.socket, self.channel], [], [], 0.25)
                if self.socket in ready:
                    body, source = self.socket.recvfrom(65535)
                    if len(body) > MAX_LENGTH or not self.owns(source):
                        self.rejected += 1
                    else:
                        self.channel.sendall(struct.pack('!H', len(body)) + body)
                        self.sent += 1
                if self.channel in ready:
                    size, = struct.unpack('!H', receive_exact(self.channel, 2))
                    if size > MAX_LENGTH:
                        raise ValueError('Oversized guest datagram')
                    packet = receive_exact(self.channel, size)
                    if self.peer and self.sent and self.owns(self.peer):
                        self.socket.sendto(packet, self.peer)
                        self.received += 1
                    else:
                        self.rejected += 1
        except (OSError, EOFError, ValueError, subprocess.SubprocessError):
            pass
        finally:
            self.done.set()

    def close(self):
        self.done.set()
        try:
            self.channel.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        if self.thread.is_alive():
            self.thread.join(timeout=3)
        self.channel.close()
        self.socket.close()
