"""Characterize the proxy guard without touching routes, the modem or a proxy."""
import os
from pathlib import Path
import tempfile
import unittest

from test_runtime_audit import function, shell


class ProxyGuardTests(unittest.TestCase):
    def run_round(self, states, *, proxy="present", guard="1", result="0"):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for i, state in enumerate(states):
                (root / f'wan{i}').write_text(f'{state} 3 0 0 120\n')
            # Stop at the next independent guard. No real recovery actions.
            heal = function('heal', 'health.sh').split('\n\t_h_dmax=0')[0]
            self.assertIn('&& probe_proxy;', heal)
            body = '\n'.join(function(name, 'health.sh') for name in
                             ('probe_proxy', '_heal_cmd', '_watchdog_round'))
            source = body + '\n' + heal.replace('/tmp/5gmodem/health.fwguard', '$HDIR/.guard') + r'''
    echo continue
}
standby_active() { return 1; }
access_round() { :; }
round() { echo round; }
enforce() { echo routes; }
fg360_native() { return 1; }
uptime_s() { echo 2000; }
_ev() { echo suspended; }
net_proxy_port() { [ "$PROXY" = present ] && echo 1234; }
curl() {
    echo "$*" >> "$HDIR/.calls"
    return "$RC"
}
H_TGT='test.invalid 192.0.2.1 192.0.2.2'
H_HEAL=1
_watchdog_round heal
'''
            res = shell(source, dict(os.environ, HDIR=tmp, PROXY=proxy, H_PG=guard, RC=result))
            self.assertEqual((res.returncode, res.stderr), (0, ''))
            calls = root / '.calls'
            self.assertEqual(res.stdout.splitlines()[:2], ['round', 'routes'])
            return res.stdout.splitlines()[2:], calls.read_text().splitlines() if calls.exists() else []

    def test_only_when_no_live_uplink(self):
        for states, kwargs in [([], {}), (['up', 'down'], {}), (['down'], {'guard': '0'}),
                               (['down'], {'proxy': 'absent'})]:
            with self.subTest(states=states, options=kwargs):
                self.assertEqual(self.run_round(states, **kwargs), (['continue'], []))

    def test_transport_timeout_or_unreachable_proxy(self):
        for code in ('28', '7', '35'):
            outcome, calls = self.run_round(['down'], result=code)
            self.assertEqual(outcome, ['continue'])
            self.assertEqual(len(calls), 2)
            self.assertIn('https://192.0.2.2/', calls[1])

    def test_transport_success_suspends_only_healing(self):
        # curl currently returns 0 even for a delivered HTTP error response.
        outcome, calls = self.run_round(['down', 'down'])
        self.assertEqual(outcome, ['suspended'])
        self.assertEqual(len(calls), 1)
        self.assertIn('http://127.0.0.1:1234', calls[0])
        self.assertIn('https://192.0.2.1/', calls[0])
