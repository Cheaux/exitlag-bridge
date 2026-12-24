"""Offline tests for the Linux handoff to the Mac Wine socket adapter."""
import io
import json
import os
from pathlib import Path
import secrets
import socket
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'installers/linux'))
import forever as f
import app as desktop
from test_bridge import Echo, Shim
from test_wine_socket import AdapterServer

b = f.wire
SERVER = ('24.105.1.25', 3724)
SOURCE = ('192.0.2.1', 31241)


class ForeverRouting(unittest.TestCase):
    def setUp(self):
        self.game = mock.Mock()
        self.game.path.side_effect = lambda pid: '/_forever_/Wow.exe' if pid == 123 else ''
        self.game.server.side_effect = lambda pid: pid == 456
        self.game.syn_owner.return_value = None
        self.bridge = f.GameBridge(secrets.token_bytes(32), self.game)
        self.addCleanup(self.bridge.close)
        self.bridge.active_pid = 123
        self.token = secrets.token_bytes(32)
        self.adapter = AdapterServer(321, self.token)
        self.addCleanup(self.adapter.close)
        self.bridge.socket_adapter = f.WineSocketAdapter(321, f.IDENTITY, self.token, self.adapter.port)
        self.echo = Echo(b'')
        self.addCleanup(self.echo.close)
        self.bridge.start()
        self.shim = Shim(self.bridge, self.echo.endpoint, nested=True)
        self.addCleanup(self.shim.close)

    def reply(self, owner=123, src=SOURCE, dest=SERVER, family=2, direction=2):
        payload = b.TCP_REQUEST.pack(15, 24, owner, 0x10, direction, bytes(3), family,
                                     b.address_bytes(src), b.address_bytes(dest))
        return b.TCP_REPLY.unpack(self.bridge.reply(payload))

    def test_only_eligible_connects_go_to_private_listener(self):
        for option in [dict(owner=0), dict(owner=111), dict(direction=1), dict(family=23),
                       dict(dest=('127.0.0.1', 3724)), dict(dest=(SERVER[0], 443)),
                       dict(dest=('10.0.0.0', 3724)), dict(dest=('1.1.1.1', 3724)),
                       dict(dest=('239.1.2.3', 3724)), dict(src=(SOURCE[0], 0))]:
            with self.subTest(option=option):
                result = self.reply(**option)
                self.assertEqual(result[1], 0)
                self.assertEqual(b.parse_address(result[3]), option.get('dest', SERVER))
                self.assertFalse(self.bridge.pending)
        tag, verdict, flags, dest, *changed = self.reply()
        self.assertEqual((tag, verdict, flags, changed), (15, 1, 0x210, [1, 1, 0, 0]))
        self.assertEqual(b.parse_address(dest), ('127.0.0.1', self.bridge.proxy_port))

    def test_no_game_or_missing_shim_goes_direct(self):
        self.bridge.active_pid = None
        self.assertEqual(self.reply()[1], 0)
        self.bridge.active_pid = 123
        self.bridge.drop_peer(self.bridge.current_peer())
        self.assertEqual(self.reply()[1], 0)
        self.assertFalse(self.bridge.pending)

    def test_first_request_during_handshake_uses_acknowledged_peer(self):
        # Pause the IPC thread between sending ACK and publishing the peer.
        # Start the first game request while publication is still pending.
        self.bridge.drop_peer(self.bridge.current_peer())
        requested = threading.Event()
        peer_type, current = b.Peer, self.bridge.current_peer

        def publish(sock):
            requested.wait(timeout=2)
            return peer_type(sock)

        def read():
            requested.set()
            return current()

        with mock.patch.object(b, 'Peer', side_effect=publish), \
                mock.patch.object(self.bridge, 'current_peer', side_effect=read):
            try:
                shim = Shim(self.bridge)
                self.addCleanup(shim.close)
                self.assertEqual(self.reply()[1], 1)
                self.assertTrue(requested.is_set())
            finally:
                requested.set()

    def test_unknown_syn_needs_independent_owner_and_exact_socket_check(self):
        self.assertEqual(self.reply(owner=0)[1], 0)
        self.game.syn_owner.assert_called_once_with(123, SOURCE, SERVER)
        self.game.syn_owner.return_value = 456
        self.assertEqual(self.reply(owner=0)[1], 1)
        self.assertEqual(self.bridge.pending[SOURCE, SERVER][1:], (123, 456))
        self.assertFalse(self.shim.locals)

    def test_extra_server_is_learned_only_from_game_and_expires(self):
        extra = ('1.1.1.1', 3724)
        self.assertEqual(self.reply(dest=extra)[1], 0)
        with mock.patch.object(f, 'game_peers', return_value=[f.ipaddress.IPv4Address(extra[0])]):
            self.bridge.refresh_servers(0)
        self.assertEqual(self.reply(dest=extra, owner=111)[1], 0)
        self.assertEqual(self.reply(dest=extra)[1], 1)
        with mock.patch.object(f, 'game_peers', return_value=[]):
            self.bridge.refresh_servers(1800)
        self.assertEqual(self.reply(dest=extra)[1], 0)

    @mock.patch.object(f, 'original_destination', return_value=SERVER)
    @mock.patch.object(f, 'socket_inode', return_value='321')
    @mock.patch.object(f, 'holds_socket', return_value=True)
    def test_wrong_source_replay_and_expiry_are_rejected(self, held, inode, destination):
        self.reply()
        with self.assertRaises(ValueError):
            self.bridge.lookup_flow(None, (SOURCE[0], SOURCE[1] + 1))
        self.assertEqual(self.bridge.lookup_flow(None, SOURCE), (SERVER, 123, f.IDENTITY))
        with self.assertRaises(ValueError):
            self.bridge.lookup_flow(None, SOURCE)
        self.reply()
        self.bridge.pending[SOURCE, SERVER] = (time.monotonic() - 1, 123, 123)
        with self.assertRaises(ValueError):
            self.bridge.lookup_flow(None, SOURCE)
        self.reply()
        self.bridge.active_pid = 999
        with self.assertRaises(ValueError):
            self.bridge.lookup_flow(None, SOURCE)

    @mock.patch.object(f, 'original_destination', return_value=SERVER)
    @mock.patch.object(f, 'socket_inode', return_value='321')
    @mock.patch.object(f, 'holds_socket', side_effect=lambda pid, ino: pid == 456)
    def test_wine_does_not_claim_other_clients(self, held, inode, destination):
        self.game.wine_owns.return_value = False
        self.assertEqual(self.reply(owner=456)[1], 1)
        self.assertEqual(self.bridge.lookup_flow(None, SOURCE), (SERVER, None, ''))
        self.game.wine_owns.assert_called_once_with(123, 456, SOURCE, SERVER)
        self.assertEqual(self.bridge.snapshot()['unverified'], 1)
        self.assertFalse(self.shim.locals)

    @mock.patch.object(f, 'original_destination', return_value=SERVER)
    @mock.patch.object(f, 'socket_inode', return_value='321')
    @mock.patch.object(f, 'holds_socket', side_effect=lambda pid, ino: pid == 456)
    def test_wine_server_handoff_to_real_loopback_relay(self, held, inode, destination):
        self.game.wine_owns.return_value = True
        with socket.socket() as game:
            game.settimeout(2)
            game.bind(('127.0.0.1', 0))
            reply = self.reply(owner=456, src=game.getsockname())
            game.connect(b.parse_address(reply[3]))
            game.sendall(b'hello')
            self.assertEqual(b.receive_exact(game, 5), b'hello')
            self.assertEqual(self.shim.locals, self.adapter.bound)
            self.assertEqual(self.shim.locals, self.echo.peers)
            self.assertEqual(self.shim.resolved, [f.IDENTITY, ''])
        report = self.bridge.snapshot()
        self.assertEqual(report['wine_verified'], 1)
        self.assertEqual(report['redirected'], 1)
        self.assertEqual(report['direct'], 0)
        self.assertEqual(report['adapter_errors'], 0)

    def test_unsolicited_local_connection_never_contacts_exitlag(self):
        with socket.create_connection(('127.0.0.1', self.bridge.proxy_port), timeout=2) as client:
            self.assertEqual(client.recv(1), b'')
        self.assertFalse(self.shim.locals)
        self.assertEqual(self.bridge.snapshot()['redirected'], 0)

    def test_report_excludes_peer_addresses_and_secrets(self):
        self.bridge.flows = [dict(relay=True, active=True, bytes_sent=32, bytes_received=22,
                                  original='192.0.2.11:3724', pid=123)]
        with tempfile.TemporaryDirectory() as tmp:
            session = f.Session(Path(tmp), self.game, None)
            session.service = self.bridge
            session.publish()
            raw = session.status.read_text()
            self.assertFalse(session.status.stat().st_mode & 0o077)
            self.assertNotIn('192.0.2.11', raw)
            self.assertNotIn(self.token.hex(), raw)
            self.assertNotIn('flows', json.loads(raw))
            self.assertEqual(json.loads(raw)['bidirectional'], 1)
            self.assertIn('using ExitLag', f.status_text(Path(tmp)))
            self.bridge.flows[0]['active'] = False
            session.publish()
            self.assertNotIn('using ExitLag', f.status_text(Path(tmp)))
            with mock.patch.object(f.time, 'time', return_value=time.time() + 60):
                self.assertIn('out of date', f.status_text(Path(tmp)))


