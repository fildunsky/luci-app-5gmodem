"""Run SMS schedule changes and the expanded Full/Lite hooks in a sandbox."""
import json
import shutil
from pathlib import Path
import subprocess
import tempfile
import unittest

PACKAGE = Path(__file__).resolve().parents[2]
SERVICE = '/etc/init.d/5gmodem-sms-notify'
JOB = '1 */3 * * * ' + SERVICE + ' enable && ' + SERVICE + ' restart\n'
OTHER = ('# 5gmodem-sms-notify\n\n0 0 * * * echo 5gmodem-sms-notify\n'
         + JOB.replace('1 */3', '2 */3') + JOB.rstrip() + ' # custom\n'
         + '5 0 * * * ' + SERVICE + ' restart\n')


class SmsCron(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.cron = self.root / 'root'
        self.log = self.root / 'calls'
        self.log.touch()
        self.env = dict(PATH=f'{self.root}:/usr/bin:/bin', CALLS=str(self.log))
        for applet in ('awk', 'mktemp', 'cp', 'mv'):
            (self.root / applet).symlink_to(shutil.which('busybox'))
        for name in ['cron', 'notifier', 'logger']:
            path = self.root / name
            path.write_text('#!/bin/sh\necho "${0##*/} $*" >> "$CALLS"\n')
            path.chmod(0o755)
        self.tool = self.root / 'smscron.sh'
        source = (PACKAGE / 'root/usr/share/5gmodem/smscron.sh').read_text()
        source = source.replace('/etc/crontabs/root', str(self.cron))
        source = source.replace('/etc/init.d/cron', str(self.root / 'cron'))
        source = source.replace('/etc/init.d/"$MARK"', str(self.root / 'notifier'))
        self.tool.write_text(source)
        self.tool.chmod(0o755)

    def invoke(self, *args, **env):
        return subprocess.run(args, cwd=self.root, env={**self.env, **env},
                              text=True, capture_output=True, check=True).stdout

    def test_schedule(self):
        for shell in (['dash'], ['busybox', 'sh']):
            with self.subTest(shell=shell):
                self.cron.write_text(OTHER)
                self.cron.chmod(0o600)
                cmd = [*shell, self.tool]
                self.assertEqual(json.loads(self.invoke(*cmd, 'status'))['enabled'], 0)
                for hours in ('1', '24', '3'):
                    self.invoke(*cmd, 'on', hours)
                    self.assertEqual(self.cron.read_text(), OTHER + JOB.replace('*/3', '*/' + hours))
                    self.assertEqual(json.loads(self.invoke(*cmd, 'status')), dict(enabled=1, every=hours))
                self.invoke(*cmd, 'off')
                self.assertEqual(self.cron.read_text(), OTHER)
                self.assertEqual(self.cron.stat().st_mode & 0o777, 0o600)

    def hook(self, package):
        source = (PACKAGE / 'Makefile').read_text()
        start = source.index('define Package/luci-app-5gmodem/prerm')
        alias = next(line for line in source.splitlines() if line.startswith('Package/luci-app-5gmodem-lite/prerm '))
        rules = source[start:source.index('endef', start) + 5] + '\n' + alias
        rules += '\nall:\n\t$(file >prerm,$(Package/' + package + '/prerm))\n\t@true\n'
        (self.root / 'Makefile').write_text(rules)
        self.invoke('make')
        hook = self.root / 'prerm'
        script = hook.read_text().replace('/usr/share/5gmodem/smscron.sh', str(self.tool))
        script = script.replace('/usr/lib/lua/luci/i18n/5gmodem.ru.lmo', str(self.root / 'translation'))
        usb = self.root / 'usb-compat.sh'
        usb.write_text('#!/bin/sh\necho "$1" >> ' + str(self.root / 'usb.log') + '\n')
        usb.chmod(0o755)
        script = script.replace('/usr/share/5gmodem/usb-compat.sh', str(usb))
        self.assertNotIn('/usr/', script)
        hook.write_text(script)
        return hook

    def test_package_lifecycle(self):
        for package in ('luci-app-5gmodem', 'luci-app-5gmodem-lite'):
            hook = self.hook(package)
            for manager in ('apk', 'opkg'):
                with self.subTest(package=package, manager=manager):
                    self.log.write_text('')
                    usb_log = self.root / 'usb.log'
                    usb_log.write_text('')
                    original = JOB + OTHER + JOB
                    self.cron.write_text(original)
                    cmd = ['busybox', 'sh', hook]
                    self.invoke(*cmd, IPKG_INSTROOT=str(self.root))
                    self.invoke(*cmd, PKG_UPGRADE='1')
                    if manager == 'opkg':
                        self.invoke(*cmd, str(hook), 'upgrade', '2')
                        self.invoke(*cmd, 'upgrade', '2')
                    self.assertEqual(self.cron.read_text(), original)
                    self.assertEqual(self.log.read_text(), '')
                    self.assertEqual(usb_log.read_text(), '')
                    if manager == 'opkg':
                        self.invoke(*cmd, str(hook), 'remove', PKG_UPGRADE='0')
                    else:
                        self.invoke(*cmd, '1.0-r1')
                    self.assertEqual(self.cron.read_text(), OTHER)
                    self.assertEqual(usb_log.read_text(), 'cleanup\n')
                    self.invoke(*cmd)
                    self.assertEqual(self.log.read_text(), 'cron running\ncron restart\n')

    def test_missing_and_empty(self):
        self.invoke(self.tool, 'cleanup')
        self.assertFalse(self.cron.exists())
        self.invoke(self.tool, 'on', '3')
        self.assertEqual(self.cron.read_text(), JOB)
        self.invoke(self.tool, 'cleanup')
        self.assertEqual(self.cron.read_text(), '')
