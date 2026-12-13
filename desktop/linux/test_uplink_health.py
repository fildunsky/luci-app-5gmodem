from concurrent.futures import Future
from time import monotonic
from subprocess import CompletedProcess
import unittest
from unittest.mock import patch

from uplink_health import UplinkHealth, probe


class UplinkHealthTest(unittest.TestCase):
    def test_selects_an_interface_without_falling_back_to_another_route(self):
        with patch('uplink_health.run', return_value=CompletedProcess([], 0, 'reply time=19.4 ms')) as ping:
            self.assertEqual(probe('test0', (4,)), ('up', 19))
            args = ping.call_args.args[0]
            self.assertEqual(args[args.index('-I') + 1], 'test0')
        with patch('uplink_health.run', side_effect=FileNotFoundError), \
                patch('uplink_health.socket.socket') as sock:
            conn = sock.return_value.__enter__.return_value
            conn.setsockopt.side_effect = PermissionError
            self.assertEqual(probe('test0', (6,)), ('unknown', 0))
            conn.connect.assert_not_called()

    def test_nonblocking_results_no_hidden_probes_and_no_stale_success(self):
        health = UplinkHealth()
        self.addCleanup(health.pool.shutdown)
        rows = [dict(iface='test%d' % n, ip='', visible=n != 2, has_route=n != 3,
                     metrics={'4': 10}) for n in range(4)]
        requests = [Future(), Future(), Future()]
        with patch.object(health.pool, 'submit', side_effect=requests) as submit:
            health.decorate(rows)
            health.decorate(rows)
            self.assertEqual(submit.call_count, 2)
            self.assertEqual(rows[0]['health'], 'unknown')
            self.assertNotIn('health', rows[2])
            self.assertEqual(rows[3]['health'], 'down')
            requests[0].set_result(('up', 23, monotonic()))
            requests[1].set_result(('down', 0, monotonic()))
            health.decorate(rows)
            self.assertEqual((rows[0]['health'], rows[0]['hms']), ('up', 23))
            self.assertEqual(rows[1]['health'], 'down')
            rows[0]['ip'] = '192.0.2.1'
            health.decorate(rows)
            self.assertEqual(rows[0]['health'], 'unknown')
            self.assertEqual(submit.call_count, 3)