class GameIdentity(unittest.TestCase):
    def test_desktop_selection_is_private_and_excludes_the_companion(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp).resolve() / 'state'
            game = state.parent / 'World of Warcraft/_forever_/Wow.exe'
            game.parent.mkdir(parents=True)
            game.touch()
            self.assertIsNone(f.saved_game(state))
            self.assertFalse(state.exists())
            f.save_game(state, game)
            self.assertEqual(f.saved_game(state), game)
            self.assertFalse((state / 'forever-game.json').stat().st_mode & 0o077)
            companion = state / 'prefix/drive_c/_forever_/Wow.exe'
            companion.parent.mkdir(parents=True)
            companion.touch()
            with self.assertRaises(ValueError):
                f.save_game(state, companion)
            self.assertEqual(f.saved_game(state), game)
            game.unlink()
            with self.assertRaises(FileNotFoundError):
                f.game_executable(state, f.saved_game(state))
            f.save_game(state, None)
            self.assertIsNone(f.saved_game(state))

    def test_second_window_cannot_stop_running_session(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp)
            lease = state / 'desktop.lease'
            lease.write_text('run\n')
            app = desktop.Desktop.__new__(desktop.Desktop)
            app.lock, app.state = None, state
            app.stop_session()
            self.assertEqual(lease.read_text(), 'run\n')

    def test_preference_only_when_game_closed_and_undo_matches(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp).resolve()
            game = state / '_forever_' / 'Wow.exe'
            config = game.parent / 'WTF' / 'Config.wtf'
            config.parent.mkdir(parents=True)
            original = b'SET Test "1"\r\n'
            config.write_bytes(original)
            game.touch()
            prefix = state / 'launcher'
            prefix.mkdir()
            mapping = state / 'games.map'
            mapping.write_text(f'wineprefix:{prefix}\t{f.IDENTITY}\n')
            mapping.chmod(0o600)
            with mock.patch.object(f.subprocess, 'check_output', return_value=b'Wow.exe\n'):
                self.assertIn('Close WoW', f.prepare_tcp(state, game))
                self.assertEqual(config.read_bytes(), original)
            with mock.patch.object(f.subprocess, 'check_output', return_value=b'wineserver\n'):
                f.prepare_tcp(state, game)
                self.assertEqual(config.read_bytes(), original + b'SET useTCP "1"\r\n')
                f.prepare_tcp(state, game, undo=True)
                self.assertEqual(config.read_bytes(), original)

    def test_reject_exitlag_prefix_and_wrong_game(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp)
            game = state / '_forever_' / 'Wow.exe'
            game.parent.mkdir()
            game.touch()
            private = state / 'prefix'
            private.mkdir()
            mapping = state / 'games.map'
            mapping.write_text(f'wineprefix:{private}\t{f.IDENTITY}\n')
            mapping.chmod(0o600)
            with self.assertRaises(ValueError):
                f.Game(state, game)
            real = state / 'gamelauncher'
            real.mkdir()
            mapping.write_text(f'wineprefix:{real}\t{f.IDENTITY}\n')
            self.assertEqual(f.Game(state, game).prefixes, {real.resolve()})
            with self.assertRaises(ValueError):
                f.Game(state, mapping)
            mapping.chmod(0o644)
            with self.assertRaises(ValueError):
                f.Game(state, game)

    @unittest.skipUnless(sys.platform == 'linux', 'Linux TCP table')
    def test_real_inodes_must_match_both_endpoints_and_the_owner(self):
        with socket.socket() as listener:
            listener.bind(('127.0.0.1', 0))
            listener.listen(1)
            with socket.create_connection(listener.getsockname()) as client, listener.accept()[0] as peer:
                inode = f.socket_inode(client.getsockname(), listener.getsockname())
                self.assertTrue(inode)
                self.assertTrue(f.holds_socket(os.getpid(), inode))
                self.assertFalse(f.holds_socket(999999999, inode))
                self.assertIsNone(f.socket_inode(client.getsockname(), ('127.0.0.1', 0)))


