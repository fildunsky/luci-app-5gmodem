"""Run the SSH installer in BusyBox with isolated config and APK transaction plans."""
import hashlib
import os
from pathlib import Path
import tempfile
import unittest

from test_runtime_audit import ROOT, SHARE, shell

SCRIPT = ROOT.parent / 'install-photonicat2.sh'
PCAT = 'https://dl.photonicat.com/repos/photonicatwrt/photonicat2/releases/26.10.0/packages/aarch64_generic'
UPSTREAM = 'https://downloads.openwrt.org/releases/25.12.6/packages/aarch64_generic'
KEY = SHARE / 'keys/5gmodem.pem'
DEPS = ('adb', 'luci-proto-mbim', 'mbim-utils')
STUB = r'''
wget() { cp "$KEY" "$2"; }
apk() {
    [ "$1" = --repositories-file ] || exit 3
    file="$2"; shift 2
    [ "$1" != --no-progress ] || shift
    if grep -Fq '/telephony/packages.adb' "$file"; then exit 4; fi
    case "$1" in
        update) return "$FAIL_UPDATE" ;;
        info) return 1 ;;
        --cache-max-age) shift 2 ;;
    esac
    case "$*" in
        'add --simulate luci-app-5gmodem')
            [ "$NATIVE" = 0 ] || return 0
            echo "  adb (no such package):"
            echo "  luci-proto-mbim-1.0:"
            echo "  mbim-utils (no such package):"
            return 1 ;;
        'add --simulate --upgrade '*)
            echo "$PLAN"
            echo 'OK: 100 MiB in 100 packages' ;;
        'add --upgrade '*)
            echo "$*" >> "$CALLS" ;;
        *) exit 5 ;;
    esac
}
'''

class PhotonicatInstall(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.board = self.root / 'board'
        self.board.write_text('ariaboard,photonicat2\n')
        directory = self.root / 'etc/apk/repositories.d'
        directory.mkdir(parents=True)
        (directory.parent / 'arch').write_text('aarch64_generic\n')
        self.dist = directory / 'distfeeds.list'
        self.stock = f'{PCAT}/base/packages.adb\n{PCAT}/telephony/packages.adb\n'
        self.dist.write_text(self.stock)
        self.custom = directory / 'customfeeds.list'
        self.calls = self.root / 'calls'
        self.src = SCRIPT.read_text().replace('/etc/', str(self.root) + '/etc/').replace(
            '/tmp/sysinfo/board_name', str(self.board))

    def install(self, edition='luci-app-5gmodem', **env):
        options = dict(KEY=str(KEY), CALLS=str(self.calls), TMPDIR=str(self.root),
                       PLAN='(1/1) Installing '+edition+' (1-r1)', NATIVE='0', FAIL_UPDATE='0')
        options.update(env)
        return shell(STUB + 'set -- '+edition+'\n' + self.src, dict(os.environ, **options))

    def test_documented_hashes(self):
        self.assertIn(hashlib.sha256(KEY.read_bytes()).hexdigest(), SCRIPT.read_text())
        for file in ('README.md', 'README.ru.md'):
            text = (ROOT.parent / file).read_text()
            self.assertIn(hashlib.sha256(SCRIPT.read_bytes()).hexdigest(), text)
            self.assertIn('master/' + SCRIPT.name, text)

    def test_stock_and_existing_tags(self):
        for tag in ('5gmodem2512', 'owrt2512'):
            self.custom.write_text('# local\n' + (''.join(
                f'@{tag} {UPSTREAM}/{name}/packages.adb\n' for name in ('base', 'luci', 'packages'))
                if tag == 'owrt2512' else ''))
            plan = '\n'.join(f'({i}/6) Installing {pkg} (1-r1)' for i, pkg in enumerate(
                [p+'@'+tag for p in DEPS]+['modemmanager','luci-proto-modemmanager','luci-app-5gmodem'], 1))
            for _ in range(2):
                result = self.install(PLAN=plan)
                self.assertEqual(result.returncode, 0, result.stderr)
            feeds = self.custom.read_text()
            self.assertTrue(feeds.startswith('# local\n'))
            self.assertEqual(feeds.count(UPSTREAM), 3)
            self.assertEqual(feeds.count('github.io'), 1)
            self.assertEqual(self.dist.read_text(), self.stock)
            self.assertEqual(self.calls.read_text().splitlines()[-1].split(),
                             ['add', '--upgrade', 'luci-app-5gmodem'] + [p+'@'+tag for p in DEPS])

    def test_native_and_lite_do_not_enable_extra_feeds(self):
        for edition, native in [('luci-app-5gmodem-lite', '0'), ('luci-app-5gmodem', '1')]:
            result = self.install(edition, NATIVE=native)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertNotIn(UPSTREAM, self.custom.read_text())
            self.assertEqual(self.calls.read_text().splitlines()[-1], 'add --upgrade ' + edition)

    def test_stop_on_unexpected_plan_or_failed_index(self):
        for action in ('Purging lpac', 'Upgrading libc', 'Installing kmod-usb-net',
                       'Downgrading luci-app-5gmodem', 'Installing unrelated@other'):
            result = self.install(PLAN='( 1/10) '+action+' (1-r1)')
            self.assertNotEqual(result.returncode, 0)
            self.assertNotIn(UPSTREAM, self.custom.read_text())
        self.assertNotEqual(self.install(FAIL_UPDATE='1').returncode, 0)
        self.assertFalse(self.calls.exists())

    def test_unrelated_router_and_bad_key(self):
        self.board.write_text('vendor,other\n')
        self.assertNotEqual(self.install().returncode, 0)
        self.board.write_text('ariaboard,photonicat2\n')
        self.assertNotEqual(self.install(KEY=str(self.board)).returncode, 0)
        self.assertFalse(self.custom.exists())
        self.assertFalse(self.calls.exists())
