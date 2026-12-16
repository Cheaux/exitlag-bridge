"""Automatic launcher boundaries and actual loopback companion reloading."""
import contextlib
import fcntl
import hashlib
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
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'installers'))
import auto_common as c
import auto_agent as agent
import auto_service as service
import companion
import test_bridge
from test_wine_socket import AdapterServer
from wine_socket import ReloadingWineSocketAdapter
from bridge import load_identities


class CompanionUpgrade(unittest.TestCase):
    @staticmethod
    def image(timestamp=123, payload=b'bridge fixture'):
        header = bytearray(160)
        header[:2] = b'MZ'
        header[60:64] = (120).to_bytes(4, 'little')
        header[120:126] = b'PE\0\0\x64\x86'
        header[128:132] = timestamp.to_bytes(4, 'little')
        return bytes(header) + payload

    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        base = Path(root.name)
        self.prefix = base / 'prefix'
        self.target = self.prefix / 'drive_c/Game/Wow.exe'
        self.target.parent.mkdir(parents=True)
        self.binary = base / 'build/WowClassic.exe'
        self.binary.parent.mkdir()
        self.binary.write_bytes(self.image())
        self.manifest = base / 'payloads/manifest.json'
        self.manifest.parent.mkdir()
        digest = hashlib.sha256(self.image()).hexdigest()
        self.manifest.write_text(json.dumps(dict(files={'WowClassic.exe': digest})))

    def install(self):
        companion.install_companion(self.prefix, self.target, self.binary)

    def test_timestamp_only_rebuild_is_accepted_and_reopen_does_not_rewrite(self):
        self.target.write_bytes(self.image(timestamp=0x98765432))
        self.install()
        self.assertEqual(self.target.read_bytes(), self.image())
        with mock.patch('bridge_setup.component_io.atomic_file') as replace:
            self.install()
        replace.assert_not_called()

    def test_unknown_executable_or_corrupt_package_is_preserved(self):
        for current in (b'', b'MZ', self.image(payload=b'bridge fixturE'),
                        self.image() + b'changed', self.image().replace(b'PE', b'XX')):
            self.target.write_bytes(current)
            with self.assertRaises(ValueError):
                self.install()
            self.assertEqual(self.target.read_bytes(), current)
        self.target.write_bytes(self.image())
        self.binary.write_bytes(self.image(timestamp=321))
        with self.assertRaises(ValueError):
            self.install()
        self.assertEqual(self.target.read_bytes(), self.image())

    def test_first_install_and_known_predecessor(self):
        self.install()
        self.assertEqual(self.target.read_bytes(), self.image())
        previous = self.image(payload=b'previous version')
        self.target.write_bytes(previous)
        with mock.patch.object(companion, 'PREVIOUS_IMAGES', {companion.image_digest(previous)}):
            self.install()
        self.assertEqual(self.target.read_bytes(), self.image())

    def test_failed_upgrade_and_links_do_not_touch_other_files(self):
        old = self.image(timestamp=4444)
        self.target.write_bytes(old)
        with mock.patch('os.replace', side_effect=OSError), self.assertRaises(OSError):
            self.install()
        self.assertEqual(self.target.read_bytes(), old)
        outside = self.target.rename(self.prefix / 'other')
        self.target.symlink_to(outside)
        with self.assertRaises((OSError, ValueError)):
            self.install()
        self.target.unlink()
        os.link(outside, self.target)
        with self.assertRaises(ValueError):
            self.install()
        self.target.unlink()
        self.target.parent.rmdir()
        self.target.parent.symlink_to(self.prefix)
        with self.assertRaises(ValueError):
            self.install()
        self.assertEqual(outside.read_bytes(), old)
        self.assertFalse((self.prefix / 'Wow.exe').exists())


