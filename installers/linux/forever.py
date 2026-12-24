"""Opt-in WoW Forever TCP routing using the Mac bridge's Wine socket companion.

Run as the game user. The installed Linux supervisor still owns NFQUEUE and
DNAT. Only verified game connections can reach the private loopback forwarder.
SPDX-License-Identifier: GPL-3.0-only
"""
import ipaddress
import os
from pathlib import Path
import secrets
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'installers'))
sys.path.insert(0, str(ROOT / 'macos'))
import bridge as wire
from companion import Companion
from wine_socket import WineSocketAdapter
from wow_sockets import outside_ranges, recent_servers
from bridge_setup.component_io import private_directory, read_file
from bridge_setup.util import private_json, read_private

IDENTITY = r'C:\Program Files (x86)\World of Warcraft\_forever_\Wow.exe'
SO_ORIGINAL_DST = 80  # linux/netfilter_ipv4.h
HELPER = ('127.0.0.1', 51900)
WINE_LOADERS = ('wine', 'wine64', 'wine-preloader', 'wine64-preloader')
OWNER = ROOT / 'installers/linux/ForeverOwner.exe'
if not OWNER.is_file():
    OWNER = ROOT / 'build/forever/ForeverOwner.exe'


def prepare_tcp(state, executable, undo=False):
    from forever_tcp import change_for
    exe = Game(state, executable).exe

    def running():
        # Be conservative if any other user or Wine prefix has a live game.
        names = subprocess.check_output(['/usr/bin/ps', '-e', '-o', 'comm='], timeout=3).splitlines()
        if not names:
            raise OSError('Process scan unavailable')
        return any(name.strip().lower() == b'wow.exe' for name in names)

    return change_for(exe.parent / 'WTF/Config.wtf', exe, state, running, undo=undo)


def status_text(state):
    try:
        report = read_private(state / 'forever-status.json')
        if not isinstance(report, dict) or not 0 <= time.time() - report['updated'] < 15:
            return 'The WoW Forever routing status is out of date.'
        if report.get('helper_error') or report.get('companion_error'):
            return 'Routing needs attention. Quit and reopen ExitLag Bridge.'
        if not report.get('shim_connected'):
            return 'Waiting for ExitLag to finish signing in and analyzing routes.'
        if not report.get('companion'):
            return 'ExitLag is connected. Open WoW Forever in Battle.net.'
        if report.get('bidirectional'):
            text = ("WoW Forever is using ExitLag.\n\n"
                    f"Active two-way WoW connections    {report['bidirectional']}\n"
                    f"TCP connections relayed this session    {report['redirected']}\n"
                    f"Data sent    {report['relay_bytes_sent']:,} bytes\n"
                    f"Data received    {report['relay_bytes_received']:,} bytes")
            if (report.get('game_tcp') or 0) > report['active']:
                text += '\nAn additional game connection may be direct.'
            return text + '\n\nUDP and IPv6 traffic stay direct.'
        if report.get('active'):
            return 'A TCP route is open. Waiting for game traffic in both directions.'
        return ('No active WoW Forever relay. Enable the Forever route in ExitLag, then reconnect in WoW.'
                if report.get('game_tcp') else 'Ready. Apply the Forever route in ExitLag and connect in WoW.')
    except (OSError, ValueError, TypeError, KeyError):
        return 'No live WoW Forever status. Enable WoW Forever in Configure games and launch ExitLag Bridge.'


def game_executable(state, executable):
    exe = Path(executable).expanduser().resolve(strict=True)
    if (exe.parts[-2:] != ('_forever_', 'Wow.exe') or not exe.is_file()
            or exe.is_relative_to((state / 'prefix').resolve())):
        raise ValueError('Select _forever_/Wow.exe in your actual game installation.')
    return exe


def saved_game(state):
    """A missing preference always means ordinary Linux routing."""
    try:
        record = read_private(state / 'forever-game.json')
    except FileNotFoundError:
        return None
    if not isinstance(record, dict) or not isinstance(record.get('executable'), str):
        raise ValueError('Invalid game preference')
    # Keep a moved installation visible in Configure games so it can be
    # corrected or disabled. Game verifies the live path before launch.
    return Path(record['executable'])


