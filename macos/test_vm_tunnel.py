"""WoW tunnel scope and local traffic tests. No VM, administrator or account required."""
import os
from pathlib import Path
import socket
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import vm_tunnel as vm
import vm_udp


# A synthetic private source is required to exercise the interface guard.
SOURCE = str(vm.PRIVATE[0][2])


class Discovery(unittest.TestCase):
    def test_exact_process_user_source_and_service(self):
        listing = f"""p25
u501
n{SOURCE}:1333->1.1.1.1:3724
n{SOURCE}:2133->1.1.1.1:3724
n{SOURCE}:1334->8.8.8.8:443
n{SOURCE}:1335->192.168.0.0:3724
n{SOURCE}:1336->224.0.0.2:3724
n{SOURCE}:1337->10.0.0.0:3724
n127.0.0.1:1338->8.8.8.8:3724
n{SOURCE}:0->8.8.8.8:3724
n{SOURCE}:1458->8.8.999.8:3724
p26
u501
n{SOURCE}:1339->8.8.8.8:3724
p25
u502
n{SOURCE}:1340->8.8.8.8:3724
"""
        self.assertEqual(vm.endpoints(listing, 25, 501), ((SOURCE, '1.1.1.1'),))

    def test_changed_process_or_multiple_clients(self):
        exe = '/App/_forever_/WoW'
        with mock.patch.object(vm, 'load_identities', return_value={exe: 'Wow.exe'}), \
             mock.patch.object(vm.os, 'getuid', return_value=501), \
             mock.patch.object(vm.os, 'geteuid', return_value=501), \
             mock.patch.object(vm.subprocess, 'check_output', return_value='25 26'), \
             mock.patch.object(vm.subprocess, 'run') as query, \
             mock.patch.object(vm.NativeIdentity, 'path') as path:
            query.return_value.returncode = 0
            query.return_value.stdout = (f'p25\nu501\nn{SOURCE}:11->1.1.1.1:3724\n'
                                           f'p26\nu501\nn{SOURCE}:12->1.1.1.1:3724\n')
            path.side_effect = [exe, exe, '/other']
            self.assertEqual(vm.find_game().pid, 25)
            path.side_effect = [exe, '/other', '/other']
            with self.assertRaises(ValueError):
                vm.find_game()
            path.side_effect = [exe] * 4
            with self.assertRaises(ValueError):
                vm.find_game()

    def test_filter_order_and_validation(self):
        pairs = [(SOURCE, '1.1.1.1'), (SOURCE, '8.8.8.8')]
        config = vm.tunnel_rules(501, pairs, [52342, 52344])
        self.assertEqual([s.split()[0] for s in config.splitlines()], ['rdr', 'rdr', 'pass', 'pass'])
        self.assertEqual(config.count('user 501 flags S/SA keep state'), 2)
        self.assertEqual(config.count(f'from {SOURCE}/32'), 4)
        self.assertEqual(config.count(' port 3724'), 4)
        self.assertNotIn('udp', config)
        for bad in [(0, pairs, [4444, 5555]), (501, pairs, [23, 44]),
                    (501, pairs, [5555, 5555]), (501, pairs, [5555]),
                    (501, [('127.0.0.1', '1.1.1.1')], [5555]),
                    (501, [(SOURCE, '192.168.0.0')], [5555]),
                    (501, [(SOURCE, '1.1.1.1\npass')], [5555])]:
            with self.subTest(case=bad), self.assertRaises(ValueError):
                vm.tunnel_rules(*bad)


class Tunnel(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir='/tmp')
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / 'guest.sock'
        self.listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.addCleanup(self.listener.close)
        self.listener.bind(str(self.path))
        self.path.chmod(0o600)
        self.listener.listen()
        self.listener.settimeout(2)

    def tunnel(self):
        with mock.patch.object(vm.os, 'geteuid', return_value=501):
            t = vm.GameTunnel(234, sys.executable, 'WoW', '198.51.100.3', self.path)
        self.addCleanup(t.close)
        t.identities.path = mock.Mock(return_value=t.executable)
        t.owner_lookup = lambda local: (234, 'WoW')
        return t

    def test_private_ssh_stream_required(self):
        link = self.path.with_name('link')
        link.symlink_to(self.path)
        with self.assertRaises(ValueError):
            vm.check_channel(link)
        self.path.parent.chmod(0o755)
        with self.assertRaises(ValueError):
            self.tunnel()
        self.path.parent.chmod(0o700)
        self.path.chmod(0o660)
        with self.assertRaises(ValueError):
            self.tunnel()

    def test_scope_is_checked_again_before_connect(self):
        t = self.tunnel()
        self.assertEqual(t.ipc.fileno(), -1)
        for pid, identity, destination in [(0, '', t.test_destination),
                                           (235, 'WoW', t.test_destination),
                                           (234, 'other', t.test_destination),
                                           (234, 'WoW', ('198.51.100.7', 3724))]:
            with self.assertRaises(OSError):
                t.connect_route(pid, identity, '127.0.0.1', destination)
        t.identities.path.return_value = '/other'
        with self.assertRaises(OSError):
            t.connect_route(234, 'WoW', '127.0.0.1', t.test_destination)
        t.identities.path.return_value = t.executable
        self.path.chmod(0o666)
        with self.assertRaises(ValueError):
            t.connect_route(234, 'WoW', '127.0.0.1', t.test_destination)

    def test_bidirectional_data_and_half_close(self):
        t = self.tunnel()
        t.start()
        with socket.create_connection(('127.0.0.1', t.proxy_port), 3) as game:
            game.sendall(b'hello')
            game.shutdown(socket.SHUT_WR)
            with self.listener.accept()[0] as guest:
                guest.settimeout(2)
                self.assertEqual(guest.makefile('rb').read(), b'hello')
                guest.sendall(b'goodbye')
                guest.shutdown(socket.SHUT_WR)
                self.assertEqual(game.makefile('rb').read(), b'goodbye')
        self.assertEqual(t.snapshot()['redirected'], 1)
        self.assertEqual(t.snapshot()['direct'], 0)


