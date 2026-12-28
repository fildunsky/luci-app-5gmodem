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


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        from uplink_health import SilentRecovery
        self.policy = SilentRecovery()
        self.now = 100
        self.rx = 10
        self.status = 'down'
        def sample(*_):
            result = Future()
            result.set_result((self.status, 0, self.now))
            return result
        for obj, func in [('monotonic', lambda: self.now), ('rx_packets', lambda _: self.rx),
                          ('uplinks.pool.submit', sample)]:
            p = patch('uplink_health.' + obj, side_effect=func)
            p.start()
            self.addCleanup(p.stop)

    def check(self, at, backup=False):
        self.now = at
        return self.policy.check('wwan9', (4,), backup)

    def test_only_sustained_silence_retries(self):
        for backup in [False, True]:
            self.policy.__init__()
            for t in (100, 190, 195, 220, 225, 250):
                self.assertFalse(self.check(t, backup))
            self.assertTrue(self.check(255, backup))
            self.assertIn('silent ' + ('600' if backup else '300'), self.policy.snapshot())
            self.assertFalse(self.check(280, backup))

    def test_restricted_unknown_and_incoming_traffic(self):
        for status in ('limited', 'unknown', 'up'):
            self.status = status
            for t in range(self.now, self.now+500, 10):
                self.assertFalse(self.check(t))
        self.status = 'down'
        for t in range(self.now, self.now+500, 10):
            self.rx += 10
            self.assertFalse(self.check(t))

    def test_backoff_limit_and_sustained_recovery(self):
        self.assertEqual(sum(self.check(t) for t in range(100, 7000, 5)), 4)
        self.assertIn('exhausted', self.policy.snapshot())
        for t in range(7000, 7200, 5):
            self.rx += 1
            self.assertFalse(self.check(t))
        self.assertEqual(self.policy.attempts, 0)

    def test_overrun_delta_never_overrides_restricted_access(self):
        for status, total, expected in [('down', 5, 'overflow'), ('down', 4, 'silent'),
                                        ('down', 0, 'silent'), ('limited', 5, 'limited')]:
            self.status = status
            self.policy.__init__()
            with patch('uplink_health._counter', return_value=4) as counter:
                self.assertFalse(self.check(100))
                counter.return_value = total
                for t in (190, 195, 220, 225, 250):
                    self.assertFalse(self.check(t))
                self.assertEqual(self.check(255), status == 'down')
                self.assertIn(expected, self.policy.snapshot())

    def test_diagnostic_recovery_fields_are_whitelisted(self):
        from diagnostics import connection_info
        for line, valid in [('recovery wwan9 silent 270\n', True), ('recovery wwan9 personal 200\n', False)]:
            info = connection_info({}, {'direct': {'recovery': line}})
            self.assertEqual('recovery' in info, valid)
            self.assertNotIn('wwan9', str(info))
            if valid:
                self.assertEqual(info['retry_seconds'], 270)

    def test_fallback_bound_and_permission_errors_not_outages(self):
        from uplink_health import limited_probe
        with patch('uplink_health.socket.socket') as sock:
            conn = sock.return_value.__enter__.return_value
            self.assertEqual(limited_probe('wwan9')[0], 'limited')
            self.assertEqual(conn.setsockopt.call_args.args[2], b'wwan9\0')
            conn.setsockopt.side_effect = PermissionError
            self.assertEqual(limited_probe('wwan9')[0], 'unknown')


class HistoryTests(unittest.TestCase):
    def test_change_only_no_probes_hidden_replacement_and_gap(self):
        from uplink_health import LinkHistory
        history = LinkHistory()
        rows = [dict(iface='cell', has_route=True, visible=True, health='up', limited=True)]
        modems = [dict(connection={'interface': 'cell'}, id='first')]
        routes = {'wifi': (4, 10), 'cell': (4, 20)}
        with patch.object(history, 'routes', return_value=routes), patch('uplink_health.probe') as probe, \
                patch('uplink_health.monotonic', return_value=100) as now:
            history.sample(modems)
            history.observe(rows)
            history.sample(modems)
            now.return_value = 110
            history.sample(modems)
            self.assertEqual(len(history.events), 2)
            del routes['wifi']
            now.return_value = 115
            history.sample(modems)
            self.assertEqual(history.events[-1][2], 'cell:limited:backup wifi:gone:idle')
            modems[0]['id'] = 'second'
            now.return_value = 120
            history.sample(modems)
            self.assertEqual(history.events[-1][2], 'cell:unknown:backup wifi:gone:idle')
            now.return_value = 180
            history.selected('cell')
            history.sample(modems)
            self.assertEqual(history.events[-2], (120, 0, ''))
            self.assertEqual(history.events[-1][2], 'cell:unknown:selected')
            self.assertNotIn('cell', str(history.snapshot(['cell'])))
            for n in range(80):
                now.return_value += 1
                routes['wifi'] = (4, 10 if n % 2 else 30)
                history.sample(modems)
            self.assertEqual(len(history.events), 64)
            history.clear()
            self.assertFalse(history.events)
            probe.assert_not_called()

    def test_default_routes_skip_reject_and_pick_ipv6_without_ipv4(self):
        from uplink_health import LinkHistory
        data = ['Iface Destination Gateway Flags RefCnt Use Metric Mask\n'
                'eth0 00000000 00000000 0201 0 0 1 00000000\n',
                '0'*32 + ' 00 ' + '0'*32 + ' 00 ' + '0'*32 + ' 00000064 1 2 00000001 wwan0\n']
        with patch('uplink_health.Path.exists', return_value=True), \
                patch('uplink_health.Path.read_text', side_effect=data):
            self.assertEqual(LinkHistory.routes(), {'wwan0': (6, 100)})
