"""Run the OpenWrt deletion worker with a fake modem and a real local flock."""
import fcntl
import json
import os
from pathlib import Path
import tempfile
import unittest

from test_runtime_audit import SHARE, function, shell


class SmsDeleteTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.lock = self.root / '5gmodem-at-fixture.lock'
        self.archive = self.root / 'archive'
        self.commands = self.root / 'commands'
        self.env = dict(os.environ, WORK=temp.name, DEL='3,2,1')
        text = (SHARE / 'smsbridge.sh').read_text()
        start = text.index('\n\tdelete-run)\n\t\t_dr_live')
        stop = text.index('\n\tsend)', start)
        self.worker = 'case delete-run in' + text[start:stop] + '\nesac'
        self.verify = text[text.index('if [ -n "$_DJ_VERIFY" ]; then', text.index('_dj_read() {')):text.index('[ "$BOX" = delete-run ] || [ -n "$_BG_SKIP" ]')]
        helpers = ['_dj_lock', '_dj_snapshot', '_dj_digest', '_dj_read', '_dj_ok', '_dj_fail', '_dj_write',
                   '_dj_archive_digest', '_arch_drop']
        self.prefix = '\n'.join(function(name, 'smsbridge.sh') for name in helpers) + '\n'
        self.prefix += function('at_lock', 'atlock.sh').replace('/var/lock', '"$WORK"') + '\n'
        self.prefix += function('at_unlock', 'atlock.sh') + r'''
AT_LOCK_FD=8; PORT=fixture; STORE=ME; _TGT_PATH=fixture; ARCH_BASE=100000
_DJ_FILE="$WORK/status"; _DJ_DONE=0; _DJ_TOTAL=3; _DJ_VERIFY=1
_via_mm() { return 1; }
mm_assembling() { return 1; }
at_long_busy() { [ "$LONG" = 1 ]; }
_arch_on() { return 1; }
_arch_ready() { :; }
_arch_lock() { :; }
_arch_unlock() { :; }
_arch_file() { echo "$WORK/archive"; }
_sms_tdtech() { return 1; }
_store_pick() { :; }
_live_drop() { :; }
_smstool() { echo tool; }
utf8_fix() { cat; }
_sms_run() {
    echo "$*" >> "$WORK/commands"
    case "$*" in
        *recv) printf '{"msg":[{"index":3,"content":"%s"},{"index":2},{"index":1}]}' "${BODY:-fixture}" ;;
        *delete*) [ "$TIMEOUT" != 1 ] || return 124
            echo "Deleted message $6" ;;
    esac
}
jsonfilter() { cat >/dev/null; }
'''

    def run_script(self, body, **kwargs):
        result = shell(self.prefix + body, dict(self.env, **kwargs))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, '')
        return result.stdout

    def snapshot(self):
        return json.loads(self.run_script(self.verify))['snapshot']

    def status(self, snapshot, **kwargs):
        self.run_script(self.worker, _DJ_SNAPSHOT=snapshot, **kwargs)
        return json.loads((self.root / 'status').read_text())

    def test_dialer_can_take_lock_between_batches_and_blocks_the_next_read_and_write(self):
        token = self.snapshot()
        self.assertEqual(self.status(token)['ok'], [3, 2, 1])
        with self.lock.open('w') as stream:
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
            previous = self.commands.read_text()
            self.assertEqual(json.loads(self.run_script(self.verify))['error'], 'busy')
            self.assertEqual(self.status(token)['fail'][0]['why'], 'busy')
            self.assertEqual(self.commands.read_text(), previous)
        self.assertEqual(self.status(token, LONG='1')['ok'], [])
        self.assertEqual(self.snapshot(), token)

    def test_slot_replaced_after_check_or_no_snapshot(self):
        for token in [self.snapshot(), '']:
            self.assertEqual(self.status(token, BODY='replacement')['fail'][0]['why'], 'changed')
        self.assertNotIn('delete', self.commands.read_text())

    def test_hilink_rechecks_the_panel_before_sending_slot_numbers(self):
        source = (SHARE / 'smsbridge.sh').read_text()
        start = source.index('if [ -n "$_openstick_sms" ] || hl_sms_web')
        end = source.index('# Override a stale global port', start)
        branch = 'RES="$WORK"; _openstick_sms=1; _DJ_VERIFY=1\n' + source[start:end]
        panel = self.root / 'hilink.sh'
        panel.write_text(r'''#!/bin/sh
if [ "$1" = smsread ]; then
    printf '{"msg":[{"index":3,"content":"%s"}]}' "${BODY:-fixture}"
else
    echo "$*" >> "$WORK/commands"
    echo '{"success":true}'
fi
''')
        panel.chmod(0o755)
        data = json.loads(self.run_script(branch, BOX='recv'))
        for body in ('other', 'fixture'):
            self.run_script(branch, BOX='delete-run', DEL='3', BODY=body, _DJ_SNAPSHOT=data['snapshot'])
            status = json.loads((self.root / 'status').read_text())
            if body == 'other':
                self.assertEqual(status['fail'][0]['why'], 'changed')
                self.assertFalse(self.commands.exists())
            else:
                self.assertEqual(status['ok'], [3])
                self.assertEqual(self.commands.read_text().splitlines(), ['smsdel 3 fixture'])

    def test_timeout_stops_remaining_commands(self):
        self.assertEqual(self.status(self.snapshot(), TIMEOUT='1')['ok'], [])
        self.assertEqual(self.commands.read_text().count('delete'), 1)

    def test_archive_reuse_and_precise_removal(self):
        self.archive.write_text('@100001|a\n first\n@100002|b\n second\n')
        token = 'live.' + self.run_script('_dj_archive_digest').strip()
        self.archive.write_text('@100001|a\n first\n@100002|c\n replacement\n')
        self.assertEqual(self.status(token, DEL='100002')['ok'], [])
        self.assertIn('replacement', self.archive.read_text())
        token = 'live.' + self.run_script('_dj_archive_digest').strip()
        self.assertEqual(self.status(token, DEL='100001')['ok'], [100001])
        self.assertEqual(self.archive.read_text(), '@100002|c\n replacement\n')
        self.assertFalse(self.commands.exists())


if __name__ == '__main__':
    unittest.main()