def save_game(state, executable):
    private_directory(state)
    record = state / 'forever-game.json'
    if executable is None:
        record.unlink(missing_ok=True)
    else:
        private_json(record, {'executable': str(game_executable(state, executable))})


def mapped_prefixes(state, text):
    prefixes = set()
    for line in text.splitlines():
        source, _, target = line.partition('\t')
        if source.startswith('wineprefix:') and target.casefold() == IDENTITY.casefold():
            prefix = Path(source.removeprefix('wineprefix:')).resolve(strict=True)
            if prefix != (state / 'prefix').resolve() and prefix.is_dir():
                prefixes.add(prefix)
    return prefixes


class Game:
    """Distinguish the real game from Battle.net and our other Wine prefix."""

    def __init__(self, state, executable):
        self.exe = game_executable(state, executable)
        self.prefixes = mapped_prefixes(state, read_file(state / 'games.map', private=True, limit=65536).decode())
        if not self.prefixes:
            raise ValueError('Map the WoW Forever Wine prefix in Configure games first.')

    def path(self, pid):
        return str(self.exe) if self.image(pid) else ''

    def image(self, pid, prefix=None):
        proc = Path('/proc') / str(pid)
        try:
            if proc.stat().st_uid != os.getuid() or (proc / 'comm').read_bytes().strip().lower() != b'wow.exe':
                return ''
            if (proc / 'exe').resolve(strict=True).name not in WINE_LOADERS:
                return ''
            # Read argv[0] only. Do not inspect launcher arguments.
            with (proc / 'cmdline').open('rb') as f:
                name = bytearray()
                while len(name) < 4096:
                    ch = f.read(1)
                    if not ch or ch == b'\0':
                        break
                    name.extend(ch)
            name = os.fsdecode(bytes(name)).replace('\\', '/')
            if (proc / 'cwd').resolve(strict=True) != self.exe.parent:
                return ''
            if len(name) > 2 and name[1:3] == ':/':
                matches = any((p / 'dosdevices' / name[:2].lower() / name[3:]).resolve() == self.exe
                              for p in ([prefix] if prefix else self.prefixes))
            else:
                matches = (self.exe.parent / name).resolve() == self.exe
            return name if matches else ''
        except (OSError, ValueError, RuntimeError):
            return ''

    def find(self):
        return next((int(p.name) for p in Path('/proc').iterdir()
                     if p.name.isdigit() and self.path(p.name)), None)

    def server(self, pid):
        """Wine's server directory encodes the device and inode of its prefix."""
        proc = Path('/proc') / str(pid)
        try:
            if (proc.stat().st_uid != os.getuid() or
                    (proc / 'comm').read_bytes().strip() != b'wineserver' or
                    (proc / 'exe').resolve(strict=True).name != 'wineserver'):
                return False
            directory = (proc / 'cwd').resolve(strict=True)
            for prefix in self.prefixes:
                info = prefix.stat()
                if directory.name == f'server-{info.st_dev:x}-{info.st_ino:x}':
                    return prefix
        except (OSError, ValueError, RuntimeError):
            pass
        return False

    def syn_owner(self, game_pid, local, remote):
        """Retry an unattributed SYN using the exact endpoints, UID and inode."""
        for _ in range(2):
            inode = socket_inode(local, remote, state='02')
            if inode:
                if holds_socket(game_pid, inode):
                    return game_pid
                for proc in Path('/proc').iterdir():
                    if proc.name.isdecimal() and self.server(proc.name) and holds_socket(proc.name, inode):
                        return int(proc.name)
                break
            time.sleep(.005)
        return None

    def wine_owns(self, pid, server_pid, local, remote):
        """Use the game's existing Wine server to resolve a server-first TCP flow."""
        try:
            prefix = self.server(server_pid)
            if not prefix or not OWNER.is_file():
                return False
            image = self.image(pid, prefix)
            loader = Path(f'/proc/{pid}/exe').resolve(strict=True)
            server = Path(f'/proc/{server_pid}/exe').resolve(strict=True)
            if not image or loader.name not in WINE_LOADERS or loader.parent != server.parent:
                return False
            wine = loader.with_name(loader.name.removesuffix('-preloader'))
            if any(p.stat().st_uid not in (0, os.getuid()) or p.stat().st_mode & 0o022
                   for p in (wine, server, OWNER)):
                return False
            # Do not inherit unrelated account or client environment variables.
            allowed = ('HOME', 'USER', 'PATH', 'LANG', 'DISPLAY', 'XAUTHORITY',
                       'WAYLAND_DISPLAY', 'XDG_RUNTIME_DIR', 'DBUS_SESSION_BUS_ADDRESS')
            env = {key: os.environ[key] for key in allowed if key in os.environ}
            def endpoint(pair):
                return socket.inet_aton(pair[0]) + struct.pack('!H', pair[1])
            env.update(WINEPREFIX=str(prefix), WINESERVER=str(server), WINELOADER=str(wine),
                       WINEDLLOVERRIDES='winemenubuilder.exe=', WINEDEBUG='-all',
                       BRIDGE_GAME_IMAGE=image, BRIDGE_GAME_TUPLE=(endpoint(local) + endpoint(remote)).hex())
            result = subprocess.run([str(wine), str(OWNER)], env=env, cwd=OWNER.parent,
                                    stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                    stderr=subprocess.DEVNULL, timeout=1)
            return result.returncode == 42
        except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
            return False


