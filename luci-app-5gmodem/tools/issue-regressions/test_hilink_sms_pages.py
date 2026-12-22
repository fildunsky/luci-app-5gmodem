import json
import os
import re
import unittest

from test_runtime_audit import SHARE, function, shell


PANEL = r'''
api_get() {
    case "$MODE" in unknown|advertised) return ;; esac
    echo "<LocalInbox>$COUNT</LocalInbox><LocalOutbox>3</LocalOutbox><LocalMax>500</LocalMax>"
}
api_post() {
    page=$(echo "$2" | xval PageIndex)
    limit=$COUNT
    case "$2" in *'<BoxType>2<'*) limit=3 ;; esac
    start=$(((page-1)*SIZE))
    if [ "$page" -eq 2 ]; then
        case "$MODE" in
            busy) echo '<error><code>busy</code></error>'; return 1 ;;
            empty) echo '<response></response>'; return ;;
            overlap) start=$((start-1)) ;;
            repeat) start=0 ;;
            broken) echo '<response><Message>'; return ;;
        esac
    fi
    echo '<response>'
    [ "$MODE" != advertised ] || echo "<Count>$COUNT</Count>"
    echo '<Messages>'
    i=$start
    while [ "$i" -lt "$limit" ] && [ "$i" -lt "$((start+SIZE))" ]; do
        i=$((i+1))
        echo "<Message><Index>$i</Index><Phone>000$((i/10))</Phone><Content>Test &amp; $i</Content></Message>"
    done
    echo '</Messages></response>'
}
sms_list "$BOX" test
'''


class HuaweiPages(unittest.TestCase):
    def read(self, total=123, size=50, mode='', box='in'):
        src = '\n'.join(function(name, 'hilink.sh') for name in ('_huawei_sms_pages', 'sms_list'))
        xval = re.search(r'^xval\(\) \{.*?^\}', (SHARE/'hilink.sh').read_text(), re.M | re.S)[0]
        proc = shell(xval + '\n' + src + PANEL,
                     dict(os.environ, COUNT=str(total), SIZE=str(size), MODE=mode, BOX=box))
        self.assertEqual(proc.stderr, '')
        return json.loads(proc.stdout)

    def test_all_senders_including_last_short_page(self):
        for total, size in [(370, 50), (100, 20), (0, 50)]:
            rows = self.read(total, size)['msg']
            self.assertEqual([r['index'] for r in rows], list(range(1, total+1)))
            if rows:
                self.assertEqual(rows[-1]['content'], f'Test & {total}')
                self.assertGreater(len({r['sender'] for r in rows}), 4)

    def test_folder_count_and_missing_count(self):
        self.assertEqual(len(self.read(box='out')['msg']), 3)
        self.assertEqual(len(self.read(mode='unknown')['msg']), 123)
        self.assertEqual(len(self.read(size=20, mode='advertised')['msg']), 123)

    def test_incomplete_or_unstable_page_is_not_a_snapshot(self):
        for mode in ('overlap', 'repeat', 'busy', 'broken', 'empty'):
            result = self.read(mode=mode)
            self.assertIn('error', result, mode)
            self.assertNotIn('msg', result)

    def test_only_local_lock_failure_is_known_unsent(self):
        import tempfile
        src = (SHARE/'hilink.sh').read_text()
        with tempfile.TemporaryDirectory() as folder:
            program = src[src.index('api_post() ('):src.index('jsafe() {')]
            program += function('sms_delete', 'hilink.sh') + r'''
_addr_for() { echo example; }
_netdev_for() { echo fixture; }
_sess_file() { echo "$WORK/file"; }
flock() { [ "$MODE" != lock ]; }
_sess_new() { echo mock; }
_hl_post_once() { echo call >&2; echo '<error><code>busy</code></error>'; }
sms_delete 1 test
'''
            refused = shell(program, dict(os.environ, WORK=folder, MODE='remote'))
            self.assertEqual(refused.stderr, 'call\n')
            self.assertEqual(json.loads(refused.stdout), {'success': False, 'code': 'busy'})
            locked = shell(program, dict(os.environ, WORK=folder, MODE='lock'))
            self.assertEqual(locked.stderr, '')
            self.assertEqual(json.loads(locked.stdout), {'success': False, 'unsent': True})
