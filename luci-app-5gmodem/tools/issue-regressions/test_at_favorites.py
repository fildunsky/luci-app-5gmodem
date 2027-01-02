"""Simulate installation over an existing user file with BusyBox ash."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from test_runtime_audit import ROOT, shell


class AtFavorites(unittest.TestCase):
    def test_full_and_lite_do_not_replace_the_runtime_file(self):
        path = '/etc/5gmodem/modem/at-favorites.json'
        root = ROOT / 'root'
        setup = '57-5gmodem-at-favorites.sh'
        make = (ROOT / 'Makefile').read_text()
        self.assertIn('sh /etc/uci-defaults/' + setup, make)
        self.assertIn('Package/luci-app-5gmodem-lite/postinst = $(Package/luci-app-5gmodem/postinst)', make)
        self.assertFalse((root / path.lstrip('/')).exists())
        self.assertIn(path, (root / 'lib/upgrade/keep.d/5gmodem-favorites').read_text().splitlines())
        acl = json.loads((root / 'usr/share/rpcd/acl.d/luci-app-5gmodem.json').read_text())
        self.assertEqual(acl['luci-app-5gmodem']['read']['file'][path], ['read'])
        self.assertNotIn(path, acl['luci-app-5gmodem']['write']['file'])
        with tempfile.TemporaryDirectory() as tmp:
            init = (root / 'etc/uci-defaults' / setup).read_text().replace('/etc/', tmp + '/etc/')
            target = Path(tmp + path)
            self.assertEqual(shell(init).returncode, 0)
            self.assertEqual(target.stat().st_mode & 0o777, 0o600)
            self.assertEqual(json.loads(target.read_text()), {})
            content = '{"fixture":[{"type":"cmd","name":"Signal","code":"AT+CSQ"}]}'
            target.write_text(content)
            for _ in range(2):
                self.assertEqual(shell(init).returncode, 0)
                self.assertEqual(target.read_text(), content)

    @unittest.skipUnless(shutil.which('ucode'), 'requires ucode with fs')
    def test_locked_edits_across_processes(self):
        source = ROOT / 'root/usr/share/5gmodem'
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            target = folder / 'at-favorites.json'
            target.write_text('{}')
            helper = folder / 'at-favorites.uc'
            helper.write_text((source / helper.name).read_text().replace('/etc/5gmodem/modem/', tmp + '/')
                              .replace('/var/run/', tmp + '/'))
            script = folder / 'setopt.sh'
            script.write_text((source / script.name).read_text().replace('/usr/share/5gmodem/', tmp + '/'))

            def put(i, action='put', previous=None, name='Signal', fail=False):
                key = f'5gmodem:at:favorites:["test","model{i % 2}"]'
                row = dict(type='cmd', name=name, code=f'AT+TEST={i}')
                edit = dict(key=key, action=action, items=[row], previous=previous)
                result = subprocess.run(['busybox', 'ash', script, 'favorites'], text=True, timeout=5,
                                        capture_output=True, env=dict(os.environ, TG_AT_FAVORITES=json.dumps(edit)))
                if fail:
                    self.assertNotEqual(result.returncode, 0)
                    return
                self.assertEqual(result.returncode, 0, result.stderr)
                return json.loads(result.stdout)['rows']

            with ThreadPoolExecutor(max_workers=8) as pool:
                list(pool.map(put, range(16)))
            groups = json.loads(target.read_text())
            self.assertEqual(len(groups), 2)
            for n in range(2):
                self.assertCountEqual([row['code'] for row in groups[f'5gmodem:at:favorites:["test","model{n}"]']],
                                      [f'AT+TEST={i}' for i in range(n, 16, 2)])
            self.assertEqual(target.stat().st_mode & 0o777, 0o600)
            self.assertEqual(put(0, previous='Signal', name='Сигнал')[0]['name'], 'Сигнал')
            self.assertEqual(len(put(0, 'import')), 8)
            before = target.read_bytes()
            put(0, 'remove', 'Signal', fail=True)
            put(20, name='x' * 32768, fail=True)
            self.assertEqual(target.read_bytes(), before)
            self.assertEqual(len(put(0, 'remove', 'Сигнал')), 7)
            target.write_text('broken')
            put(1, fail=True)
            self.assertEqual(target.read_text(), 'broken')