def socket_inode(local, remote, state='01', *, uid=None):
    """Match both endpoints, state and owner of a socket with a real inode."""
    def endpoint(pair):
        return '%08X:%04X' % (struct.unpack('<I', socket.inet_aton(pair[0]))[0], pair[1])
    source, dest = endpoint(local), endpoint(remote)
    owner = str(os.getuid() if uid is None else uid)
    for family, prefix in (('tcp', ''), ('tcp6', '0000000000000000FFFF0000')):
        try:
            with (Path('/proc/net') / family).open() as table:
                for row in map(str.split, table):
                    if (len(row) > 9 and row[1] == prefix + source and row[2] == prefix + dest
                            and row[3] == state and row[7] == owner and row[9] != '0'):
                        return row[9]
        except OSError:
            continue
    return None


def holds_socket(pid, inode):
    if not inode:
        return False
    try:
        with os.scandir(f'/proc/{pid}/fd') as fds:
            for fd in fds:
                try:
                    if os.readlink(fd.path) == f'socket:[{inode}]':
                        return True
                except OSError:
                    continue
    except OSError:
        pass
    return False


def game_peers(pid):
    """Include only established IPv4 peers on TCP/3724 held by the real game."""
    peers = []
    with Path('/proc/net/tcp').open() as table:
        for row in map(str.split, table):
            if (len(row) <= 9 or not row[2].endswith(':0E8C') or row[3] != '01'
                    or row[7] != str(os.getuid()) or row[9] == '0'):
                continue
            ip = ipaddress.IPv4Address(bytes.fromhex(row[2].split(':')[0])[::-1])
            if ip.is_global and not ip.is_multicast and not ip.is_reserved and holds_socket(pid, row[9]):
                peers.append(ip)
    return peers


def original_destination(client):
    # Only accept the original IPv4 endpoint reported by Linux conntrack.
    raw = client.getsockopt(socket.SOL_IP, SO_ORIGINAL_DST, 16)
    return wire.parse_address(raw + bytes(12))


