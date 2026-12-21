"""Exercise the shell cache on synthetic inboxes. No modem or AT port."""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor

from test_runtime_audit import SHARE, function, shell
from test_sms_parts import JSONFILTER


class SmsCache(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.env = dict(os.environ, D=tmp.name, PATH=tmp.name + ':' + os.environ['PATH'])
        self.tool('jsonfilter', JSONFILTER.replace('/usr/bin/env python3', sys.executable))
        self.tool('smsbridge.sh', '#!/bin/sh\ncat "$D/inbox"\n')
        self.db = self.root / 'archive.db'
        self.db.write_text('one')
        self.render = self.root / 'renders'
        self.render.touch()

    def tool(self, name, text):
        path = self.root / name
        path.write_text(text)
        path.chmod(0o700)

    def invoke(self, script, **env):
        result = shell(script.replace('/tmp/5gmodem', '$D'), dict(self.env, **env))
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout

    def view(self, mode='recv', **env):
        src = '\n'.join(function(n, 'smsbridge.sh') for n in (
            '_arch_view', '_arch_view_key', '_arch_render', '_kb_unseen_ul',
            '_list_file', '_tg_file', '_seen_file', '_tg_migrate'))
        return json.loads(self.invoke(src + r'''
SEEN_DIR=$D TG_MIG=$D/migrated _TGT_PATH=test
_arch_file() { echo "$D/archive.db"; }
_arch_ready() { :; }
_LIVE_CARD=$SIM
_arch_json() {
    echo recv >> "$D/renders"
    printf '{"msg":["%s","%s"]}\n' "$(cat "$D/archive.db")" "$_LIVE_MAP"
    _LIVE_MAP=""
    if [ -f "$D/change" ]; then echo two > "$D/archive.db"; rm "$D/change"; fi
    return 0
}
_kb_feed_arch() { echo unseen >> "$D/renders"; }
_kb_build() { :; }
_kb_unseen() {
    if [ -f "$1" ]; then first=0; else first=1; fi
    printf '{"first":%s,"sms":["%s"]}\n' "$first" "$(cat "$1" 2>/dev/null)"
}
_kb_unseen_multi() { printf '{"sms":["%s"]}\n' "$1"; }
_arch_view
''', BOX=mode, **env))

    def test_hot_view_and_invalidations(self):
        for _ in range(3):
            self.assertEqual(self.view()['msg'][0], 'one')
        self.assertEqual(self.render.read_text().count('recv'), 1)
        self.db.write_text('new')
        self.assertEqual(self.view()['msg'][0], 'new')
        self.assertEqual(self.view(_LIVE_MAP='index2')['msg'][1], 'index2')
        self.view(_LIVE_MAP='index2', SIM='other')
        self.view(_LIVE_MAP='index2', SIM='other', STORE='ME')
        self.assertEqual(self.render.read_text().count('recv'), 5)
        self.assertEqual((self.root / 'recvj_archive.db').stat().st_mode & 0o777, 0o600)

    def test_seen_lists_and_first_flag(self):
        for _ in range(2):
            self.assertEqual(self.view('unseen', UL='seen')['first'], 1)
        seen = self.root / 'sms_seen.test'
        seen.touch()
        self.assertEqual(self.view('unseen', UL='seen')['first'], 0)
        seen.write_text('key')
        self.assertEqual(self.view('unseen', UL='tg')['sms'], ['key'])
        for _ in range(2):
            self.view('unseen', UL='tg,hook')
        (self.root / 'sms_hook.test').write_text('key')
        self.view('unseen', UL='tg,hook')
        self.assertEqual(self.render.read_text().count('unseen'), 5)

    def test_concurrent_views_do_not_mix_slots(self):
        maps = ['slot1', 'slot2'] * 6
        with ThreadPoolExecutor(4) as pool:
            self.assertEqual(list(pool.map(lambda m: self.view(_LIVE_MAP=m)['msg'][1], maps)), maps)

    def test_archive_changes_during_render(self):
        (self.root / 'change').touch()
        self.assertEqual(self.view()['msg'][0], 'two')
        self.assertEqual(self.view()['msg'][0], 'two')
        self.db.write_text('one')
        self.assertEqual(self.view()['msg'][0], 'one')

    def command(self, **env):
        src = '\n'.join(function(n, 'smscmd.sh') for n in ('_o_nltrim', '_cmd_signature', '_one'))
        run = (SHARE / 'smscmd.sh').read_text().split('\nrun)\n')[1].split('\n	_paths=')[0]
        return self.invoke(src + r'''
RES=$D CMD_EN=1 CMD_SECRET="" STORE=SM DONE_MAX=${LIMIT:-300}
_cfg() { :; }
uci() { :; }
_log() { :; }
sync() { :; }
sms_cmd_done_file() { echo "$D/done$SIM"; }
sms_cmd_key() { echo check >> "$D/parsed"; echo "$3"; }
_fresh_cmd() { return 0; }
_find_cmd() { echo recognized; }
_allowed() { :; }
_cool_ok() { :; }
_cool_mark() { :; }
_run_cmd() { grep -qxF "$4" "$_o_df" || exit 5; echo "$4" >> "$D/calls"; }
''' + run + '\n_one test\n', **env)

    def inbox(self, *messages):
        (self.root / 'inbox').write_text(json.dumps({'msg': [
            dict(index=i, sender='fixture', timestamp='2000-01-01 00:00', content=m)
            for i, m in enumerate(messages)]}))

    def test_done_list_is_authoritative_across_sim_and_slot_reuse(self):
        self.inbox('historical')
        self.command()
        calls = self.root / 'calls'
        self.assertFalse(calls.exists())
        parsed = self.root / 'parsed'
        parsed.write_text('')
        self.command()
        self.assertEqual(parsed.read_text(), '')
        self.inbox('historical', 'fresh')
        with ThreadPoolExecutor(3) as pool:
            list(pool.map(lambda _: self.command(), range(3)))
        self.command()
        self.assertEqual(calls.read_text(), 'fresh\n')
        (self.root / 'smscmd_m_test').unlink()
        self.command()
        self.command(SIM='second')
        self.assertTrue((self.root / 'donesecond').exists())
        self.inbox('replacement')
        self.command()
        self.command()
        self.assertEqual(calls.read_text(), 'fresh\nreplacement\n')
        (self.root / 'done').unlink()
        self.command()
        self.assertTrue((self.root / 'done').exists())
        self.assertEqual(calls.read_text(), 'fresh\nreplacement\n')

    def test_trim_preserves_old_commands_still_present(self):
        (self.root / 'done').write_text('kept\nremoved\n')
        self.inbox('kept', 'new')
        self.command(LIMIT='2')
        self.inbox('kept', 'later')
        self.command(LIMIT='2')
        self.assertEqual((self.root / 'calls').read_text(), 'new\nlater\n')
        self.assertEqual((self.root / 'done').read_text(), 'kept\nlater\n')