class GameServers(unittest.TestCase):
    def scan(self, sockets, changed=False):
        resolver = mock.Mock(identities={'/App/WoW': 'Wow.exe'})
        def path(pid):
            return '/App/WoW' if pid == 80 else '/App/Other'
        resolver.path.side_effect = ['/App/WoW', '/App/Other', '/App/Reused'] if changed else path
        with mock.patch.object(service.subprocess, 'check_output', return_value='80\n90\n'), \
                mock.patch.object(service.subprocess, 'run', return_value=mock.Mock(
                    returncode=0, stdout=sockets)) as query:
            result = service.extra_game_servers(resolver, 501)
        command = query.call_args.args[0]
        self.assertIn('-sTCP:ESTABLISHED', command)
        self.assertIn('-i4TCP', command)
        self.assertEqual(command[command.index('-p') + 1], '80')
        self.assertEqual(command[command.index('-u') + 1], '501')
        return result

    def test_only_public_exact_game_peers_and_no_base_network_duplicates(self):
        peers = ['8.8.8.8:3724', '1.1.1.1:443', '10.0.0.0:3724', '127.0.0.1:3724',
                 '0.0.0.0:3724', '224.0.0.1:3724', '255.255.255.255:3724',
                 '24.105.52.5:3724', '64.224.25.1:3724', '1.2.3.999:3724',
                 '169.254.10.1:3724', '100.64.0.1:3724', '[::1]:3724',
                 '1.2.3.4/24:3724', '2.2.2.2:3724 extra']
        sockets = 'p80\nu501\n' + ''.join('n192.0.2.2:55555->' + peer + '\n' for peer in peers)
        sockets += 'p90\nu501\nn192.0.2.2:1->8.8.4.4:3724\np80\nu502\nn192.0.2.2:2->9.9.9.9:3724\n'
        self.assertEqual(self.scan(sockets), {'8.8.8.8'})
        self.assertFalse(self.scan('p80\nu501\nn192.0.2.2:1->8.8.8.8:3724', changed=True))

    def test_reconnect_cache_is_bounded_expires_and_tolerates_query_failure(self):
        entries = service.GameServers()
        with mock.patch.object(service, 'extra_game_servers',
                               side_effect=[{f'8.8.8.{i}' for i in range(1, 30)}, OSError(), set()]) as observe:
            first = entries.targets(None, 501, 0)
            self.assertEqual(len(first), len(service.TARGETS) + 16)
            self.assertTrue(all(host.endswith('/32:3724') for host in first[len(service.TARGETS):]))
            self.assertEqual(entries.targets(None, 501, 5), first)
            self.assertEqual(observe.call_count, 1)
            self.assertEqual(entries.targets(None, 501, 10), first)
            self.assertEqual(entries.targets(None, 501, 1800), service.TARGETS)

    def test_discovery_accelerates_after_attribution_then_returns_to_idle(self):
        entries = service.GameServers()
        with mock.patch.object(service, 'extra_game_servers',
                               side_effect=[set(), {'8.8.8.8'}, set(), set(), set()]) as scan:
            entries.targets(None, 501, 0)
            self.assertFalse(entries.due(1, 1))
            self.assertFalse(entries.due(2, 2))
            for now in (3, 5, 7, 9):
                self.assertTrue(entries.due(now, 2))
                self.assertIn('8.8.8.8/32:3724', entries.targets(None, 501, now))
                self.assertFalse(entries.due(now + .25, 2))
            self.assertEqual(scan.call_count, 5)
            self.assertTrue(entries.due(11, 2))
            scan.side_effect = None
            scan.return_value = set()
            entries.targets(None, 501, 11)
            self.assertFalse(entries.due(18, 2))
            self.assertTrue(entries.due(19, 2))

    def test_refresh_failure_preserves_rules_and_backoff_even_on_new_flows(self):
        with tempfile.TemporaryDirectory() as folder, \
                mock.patch.object(service, 'RUNTIME', Path(folder)), \
                mock.patch.object(service, 'extra_game_servers', return_value={'8.8.8.8'}), \
                mock.patch.object(service, 'command', side_effect=[OSError(), None]) as command, \
                mock.patch.object(service.time, 'monotonic', side_effect=[1, 1, 2, 30, 31]):
            session = service.Session()
            session.bridge = mock.Mock()
            session.active = True
            session.installed_targets = service.TARGETS
            session.enable()
            session.enable(1)
            session.enable(2)
            self.assertEqual(command.call_count, 1)
            self.assertEqual(session.installed_targets, service.TARGETS)
            session.enable(2)
            self.assertEqual(command.call_count, 2)
            self.assertIn('8.8.8.8/32:3724', session.installed_targets)

    def test_live_tcp_counts_separate_sessions_exclude_pending_closed_and_unknown(self):
        flow = dict(active=True, pid=42, original='8.8.8.8:3724', relay=True,
                    bytes_sent=10, bytes_received=12)
        snapshot = dict(flows=[flow, dict(flow, original='24.105.52.5:3724'),
                               dict(flow, pid=43, bytes_sent=0), dict(flow, pid=43, relay=False),
                               dict(flow, bytes_received=0), dict(flow, active=False),
                               dict(flow, pid=0), dict(flow, original='8.8.8.8:443'),
                               dict(pid=42, active=True, original='8.8.8.8:3724')])
        self.assertEqual(service.game_tcp_metrics(snapshot), {
            '42': dict(relays=3, bidirectional=2, outside_bidirectional=1, direct=0),
            '43': dict(relays=1, bidirectional=0, outside_bidirectional=0, direct=1)})

    def test_refresh_changes_only_the_owned_anchor_on_a_new_destination(self):
        with tempfile.TemporaryDirectory() as folder, \
                mock.patch.object(service, 'RUNTIME', Path(folder)), \
                mock.patch.object(service, 'UID', 501), \
                mock.patch.object(service, 'extra_game_servers', return_value={'8.8.8.8'}), \
                mock.patch.object(service, 'command') as command, \
                mock.patch.object(service.time, 'monotonic', side_effect=[1, 2, 9]):
            session = service.Session()
            session.bridge = mock.Mock()
            session.active = True
            session.installed_targets = service.TARGETS
            session.enable()
            session.enable()
            session.enable()
            command.assert_called_once_with('/sbin/pfctl', '-a', service.ANCHOR, '-f', str(session.rules))
            self.assertIn('8.8.8.8/32 port 3724', session.rules.read_text())
            self.assertNotIn('proto udp', session.rules.read_text())
            session.close()
            self.assertFalse(session.servers.last_seen)
            self.assertFalse(session.rules.exists())


