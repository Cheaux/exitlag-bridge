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
                                      tcp_3724_without_bridge_pair=1, connected_udp=0))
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
        self.assertNotIn('137.221.', json.dumps(result))

    def test_duplicate_local_tuple_cannot_double_count_one_helper_pair(self):
        tcp = ('n192.0.2.12:41400->1.1.1.17:3724\n'
               'n192.0.2.12:41400->1.1.1.18:3724\n')
        table = 'tcp4 0 0 127.0.0.1.51901 192.0.2.12.41400 ESTABLISHED\n'
        self.assertEqual(doctor.wow_connections(tcp, '', table)['tcp_3724_at_bridge'], 1)

    def test_root_does_not_inspect_other_users(self):
        with mock.patch.object(doctor.os, 'geteuid', return_value=0), \
                mock.patch.object(doctor.subprocess, 'check_output') as command:
            self.assertIn('error', doctor.wow_report())
            command.assert_not_called()


if __name__ == '__main__':
    unittest.main()