class GameBridge(wire.Bridge):
    """Pair an authenticated helper event with exactly one accepted TCP socket."""

    def __init__(self, token, game):
        super().__init__(token, ipc_port=0, proxy_port=0)
        self.game = game
        self.active_pid = None
        self.pending = {}
        self.pending_lock = threading.Lock()
        self.extra_servers = {}
        self.game_tcp = None

    def refresh_servers(self, now):
        pid = self.active_pid
        if not pid or not self.game.path(pid):
            self.game_tcp = None
            return
        try:
            peers = game_peers(pid)
            if not self.game.path(pid):
                return
            self.game_tcp = len(peers)
            current = {str(ip) for ip in peers if outside_ranges(ip)}
        except (OSError, ValueError):
            current = set()
            self.game_tcp = None
        self.extra_servers = recent_servers(self.extra_servers, current, now)

    def consider(self, pid, local, remote):
        ip = ipaddress.IPv4Address(remote[0])
        if remote[1] != 3724 or not ip.is_global or ip.is_multicast or ip.is_reserved or not local[1]:
            return False
        game_pid = self.active_pid
        if not game_pid or not self.socket_adapter or self.current_peer() is None:
            self.count('not_ready')
            return False
        if outside_ranges(ip) and remote[0] not in self.extra_servers:
            self.count('outside_ranges')
            return False
        if not pid:
            pid = self.game.syn_owner(game_pid, local, remote)
            if not pid:
                self.count('unknown_owner')
                return False
            self.count('recovered_owner')
        if pid != game_pid:
            if not self.game.server(pid):
                self.count('other_owner')
                return False
            self.count('wine_requests')
        if self.active_pid != game_pid or not self.game.path(game_pid):
            return False
        now = time.monotonic()
        with self.pending_lock:
            self.pending = {key: item for key, item in self.pending.items() if item[0] > now}
            if len(self.pending) >= 64:
                return False
            self.pending[local, remote] = (now + 10, game_pid, pid)
        self.count('game_requests')
        return True

    def count(self, name, amount=1):
        with self.stats_lock:
            self.stats[name] = self.stats.get(name, 0) + amount

    def lookup_flow(self, client, local):
        remote = original_destination(client)
        with self.pending_lock:
            until, pid, source = self.pending.pop((local, remote), (0, None, None))
        if until < time.monotonic() or not pid or self.active_pid != pid or not self.game.path(pid):
            self.count('unmatched')
            raise ValueError('No matching live WoW socket')
        # On server-first connections Wine may not give Wow.exe the Linux
        # descriptor until the greeting. Ask the same prefix about ownership.
        inode = socket_inode(local, remote)
        verified = holds_socket(pid, inode)
        if not verified and source != pid and holds_socket(source, inode):
            verified = self.game.wine_owns(pid, source, local, remote)
            if verified:
                self.count('wine_verified')
        if verified and self.game.path(pid) and self.active_pid == pid:
            return remote, pid, IDENTITY
        self.count('unverified')
        return remote, None, ''

    def reply(self, payload):
        tag, _, pid, flags, direction, reserved, family, src, dst = wire.TCP_REQUEST.unpack(payload)
        if (family == 2 and direction == 2 and reserved == bytes(3) and flags == 0x10
                and self.consider(pid, wire.parse_address(src), wire.parse_address(dst))):
            target = wire.address_bytes(('127.0.0.1', self.proxy_port))
            return wire.TCP_REPLY.pack(tag, 1, flags | 0x200, target, 1, 1, 0, 0)
        return wire.TCP_REPLY.pack(tag, 0, flags, dst, 0, 0, 0, 0)


def connect_helper(token_file):
    # A different local process must never receive the session secret.
    sock = socket.create_connection(HELPER, timeout=2)
    try:
        # Some kernels report UID 0 and inode 0 before accept(). Require
        # both a root-owned listener and the accepted socket for this tuple.
        if not socket_inode(HELPER, ('0.0.0.0', 0), state='0A', uid=0):
            raise OSError('Installed administrator helper is unavailable')
        deadline = time.monotonic() + 1
        while not socket_inode(HELPER, sock.getsockname(), uid=0):
            if time.monotonic() >= deadline:
                raise OSError('Installed administrator helper is unavailable')
            time.sleep(.01)
        secret = bytes.fromhex(read_file(token_file, private=True, limit=65).decode('ascii').strip())
        if len(secret) != 32:
            raise ValueError('Invalid helper session file')
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        wire.send_frame(sock, wire.HELLO_MSG, wire.HELLO.pack(wire.VERSION, 0, 0, secret))
        kind, data = wire.receive_frame(sock)
        if kind != wire.ACK_MSG or len(data) != wire.ACK.size or wire.ACK.unpack(data)[0] != wire.VERSION:
            raise ValueError('Routing helper refused this session')
        sock.settimeout(12)
        return sock
    except BaseException:
        sock.close()
        raise


