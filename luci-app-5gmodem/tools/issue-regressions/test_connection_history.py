"""Use the OpenWrt RAM history with synthetic clocks and local fixtures only."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

from test_runtime_audit import SHARE, function


class ConnectionHistory(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.ping = self.root / "ping"
        self.ping.mkdir()
        (self.root / "clock").write_text("900.00 0.00\n")
        (self.root / "netpri.sh").write_text('#!/bin/sh\necho "$@" >> "$RES/calls"\n')
        (self.root / "netpri.sh").chmod(0o700)
        helper = (SHARE / "check-history.sh").read_text()
        stats = (SHARE / "stats.sh").read_text()
        helper += "\n" + stats[stats.index("_link_history_json()"):stats.index("\n}", stats.index("_link_history_json()"))+2]
        self.program = helper.replace('/tmp/5gmodem', str(self.root)).replace('/proc/uptime', str(self.root / "clock"))
        self.program += r'''
DIR=$RES
awk() { busybox awk "$@"; }
_uci5g_dump() { cat "$RES/config"; }
uci5g_get() { printf '%s' "$ENABLED"; }
'''
        self.configure(['30', '60', 'click', '10', '30'])

    def configure(self, periods):
        lines = []
        for i, mode in enumerate(periods):
            key = '5gmodem.@pingwidget[' + str(i) + ']'
            lines += [key + '=pingwidget', key + f".host='test{i}.invalid'", key + f".mode='{mode}'"]
        (self.root / "config").write_text('\n'.join(lines)+'\n')

    def execute(self, script, **env):
        res = subprocess.run(['busybox', 'ash', '-c', self.program + '\n' + script],
                             text=True, capture_output=True, timeout=5,
                             env=dict(os.environ, RES=str(self.root), **env))
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertFalse(res.stderr, res.stderr)
        return res.stdout

    def test_schedule_bounded_and_manual_is_never_automatic(self):
        calls = self.root / "calls"
        (self.root / 'speedtest.json').write_text('{"running":1}\n')
        self.execute('pgrep() { return 0; }; _check_background')
        self.assertFalse(calls.exists())
        self.execute('pgrep() { return 1; }; _check_background')
        (self.root / 'speedtest.json').unlink()
        sides = calls.read_text().splitlines()
        self.assertEqual(len(sides), 3)
        self.assertTrue(all(c.endswith(' background') and 'test2' not in c for c in sides))
        (self.ping / 'test0.invalid.ui').write_text('870\n')
        (self.ping / 'test1.invalid.json').write_text('{"ok":1,"sample":850}\n')
        (self.ping / 'test3.invalid.json').write_text('{"ok":0,"sample":879}\n')
        calls.write_text('')
        self.execute('_check_background')
        self.assertEqual(calls.read_text(), 'ping test4.invalid background\n')
        (self.ping / 'test4.invalid.lock').mkdir()
        calls.write_text('')
        self.execute('_check_background')
        self.assertEqual(calls.read_text(), '')

    def test_only_saved_widgets_activate_checks(self):
        body = function('_sw_checks', 'sessionwatch.sh').replace('/etc/5gmodem/widget-layouts', '$RES/layouts')
        (self.root / 'check-history.sh').write_text('_check_background() { echo yes >> "$RES/jobs"; }\n')
        self.execute(body + r'''
standby_active() { [ "$STANDBY" = 1 ]; }
_SW_PING_WIDGET=1
_UCI5G_SNAP=$(cat "$RES/config")
printf '%s\n' '1:time=4' '0:auto' > "$RES/layouts"
_sw_checks
printf '%s\n' '4:traffic=4,timeline=16' >> "$RES/layouts"
STANDBY=1 _sw_checks
_SW_PING_WIDGET=0 _sw_checks
_sw_checks
wait
''')
        self.assertEqual((self.root / 'jobs').read_text(), 'yes\n')

    def test_snapshot_filters_old_unknown_and_disabled_hosts(self):
        self.execute(r'''
_check_record "$RES/ping" 300 test0.invalid '{"ok":1,"ms":100}'
_check_record "$RES/ping" 450 test0.invalid '{"ok":1,"ms":0,"via":"http"}'
_check_record "$RES/ping" 480 test1.invalid '{"ok":0,"via":"proxy"}'
_check_record "$RES/ping" 530 test2.invalid '{"ok":1,"ms":25}'
_check_record "$RES/ping" 550 test3.invalid '{"ok":0,"pending":1}'
_check_record "$RES/ping" 575 removed.invalid '{"ok":1,"ms":40}'
_check_record "$RES/ping" 580 test0.invalid '{"error":"busy"}'
''')
        data = json.loads('[' + self.execute('_check_history 900') + ']')
        self.assertEqual(data, [['test0.invalid', 450, 0], ['test1.invalid', 480, -1], ['test2.invalid', 530, 25]])
        self.assertEqual(self.execute('_check_history 900', ENABLED='0'), '')
        self.assertEqual(self.execute('_check_history 1200'), '')
        self.configure(['click'])
        self.assertEqual(json.loads('[' + self.execute('_check_history 900') + ']'), data[:1])

    def test_compaction_and_hidden_links(self):
        (self.ping / 'recent').write_text(''.join(f'{400+i} test0.invalid 15\n' for i in range(450)))
        self.execute('''_check_record "$RES/ping" 885 test0.invalid '{"ok":1,"ms":0}' ''')
        self.assertEqual(len((self.ping / 'recent').read_text().splitlines()),420)
        (self.root / 'links').write_text('500 900 wifi:up:active sim:up:idle\n750 950 wifi:down:idle sim:limited:backup\n')
        (self.root / 'links.last').write_text('890\n')
        links = json.loads(self.execute('_link_history_json', _ST_HIDDEN='wifi'))
        self.assertEqual(links, {'until': 890, 'events': [[500,900,'sim:up:idle'],[750,950,'sim:limited:backup']]})


if __name__ == '__main__':
    unittest.main()