class SessionTests(unittest.TestCase):
    def test_pending_tcp_row_without_an_inode_is_not_an_accepted_socket(self):
        local, remote = ('127.0.0.1', 9000), ('127.0.0.1', 9001)
        for owner, inode, expected in [('0', '0', None), ('1000', '123', None), ('0', '123', '123')]:
            row = f'1: 0100007F:2328 0100007F:2329 01 0:0 0:0 0 {owner} 0 {inode}\n'
            with self.subTest(owner=owner, inode=inode), \
                    mock.patch.object(Path, 'open', side_effect=lambda: io.StringIO(row)):
                self.assertEqual(f.socket_inode(local, remote, uid=0), expected)

    def test_unaccepted_helper_times_out_before_reading_the_key(self):
        with mock.patch.object(f.socket, 'create_connection') as connect, \
                mock.patch.object(f, 'socket_inode', side_effect=['123', None]) as inode, \
                mock.patch.object(f.time, 'monotonic', side_effect=[0, 2]), \
                mock.patch.object(f, 'read_file') as read:
            local = ('127.0.0.1', 9001)
            connect.return_value.getsockname.return_value = local
            with self.assertRaisesRegex(OSError, 'administrator helper'):
                f.connect_helper(None)
            self.assertEqual(inode.call_args_list, [
                mock.call(f.HELPER, ('0.0.0.0', 0), state='0A', uid=0),
                mock.call(f.HELPER, local, uid=0)])
            read.assert_not_called()
            connect.return_value.close.assert_called_once_with()

    def test_no_game_heartbeat_direct_and_private_cleanup(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp)
            game = mock.Mock()
            game.find.return_value = None
            session = f.Session(state, game, None)
            client, server = socket.socketpair()
            with server, mock.patch.object(f, 'connect_helper', return_value=client):
                try:
                    server.settimeout(2)
                    env = session.start(None)
                    self.assertTrue(env['EXITLAG_NETD'].startswith('127.0.0.1:'))
                    token = Path(env['EXITLAG_NETD_TOKEN'].removeprefix('Z:'))
                    self.assertFalse(token.stat().st_mode & 0o077)
                    b.send_frame(server, b.PING)
                    self.assertEqual(b.receive_frame(server), (b.PONG, b''))
                    data = b.TCP_REQUEST.pack(12, 20, 123, 0x10, 2, bytes(3), 2,
                                              b.address_bytes(SOURCE), b.address_bytes(SERVER))
                    b.send_frame(server, b.TCP_REQ, data)
                    kind, payload = b.receive_frame(server)
                    self.assertEqual(kind, b.TCP_RESP)
                    self.assertEqual(b.TCP_REPLY.unpack(payload),
                                     (12, 0, 0x10, b.address_bytes(SERVER), 0, 0, 0, 0))
                finally:
                    session.close()
            self.assertFalse(session.status.exists())
            self.assertEqual(list((state / 'sessions').iterdir()), [])
            self.assertTrue(all(not thread.is_alive() for thread in session.threads))

    @unittest.skipIf(os.getuid() == 0, 'Requires a user-owned listener')
    def test_user_listener_never_receives_administrator_session_key(self):
        with socket.socket() as listener:
            listener.bind(('127.0.0.1', 0))
            listener.listen(1)
            listener.settimeout(2)
            with mock.patch.object(f, 'HELPER', listener.getsockname()), \
                    mock.patch.object(f, 'read_file') as read:
                with self.assertRaisesRegex(OSError, 'administrator helper'):
                    f.connect_helper(None)
                read.assert_not_called()
            with listener.accept()[0] as peer:
                peer.settimeout(1)
                self.assertEqual(peer.recv(4), b'')


if __name__ == '__main__':
    unittest.main()