class Session:
    def __init__(self, state, game, binary):
        self.state, self.game, self.binary = state, game, binary
        self.companion = self.helper = self.service = self.folder = None
        self.threads = []
        self.stop = threading.Event()
        self.status = state / 'forever-status.json'
        self.failure = None
        self.last_report = None
        self.last_write = 0

    def start(self, helper_token):
        private_directory(self.state)
        private_directory(self.state / 'sessions')
        self.folder = Path(tempfile.mkdtemp(prefix='forever-', dir=self.state / 'sessions'))
        secret = secrets.token_bytes(32)
        wire.write_token(self.folder / 'client.token', secret)
        self.service = GameBridge(secret, self.game)
        self.helper = connect_helper(helper_token)
        self.service.start()
        for target in (self.control, self.watch):
            thread = threading.Thread(target=target, daemon=True)
            thread.start()
            self.threads.append(thread)
        return {'EXITLAG_NETD': '127.0.0.1:%d' % self.service.ipc_port,
                'EXITLAG_NETD_TOKEN': 'Z:' + str(self.folder / 'client.token'),
                'EXITLAG_MACOS_SAFE_QT_TIMERS': '1'}

    def control(self):
        try:
            while not self.stop.is_set():
                kind, payload = wire.receive_frame(self.helper)
                if kind == wire.PING and not payload:
                    wire.send_frame(self.helper, wire.PONG)
                elif kind == wire.TCP_REQ and len(payload) == wire.TCP_REQUEST.size:
                    wire.send_frame(self.helper, wire.TCP_RESP, self.service.reply(payload))
                else:
                    raise ValueError('Unexpected Linux TCP helper frame')
        except (OSError, EOFError, ValueError, struct.error) as e:
            if not self.stop.is_set():
                self.failure = type(e).__name__
        finally:
            self.helper.close()

    def publish(self, error=None):
        report = self.service.snapshot()
        active = [f for f in report.pop('flows') if f.get('relay') and f['active']]
        report['active'] = len(active)
        report['bidirectional'] = sum(bool(f['bytes_sent'] and f['bytes_received']) for f in active)
        report['active_bytes_sent'] = sum(f['bytes_sent'] for f in active)
        report['active_bytes_received'] = sum(f['bytes_received'] for f in active)
        report.update(companion=bool(self.service.active_pid), game_tcp=self.service.game_tcp,
                      extra_servers=len(self.service.extra_servers),
                      helper_error=self.failure, companion_error=error)
        now = time.monotonic()
        if self.last_report != report or now - self.last_write >= 5:
            private_json(self.status, dict(report, updated=time.time()))
            self.last_report, self.last_write = report, now

    def watch(self):
        error = None
        retry = 0
        next_scan = 0
        try:
            while not self.stop.is_set():
                current = self.companion
                pid = (current.native_pid if current and self.game.path(current.native_pid)
                       else self.game.find())
                if current and (current.native_pid != pid or current.child.poll() is not None):
                    self.retire()
                if pid and not self.companion and time.monotonic() >= retry:
                    try:
                        native = str(self.game.exe)
                        self.companion = Companion({native: IDENTITY}, native=native, port=51903,
                            resolver=self.game, native_pid=pid, state=self.state, binary=self.binary)
                        config = self.companion.start()
                        adapter = WineSocketAdapter.load(config, os.getuid(), [IDENTITY], 51903)
                        self.service.socket_adapter = adapter
                        self.service.active_pid = pid
                        error = None
                        next_scan = 0
                    except (OSError, ValueError, RuntimeError, KeyError, TypeError) as e:
                        self.retire()
                        error = type(e).__name__
                        retry = time.monotonic() + 4
                now = time.monotonic()
                if self.service.active_pid and now >= next_scan:
                    self.service.refresh_servers(now)
                    next_scan = now + 2
                self.publish(error)
                self.stop.wait(.5)
        finally:
            self.retire()

    def retire(self):
        self.service.active_pid = None
        self.service.socket_adapter = None
        self.service.game_tcp = None
        if self.companion:
            self.companion.close()
            self.companion = None

    def close(self):
        self.stop.set()
        if self.helper:
            try:
                self.helper.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            self.helper.close()
        if self.service:
            self.service.close()
        for thread in self.threads:
            thread.join(timeout=12)
        if self.folder:
            (self.folder / 'client.token').unlink(missing_ok=True)
            self.folder.rmdir()
        self.status.unlink(missing_ok=True)
