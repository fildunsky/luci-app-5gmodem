#!/usr/bin/env python3
# A field report: on a whitelist link where only a VPN core gets out, the in-app update hung at
# "unpacking": apk add fetched every package list over the default route first, and uclient-fetch
# never gave up on a connection that did not open. The file is now installed without the network
# when its dependencies are present; lists, when needed, go through the "Download through" device
# with a hard limit on the plain wget.
import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

from test_runtime_audit import SHARE, function, shell

SRC = (SHARE / 'update.sh').read_text()


def shim():
    return re.search(r"<<'SHIM'\n(.*?)\nSHIM\n", SRC, re.S).group(1)


class UpdateOffline(unittest.TestCase):
    def test_cold_tag_index_retries_only_the_package_list_error(self):
        body = re.search(r'apk_install\(\) \{(.*?)\n\t\t\}', SRC, re.S).group(0)
        with tempfile.TemporaryDirectory() as d:
            for error, retry in [('Not committing changes due to missing repository tags.', True),
                                 ('UNTRUSTED signature', False), ('No space left on device', False)]:
                stub = '''
F=app.apk
logger() { :; }
run_install() { echo "$ERROR"; return 1; }
apk_net() { echo "$*" > "$RETRY"; }
'''
                path = Path(d) / 'retry'
                path.unlink(missing_ok=True)
                result = shell(stub + body + '\napk_install', dict(os.environ, ERROR=error,
                    LOG=d+'/log', STEP=d+'/step', RETRY=str(path), MTK_FILE=''))
                self.assertEqual(result.returncode == 0, retry, result.stderr)
                self.assertEqual(path.exists(), retry)
                if retry:
                    self.assertEqual(path.read_text().strip(), 'add app.apk')

    def test_offline_install_first_then_lists(self):
        body = re.search(r'apk_install\(\) \{(.*?)\n\t\t\}', SRC, re.S).group(1)
        lines = [l.strip() for l in body.splitlines() if l.strip().startswith(('run_install', 'apk', 'echo deps'))]
        self.assertTrue(lines[0].startswith('run_install apk add --no-network'), lines)
        self.assertNotIn('--allow-untrusted', SRC)
        self.assertEqual(lines[1], 'echo deps > "$STEP"')
        self.assertTrue(all(l.startswith(('apk_net', 'echo')) for l in lines[1:]), lines)

    def test_signed_opkg_update_does_not_remove_the_installed_package_first(self):
        install = 'run_install opkg install "$@"'
        self.assertIn(install, SRC)
        self.assertNotIn('--force-reinstall', SRC)
        self.assertLess(SRC.index('ipk_manifest_verify ||'), SRC.index(install))
        self.assertLess(SRC.index('package_verify "$F" "$NAME" ||'), SRC.index(install))

    def test_apk_tracking_only_replaces_installed_packages_file_constraints(self):
        source = (SHARE / 'apk-track.sh').read_text()
        with tempfile.TemporaryDirectory() as directory:
            world = Path(directory) / 'world'
            calls = Path(directory) / 'calls'
            world.write_text('luci-app-5gmodem-lite><synthetic\nluci-app-5gmodem=1.0\n'
                             '5gmodem-mtk-at><synthetic\nunrelated><synthetic\n')
            stub = '''
apk() {
    if [ "$1" = info ]; then [ "$4" = luci-app-5gmodem-lite ]; return; fi
    printf '%s\\n' "$*" >> "$CALLS"
}
'''
            for args in ('after-install 1', 'luci-app-5gmodem luci-app-5gmodem-lite 5gmodem-mtk-at unrelated'):
                with self.subTest(args=args):
                    calls.unlink(missing_ok=True)
                    result = shell(stub + f'\nset -- {args}\n' + source.replace('/etc/apk/world', str(world)),
                                   {**os.environ, 'IPKG_INSTROOT': '', 'CALLS': str(calls)})
                    self.assertEqual((result.returncode, result.stdout, result.stderr), (0, '', ''))
                    self.assertEqual(calls.read_text(), 'add --no-network --wait 15 luci-app-5gmodem-lite\n')

    def test_install_priority_preserves_arguments_and_failure_with_or_without_nice(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            path = root / 'bin'
            path.mkdir()
            calls = root / 'calls'
            for program in ('apk', 'opkg'):
                manager = path / program
                manager.write_text('#!/bin/sh\nprintf "%s\\n" "$*" >> "$CALLS"\nexit 17\n')
                manager.chmod(0o755)
            nice = path / 'nice'
            nice.write_text('#!/bin/sh\nprintf "%s\\n" "$*" >> "$CALLS"\nshift 2\nexec "$@"\n')
            nice.chmod(0o755)
            for has_nice in (True, False):
                if not has_nice:
                    nice.unlink()
                for command in ('apk add --no-network', 'opkg install'):
                    with self.subTest(has_nice=has_nice, command=command):
                        calls.unlink(missing_ok=True)
                        source = function('run_install', 'update.sh')
                        result = shell(source + '\nPATH="$PROGRAMS"\nrun_install ' + command + ' "test package"',
                                       dict(os.environ, PROGRAMS=str(path), CALLS=str(calls)))
                        self.assertEqual(result.returncode, 17, result.stderr)
                        expected = [command.split(' ', 1)[1] + ' test package']
                        if has_nice:
                            expected.insert(0, '-n 5 ' + command + ' test package')
                        self.assertEqual(calls.read_text().splitlines(), expected)

    def run_shim(self, dev, curl_ok, out='-'):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            (d / 'bin').mkdir()
            (d / 'net' / 'tun0').mkdir(parents=True)
            (d / 'shim').write_text(shim().replace('/sys/class/net/', str(d / 'net') + '/'))
            (d / 'bin' / 'curl').write_text(
                '#!/bin/sh\necho "curl $*" >> "$LOGF"\n'
                + ('o=""; while [ $# -gt 0 ]; do [ "$1" = -o ] && o=$2; shift; done; echo BOUND > "$o"\n'
                   if curl_ok else 'exit 7\n'))
            (d / 'bin' / 'wget').write_text('#!/bin/sh\necho "wget $*" >> "$LOGF"\necho DIRECT\n')
            (d / 'bin' / 'logger').write_text('#!/bin/sh\n')
            for f in ('curl', 'wget', 'logger'):
                os.chmod(d / 'bin' / f, 0o755)
            env = dict(os.environ, PATH=f'{d / "bin"}:{os.environ["PATH"]}', LOGF=str(d / 'log'),
                       PM_FETCH_DEV=dev, PM_REAL_WGET=str(d / 'bin' / 'wget'), TMPDIR=str(d))
            r = subprocess.run(['sh', str(d / 'shim'), '-q', '-T', '60', 'https://x/packages.adb', '-O', out],
                               env=env, capture_output=True, text=True, timeout=30)
            return r.returncode, r.stdout, (d / 'log').read_text()

    def test_lists_go_through_the_picked_device(self):
        rc, out, log = self.run_shim('tun0', True)
        self.assertEqual((rc, out), (0, 'BOUND\n'))
        self.assertIn('--interface tun0', log)
        self.assertNotIn('wget', log)

    def test_falls_back_to_plain_wget(self):
        for dev, ok in (('tun0', False), ('', True), ('nosuch0', True)):
            rc, out, log = self.run_shim(dev, ok)
            self.assertEqual((rc, out), (0, 'DIRECT\n'), dev)
            self.assertIn('wget -q -T 60 -O - https://x/packages.adb', log)


if __name__ == '__main__':
    unittest.main()