class Records(unittest.TestCase):
    def test_direct_fallback_and_missing_companion_are_not_ready(self):
        games = {'Forever': 47}
        active = {'Forever': object()}
        status = dict(stage='ready', message='Ready', relay_active=0, adapter_errors=2)
        self.assertEqual(agent.routing_status(status, games, {}, 0)[0], 'companion_pending')
        status.update(tcp_3724_by_pid={'47': {'direct': 1}})
        self.assertEqual(agent.routing_status(status, games, active, 0)[0], 'direct')
        status.update(relay_active=1)
        self.assertEqual(agent.routing_status(status, games, active, 600)[0], 'direct')
        status.update(tcp_3724_by_pid={'48': {'direct': 1}, '47': {'direct': 0}})
        self.assertEqual(agent.routing_status(status, games, active, 600)[0], 'ready')
        status.update(stage='waiting_client', message='Waiting')
        self.assertEqual(agent.routing_status(status, games, {}, 0), ('waiting_client', 'Waiting'))

    def test_live_bytes_exclude_closed_and_direct_flows(self):
        snapshot = dict(relay_bytes_received=4200, flows=[
            dict(active=False, relay=True, bytes_received=4200),
            dict(active=True, relay=False, bytes_received=200),
            dict(active=True, relay=True, bytes_received=0)])
        metrics = service.active_relay_metrics(snapshot)
        self.assertEqual(metrics, dict(relay_active=1, active_bytes_received=0))
        progress = agent.RelayProgress()
        self.assertEqual(progress.received(dict(metrics, bytes_received=4200)), 0)
        snapshot['flows'][2]['bytes_received'] = 42
        self.assertEqual(progress.received(service.active_relay_metrics(snapshot)), 42)

    def test_old_helper_waits_for_new_bytes_after_disconnect(self):
        progress = agent.RelayProgress()
        self.assertEqual(progress.received(dict(relay_active=1, bytes_received=1500)), 1500)
        self.assertEqual(progress.received(dict(relay_active=0, bytes_received=1500)), 0)
        self.assertEqual(progress.received(None), 0)
        self.assertEqual(progress.received(dict(relay_active=1, bytes_received=1500)), 0)
        self.assertEqual(progress.received(dict(relay_active=1, bytes_received=1503)), 3)
        self.assertEqual(progress.received(dict(relay_active=1, bytes_received=12)), 12)

    def test_launcher_read_lock_does_not_stop_status_publication(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(agent, 'STATE', Path(folder)):
            path = Path(folder) / 'launcher-status.json'
            previous = {'stage': 'ready', 'updated_at': 1}
            updated = {'stage': 'ready', 'updated_at': 2}
            c.publish(path, os.getuid(), previous)
            with path.open('rb') as reader:
                fcntl.flock(reader.fileno(), fcntl.LOCK_SH | fcntl.LOCK_NB)
                agent.publish_status(updated)
                self.assertEqual(c.read_private(path, os.getuid())[0], previous)
            agent.publish_status(updated)
            self.assertEqual(c.read_private(path, os.getuid())[0], updated)

    def test_private_control_is_bounded_and_epoch_scoped(self):
        epoch = secrets.token_hex(16)
        value = dict(version=1, epoch=epoch, run=True)
        self.assertTrue(c.valid_request(value, epoch))
        self.assertFalse(c.valid_request(value, 'another epoch'))
        self.assertFalse(c.valid_request(dict(value, command='arbitrary'), epoch))
        self.assertFalse(c.valid_request(dict(value, run=1), epoch))
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'control'
            c.publish(path, os.getuid(), dict(value, run=False))
            c.write_control(path, os.getuid(), value)
            self.assertEqual(c.read_private(path, os.getuid(), 512)[0], value)
            with self.assertRaises(ValueError):
                c.write_control(path, os.getuid(), dict(payload='x'*600))

    def test_links_and_public_records_are_refused(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'status'
            c.publish(path, os.getuid(), {'value': 1})
            link = Path(folder) / 'link'
            link.symlink_to(path)
            with self.assertRaises(OSError):
                c.read_private(link, os.getuid())
            link.unlink()
            os.link(path, link)
            with self.assertRaises(ValueError):
                c.read_private(path, os.getuid())
            link.unlink()
            path.chmod(0o644)
            with self.assertRaises(ValueError):
                c.read_private(path, os.getuid())

class Lifecycle(unittest.TestCase):
    def test_launcher_reopens_a_crashed_client_without_restarting_the_lease(self):
        with tempfile.TemporaryDirectory() as folder:
            state = Path(folder)
            report = state / 'prefix/drive_c/users/example/AppData/Local/ExitLag/crashpad/reports/new.dmp'
            report.parent.mkdir(parents=True)
            executable = state / 'prefix/drive_c/ExitLag/ExitLag.exe'
            now = [0]
            startup = agent.ClientStartup(state, clock=lambda: now[0])
            scans = [0]
            def scan(_):
                scans[0] += 1
                if scans[0] == 1:
                    return [1234]
                if scans[0] == 2:
                    report.write_bytes(b'MDMP' + bytes(28))
                    return []
                agent.STOPPING = True
                return [5678]
            def advance(_):
                now[0] += 4
            service_status = dict(stage='waiting_client', message='Waiting', updated_at=time.time())
            with mock.patch.object(agent, 'STATE', state), \
                    mock.patch.object(agent, 'STOPPING', False), \
                    mock.patch.object(sys, 'argv', ['auto_agent', '--parent', '9999']), \
                    mock.patch.object(agent, 'alive', return_value=True), \
                    mock.patch.object(agent.signal, 'signal'), \
                    mock.patch.object(agent, 'load_identities', return_value={}), \
                    mock.patch.object(agent, 'NativeIdentity'), \
                    mock.patch.object(agent, 'native_pids', return_value={}), \
                    mock.patch.object(agent, 'legacy_active', return_value=False), \
                    mock.patch.object(agent, 'read_private', return_value=(service_status, None)), \
                    mock.patch.object(agent, 'Lease') as lease, \
                    mock.patch.object(agent, 'ClientStartup', return_value=startup), \
                    mock.patch.object(agent, 'client_pids', side_effect=scan), \
                    mock.patch.object(agent, 'stop_clients'), \
                    mock.patch.object(agent, 'wait_for_client_runtime'), \
                    mock.patch.object(agent, 'start_client') as launch, \
                    mock.patch.object(agent, 'reset_client_runtime') as reset, \
                    mock.patch.object(agent.time, 'sleep', side_effect=advance), \
                    mock.patch('bridge_setup.core.find_client', return_value=executable):
                recovery = mock.Mock()
                recovery.attach_mock(launch, 'launch')
                recovery.attach_mock(reset, 'reset')
                agent.main()
            self.assertEqual(recovery.mock_calls, [
                mock.call.launch(executable, mock.ANY),
                mock.call.reset(mock.ANY),
                mock.call.launch(executable, mock.ANY, alternate_renderer=True),
            ])
            lease.assert_called_once_with(9999)
            lease.return_value.close.assert_called_once()
            self.assertEqual(json.loads((state / 'launcher-status.json').read_text())['client_pid'], 5678)

    def test_manual_dashboard_restart_rechecks_routing_and_waits_for_shutdown(self):
        for new_route in (False, True):
            with self.subTest(route_became_active=new_route), tempfile.TemporaryDirectory() as folder:
                state = Path(folder)
                exe = state / 'prefix/drive_c/ExitLag/ExitLag.exe'
                status = dict(stage='waiting_client', message='Waiting', requested=True,
                              updated_at=time.time(), routing=False, relay_active=0, shim_connected=False)
                calls = []
                def advance(_):
                    if not calls:
                        agent.request_restart(None, None)
                        if new_route:
                            status.update(stage='ready', routing=True, shim_connected=True)
                    else:
                        agent.STOPPING = True
                    calls.append('tick')
                with contextlib.ExitStack() as patches:
                    def patch(obj, attr, **kwargs):
                        return patches.enter_context(mock.patch.object(obj, attr, **kwargs))
                    patches.enter_context(mock.patch.multiple(agent, STATE=state, STOPPING=False,
                                                              RESTART_REQUESTED=False))
                    patches.enter_context(mock.patch.object(sys, 'argv', ['auto_agent', '--parent', '9999']))
                    patch(agent, 'alive', return_value=True)
                    patch(agent.signal, 'signal')
                    patch(agent, 'load_identities', return_value={})
                    patch(agent, 'NativeIdentity')
                    patch(agent, 'native_pids', return_value={})
                    patch(agent, 'legacy_active', return_value=False)
                    patch(agent, 'read_private', return_value=(status, None))
                    patch(agent, 'Lease')
                    patch(agent, 'client_pids', return_value=[1234])
                    stop = patch(agent, 'stop_clients')
                    wait = patch(agent, 'wait_for_client_runtime')
                    launch = patch(agent, 'start_client')
                    patch(agent.time, 'sleep', side_effect=advance)
                    patches.enter_context(mock.patch('bridge_setup.core.find_client', return_value=exe))
                    lifecycle = mock.Mock()
                    for name, method in [('stop', stop), ('wait', wait), ('launch', launch)]:
                        lifecycle.attach_mock(method, name)
                    agent.main()
                cycle = [mock.call.stop(exe), mock.call.wait(mock.ANY), mock.call.launch(exe, mock.ANY)]
                self.assertEqual(lifecycle.mock_calls, cycle * (1 if new_route else 2) + [mock.call.stop(exe)])

    def test_confirmed_startup_crashes_retry_with_a_limit(self):
        with tempfile.TemporaryDirectory() as folder:
            state = Path(folder)
            reports = state / 'prefix/drive_c/users/example/AppData/Local/ExitLag/crashpad/reports'
            reports.mkdir(parents=True)
            now = [0]
            startup = agent.ClientStartup(state, clock=lambda: now[0])
            for attempt in range(3):
                startup.launched()
                self.assertEqual(startup.observe([1234]), 'running')
                (reports / ('crash-%d.dmp' % attempt)).write_bytes(b'MDMP' + bytes(28))
                now[0] += 1
                self.assertEqual(startup.observe([]), 'starting')
                now[0] += 3
                self.assertEqual(startup.observe([]), 'retry' if attempt < 2 else 'failed')
            self.assertEqual(startup.retries, 2)

    def test_normal_quit_with_old_reports_does_not_restart(self):
        with tempfile.TemporaryDirectory() as folder:
            state = Path(folder)
            report = state / 'prefix/drive_c/users/example/AppData/Local/ExitLag/crashpad/reports/old.dmp'
            report.parent.mkdir(parents=True)
            report.write_bytes(b'MDMP' + bytes(28))
            now = [0]
            startup = agent.ClientStartup(state, clock=lambda: now[0])
            startup.launched()
            startup.observe([1234])
            now[0] = 4
            self.assertEqual(startup.observe([]), 'closed')
            self.assertEqual(startup.retries, 0)

    def test_missing_dashboard_is_a_startup_failure_instead_of_a_quit(self):
        with tempfile.TemporaryDirectory() as folder:
            now = [0]
            startup = agent.ClientStartup(Path(folder), clock=lambda: now[0])
            startup.launched()
            now[0] = 19
            self.assertEqual(startup.observe([]), 'starting')
            now[0] = 21
            self.assertEqual(startup.observe([]), 'failed')

    def test_crash_recovery_is_limited_to_initial_startup(self):
        with tempfile.TemporaryDirectory() as folder:
            state = Path(folder)
            now = [0]
            startup = agent.ClientStartup(state, clock=lambda: now[0])
            startup.launched()
            startup.observe([1234])
            report = state / 'prefix/drive_c/users/example/AppData/Local/ExitLag/crashpad/reports/late.dmp'
            report.parent.mkdir(parents=True)
            report.write_bytes(b'MDMP' + bytes(28))
            now[0] = 121
            self.assertEqual(startup.observe([]), 'failed')

    def test_crash_report_links_and_non_dump_files_are_ignored(self):
        with tempfile.TemporaryDirectory() as folder:
            state = Path(folder)
            reports = state / 'prefix/drive_c/users/example/AppData/Local/ExitLag/crashpad/reports'
            reports.mkdir(parents=True)
            outside = state / 'unrelated'
            outside.write_bytes(b'MDMP' + bytes(28))
            (reports / 'linked.dmp').symlink_to(outside)
            (reports / 'text.dmp').write_bytes(b'not a crash report' + bytes(32))
            self.assertEqual(agent.client_crash_reports(state), set())

    def test_runtime_initialization_finishes_before_dashboard_launch(self):
        executable = Path('/private/test/prefix/drive_c/ExitLag/ExitLag.exe')
        order = []
        with mock.patch('client_app.prepare_client_app', return_value=Path('/private/test/ExitLag.app')), \
                mock.patch('window_driver.install_window_driver', return_value='current'), \
                mock.patch.object(agent.subprocess, 'run', side_effect=lambda *args, **kwargs: order.append(('boot', args, kwargs))), \
                mock.patch.object(agent.subprocess, 'Popen', side_effect=lambda *args, **kwargs: order.append(('dashboard', args, kwargs))):
            agent.start_client(executable, None, alternate_renderer=True)
        self.assertEqual([item[0] for item in order], ['boot', 'dashboard'])
        self.assertEqual(order[0][1][0][1:], ['cmd.exe', '/d', '/c', 'exit', '0'])
        self.assertEqual(order[0][2]['env']['WINEPREFIX'], str(agent.STATE / 'prefix'))
        self.assertEqual(order[0][2]['env']['EXITLAG_NETD'], '127.0.0.1:51900')
        self.assertEqual(order[0][2]['env']['EXITLAG_NETD_TOKEN'],
                         'Z:/var/run/cheaux-exitlag-%s/session.token' % os.getuid())
        self.assertTrue(order[0][2]['check'])
        self.assertEqual(order[1][1][0][-2:], ['--bridge-launch', '--vulkan'])

    def test_dashboard_restart_requires_one_waiting_client_and_no_games(self):
        status = dict(stage='waiting_client', requested=True, routing=False, shim_connected=False,
                      relay_active=0)
        self.assertTrue(agent.can_restart_dashboard(status, [100], set(), {}))
        for update in (dict(requested=False), dict(stage='ready'), dict(routing=True),
                       dict(shim_connected=True), dict(relay_active=1)):
            self.assertFalse(agent.can_restart_dashboard(dict(status, **update), [100], set(), {}))
        for pids, games, companions in (([], set(), {}), ([100, 101], set(), {}),
                                        ([100], {'WoW'}, {}), ([100], set(), {'WoW': 1})):
            self.assertFalse(agent.can_restart_dashboard(status, pids, games, companions))

    def test_initial_wait_never_kills_wine(self):
        with mock.patch.object(agent.subprocess, 'run') as run:
            agent.wait_for_client_runtime(None)
        run.assert_called_once()
        self.assertEqual(run.call_args.args[0], [str(agent.STATE / 'runtime/bin/wineserver'), '-w'])
        self.assertEqual(run.call_args.kwargs['env']['WINEPREFIX'], str(agent.STATE / 'prefix'))
        self.assertTrue(run.call_args.kwargs['check'])

    def test_reset_waits_for_the_dedicated_wineserver(self):
        with mock.patch.object(agent.subprocess, 'run') as run:
            agent.reset_client_runtime(None)
        wineserver = str(agent.STATE / 'runtime/bin/wineserver')
        self.assertEqual([call.args[0] for call in run.call_args_list],
                         [[wineserver, '-k'], [wineserver, '-w']])
        for call in run.call_args_list:
            self.assertEqual(call.kwargs['env']['WINEPREFIX'], str(agent.STATE / 'prefix'))
        self.assertTrue(run.call_args.kwargs['check'])

    def test_failed_runtime_initialization_does_not_open_a_broken_login(self):
        with mock.patch('client_app.prepare_client_app', return_value=Path('/private/test/ExitLag.app')), \
                mock.patch('window_driver.install_window_driver', return_value='current'), \
                mock.patch.object(agent.subprocess, 'run', side_effect=agent.subprocess.TimeoutExpired('cmd.exe', 45)), \
                mock.patch.object(agent.subprocess, 'Popen') as launch:
            with self.assertRaises(agent.subprocess.TimeoutExpired):
                agent.start_client(Path('/private/test/ExitLag.exe'), None)
            launch.assert_not_called()

    def test_standard_game_paths_may_be_installed_after_the_bridge(self):
        with tempfile.TemporaryDirectory() as folder:
            mapping = Path(folder) / 'games.map'
            missing = Path(folder) / 'not-yet-installed' / 'WowClassic.exe'
            mapping.write_text(str(missing) + '\t' + r'C:\Games\WowClassic.exe' + '\n')
            self.assertEqual(load_identities(mapping), {str(missing.resolve()): r'C:\Games\WowClassic.exe'})

    def test_installation_user_is_derived_and_system_accounts_are_refused(self):
        service.configure_user(os.getuid())
        self.assertEqual(service.UID, os.getuid())
        self.assertEqual(service.USER_HOME, Path.home())
        self.assertEqual(service.RUNTIME.name, f'cheaux-exitlag-{os.getuid()}')
        for uid in (0, 499, -1, True, 2**31):
            with self.subTest(uid=uid), self.assertRaises(ValueError):
                service.configure_user(uid)

    def test_pf_changes_are_limited_to_the_fixed_anchor_and_scope(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(service, 'RUNTIME', Path(folder)), \
                mock.patch.object(service, 'extra_game_servers', return_value=set()):
            session = service.Session()
            session.bridge = mock.Mock()
            result = mock.Mock(stdout='Status: Enabled', stderr='')
            with mock.patch.object(service, 'command', return_value=result) as command, mock.patch.object(service, 'release_lease') as release:
                session.enable()
                rules = session.rules.read_text()
                self.assertIn(f'user {os.getuid()}', rules)
                self.assertIn('64.224.24.0/21 port 3724', rules)
                self.assertIn('24.105.0.0/18 port 3724', rules)
                self.assertNotIn('0.0.0.0/0', rules)
                session.disable()
                calls = [call.args for call in command.call_args_list]
                self.assertIn(('/sbin/pfctl', '-a', service.ANCHOR, '-F', 'all'), calls)
                self.assertFalse(any(args[:2] == ('/sbin/pfctl', '-f') for args in calls))
                release.assert_called_once()

    def test_both_game_configurations_are_kept_separate(self):
        identities = {'/games/_classic_era_/Game': r'C:\Game\WowClassic.exe', '/games/_forever_/Game': r'C:\Game\Wow.exe'}
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(service, 'RUNTIME', Path(folder)), mock.patch.object(service, 'load_identities', return_value=identities), mock.patch.object(service, 'Bridge') as bridge, mock.patch.object(service, 'write_token'), mock.patch.object(service.os, 'chown'):
            session = service.Session()
            session.start()
            adapter = bridge.call_args.kwargs['socket_adapter']
            self.assertEqual(adapter.path[identities['/games/_classic_era_/Game']][1], 51902)
            self.assertEqual(adapter.path[identities['/games/_forever_/Game']][1], 51903)
            self.assertNotEqual(*[str(path[0]) for path in adapter.path.values()])

class ReloadingFlows(unittest.TestCase):
    setUp = test_bridge.BridgeTests.setUp
    tearDown = test_bridge.BridgeTests.tearDown
    exchange = test_bridge.BridgeTests.exchange

    @contextlib.contextmanager
    def companion(self, pid, token, port=51902):
        # Keep the real configuration-port checks, but send test connections
        # to an ephemeral listener so a running game companion is untouched.
        server = AdapterServer(pid, token)
        connect = socket.create_connection
        def isolated(address, *args, **kwargs):
            if address == ('127.0.0.1', port):
                address = ('127.0.0.1', server.port)
            return connect(address, *args, **kwargs)
        try:
            with mock.patch('wine_socket.socket.create_connection', side_effect=isolated):
                yield server
        finally:
            server.close()

    def test_new_companion_is_loaded_after_game_restart(self):
        with tempfile.TemporaryDirectory() as folder:
            config = Path(folder) / 'companion.json'
            self.service.socket_adapter = ReloadingWineSocketAdapter(config, os.getuid(), [self.identity], wait=.5)
            self.shim = test_bridge.Shim(self.service, self.routed.endpoint)
            for pid in (4321, 5678):
                token = secrets.token_bytes(32)
                with self.companion(pid, token):
                    c.atomic_private(config, dict(version=1, pid=pid, port=51902, identity=self.identity, token=token.hex()))
                    self.assertEqual(self.exchange(), b'exitlag:hello')
                time.sleep(.3)
            self.assertEqual(self.service.snapshot()['redirected'], 2)

    def test_forever_uses_its_own_port_and_identity(self):
        forever = r'C:\Program Files (x86)\World of Warcraft\_forever_\Wow.exe'
        self.identity = forever
        self.service.owner_lookup = lambda endpoint: (9876, forever)
        with tempfile.TemporaryDirectory() as folder:
            config = Path(folder) / 'forever.json'
            token = secrets.token_bytes(32)
            with self.companion(9999, token, 51903):
                c.atomic_private(config, dict(version=1, pid=9999, port=51903, identity=forever, token=token.hex()))
                self.service.socket_adapter = ReloadingWineSocketAdapter({forever: (config, 51903)}, os.getuid(), [forever])
                self.shim = test_bridge.Shim(self.service, self.routed.endpoint, nested=True)
                self.assertEqual(self.exchange(), b'exitlag:hello')
                self.assertEqual(self.shim.resolved, [forever, ''])

    def test_missing_companion_falls_back_to_the_original_destination(self):
        self.service.socket_adapter = ReloadingWineSocketAdapter(Path('/nonexistent/config'), os.getuid(), [self.identity], wait=.1)
        self.shim = test_bridge.Shim(self.service, self.routed.endpoint)
        self.assertEqual(self.exchange(), b'origin:hello')
        self.assertEqual(self.service.snapshot()['adapter_errors'], 1)
        self.assertEqual(self.routed.peers, [])

    def test_first_flow_can_wait_for_companion_startup(self):
        with tempfile.TemporaryDirectory() as folder:
            config = Path(folder) / 'companion.json'
            token = secrets.token_bytes(32)
            with self.companion(4321, token):
                def later():
                    time.sleep(.15)
                    c.atomic_private(config, dict(version=1, pid=4321, port=51902, identity=self.identity, token=token.hex()))
                thread = threading.Thread(target=later)
                thread.start()
                self.service.socket_adapter = ReloadingWineSocketAdapter(config, os.getuid(), [self.identity], wait=.8)
                self.shim = test_bridge.Shim(self.service, self.routed.endpoint)
                self.assertEqual(self.exchange(), b'exitlag:hello')
                thread.join()

if __name__ == '__main__':
    unittest.main(verbosity=2)
