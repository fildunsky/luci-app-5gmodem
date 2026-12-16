"""Run the README commands and generated installer in an isolated BusyBox shell."""
import hashlib
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[2]
GENERATOR = ROOT / '.github/scripts/build-installer.py'
KEYS = ROOT / 'luci-app-5gmodem/root/usr/share/5gmodem/keys'
FEED = 'https://fildunsky.github.io/luci-app-5gmodem'
FULL = 'luci-app-5gmodem'
LITE = FULL + '-lite'
BUSYBOX = shutil.which('busybox')


class Installer(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.script = subprocess.check_output([sys.executable, GENERATOR]).decode()

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.etc = self.root / 'etc'
        self.etc.mkdir()
        self.bin = self.root / 'bin'
        self.bin.mkdir()
        self.work = self.root / 'tmp'
        self.work.mkdir()
        self.env = dict(PATH=str(self.bin), TMPDIR=str(self.work), LOG=str(self.root / 'actions'))
        for tool in 'awk cat chmod cmp cp grep mkdir mktemp mv rm sha256sum zcat'.split():
            (self.bin / tool).symlink_to(BUSYBOX)
        self.stub('id', 'echo 0')

    def stub(self, name, body):
        file = self.bin / name
        file.write_text('#!/bin/sh\nset -eu\n' + body + '\n')
        file.chmod(0o755)

    def setup_router(self, manager, installed='', signature='option check_signature\n'):
        version = {'apk': '25.12.6', 'opkg': '24.10.5'}[manager]
        (self.etc / 'openwrt_release').write_text(f"DISTRIB_ID='OpenWrt'\nDISTRIB_RELEASE='{version}'\n")
        if manager == 'opkg':
            (self.etc / 'opkg.conf').write_text(f'dest root /\nlists_dir ext {self.root}\n' + signature)
            self.stub('usign', 'case "$1" in -F) echo 6520e0d695a18964 ;; -V) [ ! -f badsig ] ;; esac')
            self.stub('opkg-key', 'exit 1')
        self.env['INSTALLED'] = installed
        self.stub(manager, r'''
case "$*" in
    "info --no-network"|"list-installed") echo "$INSTALLED"; exit 0 ;;
    policy*) if [ ! -f missing ]; then echo "    https://fildunsky.github.io/luci-app-5gmodem/apk/packages.adb"; fi; exit 0 ;;
    "-f "*) cp "$2" "$LOG.config"; shift 2 ;;
esac
echo "$*" >> "$LOG"
if [ "$1" = update ] && [ -f fail ]; then exit 1; fi
if [ "$1" = update ] && [ ! -f missing ]; then
    printf 'Package: luci-app-5gmodem\nPackage: luci-app-5gmodem-lite\n' > 5gmodem
    echo synthetic > 5gmodem.sig
fi
''')

    def run_ash(self, script, *args, success=True):
        # Some BusyBox builds prefer compiled-in applets over PATH.
        script = ''.join(f'{name}() {{ "{self.bin}/{name}" "$@"; }}\n'
                         for name in ('id', 'wget', 'sh')) + script
        result = subprocess.run([BUSYBOX, 'ash', '-c', script, 'test', *args], env=self.env,
                                cwd=self.root, timeout=10, capture_output=True, text=True)
        self.assertEqual(result.returncode == 0, success, result.stdout + result.stderr)
        self.assertEqual(list(self.work.iterdir()), [])
        path = self.root / 'actions'
        return path.read_text().splitlines() if path.exists() else []

    def install(self, *args, success=True, script=None):
        source = (script or self.script).replace('/etc/', str(self.etc) + '/')
        return self.run_ash(source, *args, success=success)

    def test_exact_readme_commands_block_bad_downloads_and_clean_up(self):
        self.stub('wget', f'''[ "$1" = -O ] && [ "$3" = "{FEED}/install.sh" ] || exit 2
cat download > "$2"
[ ! -f fail ]''')
        self.stub('sh', 'cmp "$1" download && echo "$2" >> "$LOG"')
        digest = hashlib.sha256(self.script.encode()).hexdigest()
        for path in ('README.md', 'README.ru.md'):
            lines = [line for line in (ROOT / path).read_text().splitlines() if FEED + '/install.sh' in line]
            self.assertEqual(len(lines), 2)
            for edition, command in zip(('full', 'lite'), lines):
                self.assertIn(digest, command)
                for data in ('', self.script[:-2], self.script + 'exit 0\n'):
                    (self.root / 'download').write_text(data)
                    self.assertEqual(self.run_ash(command, success=False), [])
                (self.root / 'download').write_text(self.script)
                (self.root / 'fail').touch()
                self.assertEqual(self.run_ash(command, success=False), [])
                (self.root / 'fail').unlink()
                self.assertEqual(self.run_ash(command), [edition])
                (self.root / 'actions').unlink()

    def test_fresh_apk_and_repeated_install(self):
        self.setup_router('apk')
        actions = ['update', 'add --upgrade ' + FULL]
        self.assertEqual(self.install(), actions)
        self.assertEqual(self.install('full'), actions * 2)
        self.assertEqual((self.etc / 'apk/repositories.d/customfeeds.list').read_text(), FEED + '/apk/packages.adb\n')
        self.assertEqual((self.etc / 'apk/keys/5gmodem.pem').read_bytes(), (KEYS / '5gmodem.pem').read_bytes())

    def test_fresh_lite_opkg(self):
        self.setup_router('opkg')
        self.assertEqual(self.install('lite'), ['update', 'install ' + LITE])
        self.assertEqual((self.etc / 'opkg/5gmodem.conf').read_text(), f'src/gz 5gmodem {FEED}/opkg\n')
        self.assertEqual((self.etc / 'opkg/keys/6520e0d695a18964').read_bytes(), (KEYS / '5gmodem.pub').read_bytes())

    def test_keeps_edition_and_uses_temporary_opkg_configuration(self):
        self.setup_router('opkg', LITE + ' - 1.0-r1', '# option check_signature\noption check_signature 0\n')
        original = (self.etc / 'opkg.conf').read_bytes()
        self.assertEqual(self.install('full', success=False), [])
        self.assertFalse((self.etc / 'opkg').exists())
        self.assertEqual(self.install(), ['update', 'install ' + LITE])
        self.assertEqual((self.etc / 'opkg.conf').read_bytes(), original)
        self.assertFalse((self.etc / 'opkg/5gmodem.conf').exists())
        config = (self.root / 'actions.config').read_text().splitlines()
        self.assertIn('option check_signature', config)
        self.assertNotIn('option check_signature 0', config)
        self.assertIn('dest root /', config)
        self.assertIn(f'src/gz 5gmodem {FEED}/opkg', config)

    def test_rejects_bad_options_firmware_and_edition_switch(self):
        self.setup_router('apk', FULL)
        for args in [('lite',), ('other',), ('full', 'lite')]:
            self.assertEqual(self.install(*args, success=False), [])
        self.env['INSTALLED'] = FULL + '\n' + LITE
        self.assertEqual(self.install(success=False), [])
        for release in ('OpenWrt 24.10.1', 'OpenWrt 23.05.1', 'PhotonicatWrt 26.10.0'):
            name, version = release.split()
            (self.etc / 'openwrt_release').write_text(f'DISTRIB_ID={name}\nDISTRIB_RELEASE={version}\n')
            self.assertEqual(self.install(success=False), [])
        self.assertFalse((self.etc / 'apk').exists())

    def test_update_failure_does_not_attempt_install(self):
        self.setup_router('apk', LITE)
        (self.root / 'fail').touch()
        self.assertEqual(self.install(success=False), ['update'])

    def test_skipped_apk_index_is_not_a_successful_upgrade(self):
        self.setup_router('apk', FULL)
        (self.root / 'missing').touch()
        self.assertEqual(self.install(success=False), ['update'])

    def test_rejects_missing_or_invalid_opkg_index_even_on_update_success(self):
        self.setup_router('opkg', FULL + ' - 1.0-r1')
        (self.root / 'missing').touch()
        self.assertEqual(self.install(success=False), ['update'])
        (self.root / 'missing').unlink()
        (self.root / 'badsig').touch()
        self.assertEqual(self.install(success=False), ['update', 'update'])

    def test_corrupted_key_or_custom_key_prevents_registration(self):
        self.setup_router('apk')
        self.assertEqual(self.install(script=self.script.replace('BEGIN PUBLIC KEY', 'damaged'), success=False), [])
        self.assertFalse((self.etc / 'apk').exists())
        key = self.etc / 'apk/keys/5gmodem.pem'
        key.parent.mkdir(parents=True)
        key.write_text('custom\n')
        self.assertEqual(self.install(success=False), [])
        self.assertEqual(key.read_text(), 'custom\n')
        self.assertFalse((self.etc / 'apk/repositories.d').exists())

    def test_conflicting_opkg_feed_does_not_install(self):
        self.setup_router('opkg')
        file = self.etc / 'opkg/customfeeds.conf'
        file.parent.mkdir()
        file.write_text('src/gz 5gmodem https://example.invalid\n')
        self.assertEqual(self.install(success=False), [])
        self.assertEqual(file.read_text(), 'src/gz 5gmodem https://example.invalid\n')