class Datagrams(unittest.TestCase):
    def test_only_approved_game_peer_and_service(self):
        listing = (f'p123\nu501\nn{SOURCE}:43210->1.1.1.1:29503\n'
                   f'n{SOURCE}:54321->8.8.8.8:29501\nn{SOURCE}:54323->224.0.0.1:29503\n'
                   f'n{SOURCE}:54322->127.0.0.1:29503\nn*:61111\n'
                   f'p777\nu501\nn{SOURCE}:43211->9.9.9.9:29503\n')
        self.assertEqual(vm_udp.peers(listing, 123, 501), {(SOURCE, 43210, '1.1.1.1')})
        self.assertEqual(vm_udp.peers(listing, 123, 502), set())
        with mock.patch.object(vm_udp, 'game_peers', return_value={
                (SOURCE, 1234, '1.1.1.1'), (SOURCE, 1235, '8.8.8.8')}):
            self.assertIsNone(vm_udp.candidate(None))
        with mock.patch.object(vm_udp, 'game_peers', return_value={
                (SOURCE, 1234, '1.1.1.1'), (SOURCE, 1235, '1.1.1.1')}):
            self.assertIsNone(vm_udp.candidate(None))
        redirects, route = vm_udp.rules(501, (SOURCE, '1.1.1.1'), 53000)
        self.assertIn('port 29503 -> 127.0.0.1 port 53000', redirects)
        self.assertIn('user 501 keep state', route)
        with self.assertRaises(ValueError):
            vm_udp.rules(501, (SOURCE, '127.0.0.1'), 53000)

    def test_frames_are_bounded_and_the_original_socket_stays_pinned(self):
        one, two = socket.socketpair()
        self.addCleanup(two.close)
        self.addCleanup(one.close)
        with mock.patch.object(vm_udp.os, 'geteuid', return_value=501):
            tunnel = vm_udp.DatagramTunnel(None, ('127.0.0.1', '1.1.1.1'), one)
        self.addCleanup(tunnel.close)
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as game, \
             socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as other:
            for client in (game, other):
                client.connect(('127.0.0.1', tunnel.port))
                client.settimeout(2)
            two.settimeout(2)
            two.sendall(b'WUD1')
            tunnel.start()
            peers = {(*game.getsockname(), '1.1.1.1')}
            with mock.patch.object(vm_udp, 'game_peers', return_value=peers):
                other.send(b'wrong process')
                game.send(b'xyz')
                self.assertEqual(vm_udp.receive_exact(two, 5), b'\0\3xyz')
                peers.add((*other.getsockname(), '1.1.1.1'))
                other.send(b'wrong socket')
                game.send(b'abc')
                self.assertEqual(vm_udp.receive_exact(two, 5), b'\0\3abc')
                two.sendall(b'\0')
                two.sendall(b'\3xyz\0\0')
                self.assertEqual(game.recv(8), b'xyz')
                self.assertEqual(game.recv(8), b'')
                two.sendall(struct.pack('!H', 65535))
                self.assertTrue(tunnel.done.wait(1))
                self.assertEqual((tunnel.sent, tunnel.received, tunnel.rejected), (2, 2, 2))


@unittest.skipUnless(sys.platform == 'darwin' and os.getuid() >= 500, 'Native Mac user required')
class NativeSocketOwner(unittest.TestCase):
    def test_inspect_only_exact_connected_sockets(self):
        with tempfile.TemporaryDirectory() as d:
            library = Path(d) / 'vm-owner.dylib'
            subprocess.run(['/usr/bin/xcrun', 'clang', '-O2', '-Wall', '-Wextra', '-Werror',
                            '-dynamiclib', str(Path(__file__).with_name('vm-owner.c')),
                            '-o', str(library)], check=True)
            native = vm.NativeIdentity({}).path(os.getpid())
            game = vm.GameSession(os.getpid(), native, 'game', ())
            other = vm.GameSession(os.getpid(), '/unrelated', 'game', ())
            for kind, proto in ((socket.SOCK_DGRAM, socket.IPPROTO_UDP),
                                (socket.SOCK_STREAM, socket.IPPROTO_TCP)):
                with self.subTest(proto=proto), socket.socket(socket.AF_INET, kind) as srv, \
                     socket.socket(socket.AF_INET, kind) as cli:
                    srv.bind(('127.0.0.1', 0))
                    target = srv.getsockname()
                    if kind == socket.SOCK_STREAM:
                        srv.listen()
                    cli.connect(target)
                    source = cli.getsockname()
                    match = vm.SocketOwner(library, game, proto, target)
                    self.assertEqual(match(source), (game.pid, 'game'))
                    self.assertEqual(match.hint, cli.fileno())
                    self.assertEqual(vm.SocketOwner(library, other, proto, target)(source), (0, ''))
                    wrong = (target[0], target[1]-1)
                    self.assertEqual(vm.SocketOwner(library, game, proto, wrong)(source), (0, ''))
                    cli.close()
                    self.assertEqual(match(source), (0, ''))


if __name__ == '__main__':
    unittest.main()
