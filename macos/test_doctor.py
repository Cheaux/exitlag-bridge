"""Socket snapshots from fixtures, without PF access or game traffic."""
import json
import unittest
from unittest import mock

import doctor


class WoWReportTests(unittest.TestCase):
    def test_mixed_session_counts_only_established_proxy_pairs(self):
        tcp = ('n192.0.2.12:41400->1.1.1.17:3724\n'
               'n192.0.2.12:41401->1.1.1.18:3724\n'
               'n192.0.2.12:41402->1.1.1.19:443\n')
        table = ('tcp4 0 0 127.0.0.1.51901 192.0.2.12.41400 ESTABLISHED\n'
                 'tcp4 0 0 127.0.0.1.51901 192.0.2.13.41401 ESTABLISHED\n'
                 'tcp4 0 0 127.0.0.1.51901 192.0.2.12.41401 TIME_WAIT\n'
                 'tcp4 0 0 127.0.0.1.51900 192.0.2.12.41401 ESTABLISHED\n')
        result = doctor.wow_connections(tcp, '', table)
        self.assertEqual(result, dict(tcp_3724=2, tcp_3724_at_bridge=1,
                                      tcp_3724_without_bridge_pair=1, tcp_3724_outside_ranges=2,
                                      tcp_3724_outside_unpaired=1, connected_udp=0,
                                      connected_udp_29503=0, udp_29503_other_host=0))
        self.assertNotIn('192.0.2.', json.dumps(result))
        self.assertNotIn('1.1.1.', json.dumps(result))

    def test_bound_or_private_udp_is_not_a_connected_public_game_socket(self):
        udp = ('n*:61000\nn192.0.2.12:61001->127.0.0.1:51905\n'
               'n192.0.2.12:61002->10.0.0.0:53\n'
               'n[::1]:61002->[::1]:3144\nnmalformed->address\n'
               'n192.0.2.12:61003->8.8.8.8:29503\n')
        result = doctor.wow_connections('', udp, '')
        self.assertEqual(result['connected_udp'], 1)
        self.assertEqual(result['tcp_3724'], 0)
        self.assertIsNone(result['udp_29503_other_host'])
        self.assertNotIn('137.221.', json.dumps(result))

    def test_duplicate_local_tuple_cannot_double_count_one_helper_pair(self):
        tcp = ('n192.0.2.12:41400->1.1.1.17:3724\n'
               'n192.0.2.12:41400->1.1.1.18:3724\n')
        table = 'tcp4 0 0 127.0.0.1.51901 192.0.2.12.41400 ESTABLISHED\n'
        self.assertEqual(doctor.wow_connections(tcp, '', table)['tcp_3724_at_bridge'], 1)

    def test_separate_udp_port_and_reconnect_outside_both_base_ranges(self):
        tcp = ('n192.0.2.12:41400->64.224.25.1:3724\n'
               'n192.0.2.12:41401->24.105.52.5:3724\n'
               'n192.0.2.12:41402->1.1.1.18:3724\n')
        udp = ('n192.0.2.12:55555->8.8.8.8:29503\n'
               'n192.0.2.12:29503->1.1.1.1:53\n'
               'n192.0.2.12:55557->224.0.0.1:29503\n'
               'n192.0.2.12:0->8.8.4.4:29503\n'
               'n192.0.2.12:99999->1.1.1.1:29503\n')
        table = 'tcp4 0 0 127.0.0.1.51901 192.0.2.12.41400 ESTABLISHED\n'
        result = doctor.wow_connections(tcp, udp, table)
        self.assertEqual(result['tcp_3724_outside_ranges'], 1)
        self.assertEqual(result['tcp_3724_outside_unpaired'], 1)
        self.assertEqual(result['connected_udp'], 2)
        self.assertEqual(result['connected_udp_29503'], 1)
        self.assertEqual(result['udp_29503_other_host'], 1)
        same = udp.replace('8.8.8.8:29503', '1.1.1.18:29503')
        self.assertEqual(doctor.wow_connections(tcp, same, table)['udp_29503_other_host'], 0)
        table += 'tcp4 0 0 127.0.0.1.51901 192.0.2.12.41402 ESTABLISHED\n'
        self.assertEqual(doctor.wow_connections(tcp, udp, table)['tcp_3724_outside_unpaired'], 0)
        collision = tcp.replace('41402', '41400')
        self.assertIsNone(doctor.wow_connections(collision, udp, table)['tcp_3724_outside_unpaired'])

    def test_reporting_masks_private_fields_and_ignores_stale_helper(self):
        counts = dict(relays=1, bidirectional=1, outside_bidirectional=1, direct=0)
        status = dict(routing=True, shim_connected=True, updated_at=100, extra_tcp_servers=3,
                      relay_active=2, tcp_3724_by_pid={'12345': dict(counts, private='sensitive')})
        native = '/game/_forever_/WoW'
        with mock.patch.object(doctor.sys, 'platform', 'darwin'), \
                mock.patch.object(doctor.os, 'geteuid', return_value=501), \
                mock.patch.object(doctor.time, 'time', return_value=101), \
                mock.patch('auto_common.read_private', return_value=(status, 0)), \
                mock.patch('bridge.load_identities', return_value={native: 'Wow.exe'}), \
                mock.patch('bridge.NativeIdentity') as resolver, \
                mock.patch.object(doctor.subprocess, 'check_output', side_effect=['12345', ''] * 3), \
                mock.patch.object(doctor.subprocess, 'run', return_value=mock.Mock(returncode=0, stdout='')):
            resolver.return_value.path.return_value = native
            result = doctor.wow_report()
            self.assertEqual(result['extra_tcp_servers'], 3)
            self.assertEqual(result['games'][0]['bridge_tcp_3724'], counts)
            self.assertNotIn('12345', json.dumps(result))
            self.assertNotIn('sensitive', json.dumps(result))
            status['updated_at'] = 98
            stale = doctor.wow_report()
            self.assertIsNone(stale['extra_tcp_servers'])
            self.assertIsNone(stale['games'][0]['bridge_tcp_3724'])
            resolver.return_value.path.side_effect = [native, '/other']
            self.assertEqual(doctor.wow_report()['games'], [])

    def test_old_or_invalid_counters_are_unknown(self):
        self.assertIsNone(doctor.bridge_counts({}, 42))
        counts = dict(relays=1, bidirectional=1, outside_bidirectional=1, direct=0)
        for invalid in (None, [], dict(counts, direct=True), dict(counts, relays=0),
                        dict(counts, outside_bidirectional=2), dict(counts, relays=65)):
            self.assertIsNone(doctor.bridge_counts({'tcp_3724_by_pid': {'42': invalid}}, 42))

    def test_short_status_lock_gets_one_retry_and_no_stale_counts(self):
        status = dict(routing=True, shim_connected=True, updated_at=100, relay_active=2)
        with mock.patch.object(doctor.sys, 'platform', 'darwin'), \
                mock.patch.object(doctor.os, 'geteuid', return_value=501), \
                mock.patch.object(doctor.time, 'time', return_value=101), \
                mock.patch.object(doctor.time, 'sleep') as delay, \
                mock.patch('auto_common.read_private', side_effect=[
                    BlockingIOError, (status, 0), BlockingIOError, BlockingIOError, ValueError]) as read, \
                mock.patch('bridge.load_identities', return_value={}), \
                mock.patch('bridge.NativeIdentity'), \
                mock.patch.object(doctor.subprocess, 'check_output', return_value=''):
            self.assertEqual(doctor.wow_report()['bridge_relays_all_games'], 2)
            self.assertIsNone(doctor.wow_report()['bridge_relays_all_games'])
            self.assertIsNone(doctor.wow_report()['bridge_relays_all_games'])
            self.assertEqual(read.call_count, 5)
            self.assertEqual(delay.call_args_list, [mock.call(.01), mock.call(.01)])

    def test_summary_distinguishes_unknown_direct_and_pending(self):
        game = dict(game='Forever', bridge_tcp_3724=None, **doctor.wow_connections(
            'n192.0.2.12:41400->1.1.1.17:3724', 'n192.0.2.12:55555->8.8.8.8:29503', ''))
        report = dict(games=[game], extra_tcp_servers=1)
        line = doctor.wow_summary(report)
        for label in ('relay counts unavailable', '1 without a bridge match',
                      '1 outside initial ranges', '1 direct', '1 on a different host',
                      'Additional TCP servers'):
            self.assertIn(label, line)
        self.assertNotIn('1.1.1.17', line)
        self.assertNotIn('8.8.8.8', line)
        self.assertNotIn('relayed both ways', line)
        game.update(tcp_3724_at_bridge=1, tcp_3724_without_bridge_pair=0)
        game['bridge_tcp_3724'] = dict(relays=0, bidirectional=0, direct=1)
        self.assertIn('1 direct via fallback', doctor.wow_summary(report))
        game['bridge_tcp_3724'] = dict(relays=1, bidirectional=0, direct=0)
        self.assertIn('1 awaiting traffic', doctor.wow_summary(report))
        self.assertIn('Waiting for WoW', doctor.wow_summary(dict(games=[])))

    def test_reconnect_never_reports_old_relays_as_current_sockets(self):
        for sockets, relays in ((1, 2), (2, 1), (2, 3)):
            with self.subTest(sockets=sockets, relays=relays):
                counts = dict(relays=relays, bidirectional=relays, direct=0)
                game = dict(game='Forever', tcp_3724=sockets, tcp_3724_at_bridge=sockets,
                            bridge_tcp_3724=counts, tcp_3724_without_bridge_pair=0,
                            tcp_3724_outside_ranges=0, connected_udp_29503=0,
                            udp_29503_other_host=0)
                line = doctor.wow_summary(dict(games=[game]))
                self.assertIn('waiting for matching bridge counts', line)
                self.assertNotIn('relayed both ways', line)
                self.assertEqual(game['bridge_tcp_3724']['relays'], relays)

    def test_summary_watch_ignores_byte_updates_and_shows_reconnect(self):
        counts = dict(relays=2, bidirectional=2, direct=0)
        game = dict(game='Forever', bridge_tcp_3724=counts, tcp_3724=2, tcp_3724_at_bridge=2,
                    tcp_3724_without_bridge_pair=0, tcp_3724_outside_ranges=0,
                    connected_udp_29503=0, udp_29503_other_host=0)
        first = dict(games=[game])
        second = dict(games=[dict(game, tcp_3724_bytes=dict(sent=123, received=456))])
        with mock.patch.object(doctor, 'wow_report', side_effect=[
                first, second, dict(games=[]), KeyboardInterrupt]) as sample, \
                mock.patch.object(doctor.time, 'sleep'), \
                mock.patch.object(doctor.time, 'monotonic', side_effect=[0, 0, 4]), \
                mock.patch('builtins.print') as emit, self.assertRaises(KeyboardInterrupt):
            doctor.watch_wow(summary=True)
        sample.assert_called_with(measure_bytes=False)
        self.assertEqual(emit.call_count, 2)
        self.assertIn('2 relayed both ways', emit.call_args_list[0].args[0])
        self.assertIn('+4s  Waiting for WoW', emit.call_args_list[1].args[0])

    def test_traffic_totals_require_matching_protocol_and_complete_endpoint_pairs(self):
        sockets = ('n192.0.2.12:50001->1.1.1.1:29503\n'
                   'n192.0.2.12:50002->8.8.8.8:29503\n')
        sample = (',bytes_in,bytes_out,\nWoW.12345,999,999,\n'
                  'tcp4 192.0.2.12:50001<->1.1.1.1:29503,100,300,\n'
                  'udp4 192.0.2.12:50002<->8.8.4.4:29503,111,222,\n'
                  'udp4 192.0.2.12:50001<->1.1.1.1:29503,112,56,\n')
        row = 'udp4 192.0.2.12:50002<->8.8.8.8:29503,0,4,\n'
        self.assertEqual(doctor.transfer_counts(sockets, 'udp4', 29503, sample + row),
                         dict(received=112, sent=60))
        for invalid in ('', sample, sample + row * 2, sample + row.replace(',4,', ',4 KiB,'),
                        (sample + row).replace('bytes_in', 'unknown')):
            self.assertIsNone(doctor.transfer_counts(sockets, 'udp4', 29503, invalid))
        self.assertIsNone(doctor.transfer_counts('', 'tcp4', 3724, sample))

    def test_watch_only_prints_changes(self):
        initial = dict(games=[])
        changed = dict(games=[dict(connected_udp_29503=1)])
        with mock.patch.object(doctor, 'wow_report', side_effect=[initial, initial, changed, KeyboardInterrupt]), \
                mock.patch.object(doctor.time, 'sleep') as sleep, \
                mock.patch.object(doctor.time, 'monotonic', side_effect=[0, 0, 4]), \
                mock.patch('builtins.print') as emit, self.assertRaises(KeyboardInterrupt):
            doctor.watch_wow()
        self.assertEqual([json.loads(call.args[0]) for call in emit.call_args_list],
                         [dict(initial, elapsed_seconds=0), dict(changed, elapsed_seconds=4)])
        sleep.assert_called_with(2)

    def test_root_does_not_inspect_other_users(self):
        with mock.patch.object(doctor.os, 'geteuid', return_value=0), \
                mock.patch.object(doctor.subprocess, 'check_output') as command:
            self.assertIn('error', doctor.wow_report())
            command.assert_not_called()


if __name__ == '__main__':
    unittest.main()
