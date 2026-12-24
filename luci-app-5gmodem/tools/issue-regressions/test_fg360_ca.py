import os
from pathlib import Path
import subprocess
import tempfile
import time
import unittest

SHARE = Path(__file__).resolve().parents[2] / 'root/usr/share/5gmodem'


class Aggregation(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = root = Path(tmp.name)
        (root/'flag').write_text('0')
        (root/'radio').write_text('ON')
        (root/'board').write_text('telstra,meteor2')
        (root/'fg360-radio.sh').write_text((SHARE/'fg360-radio.sh').read_text())
        (root/'lib.sh').write_text(r'''
fg360_telstra() { [ "$MODE" != stock ]; }
uci() {
    case "$*" in
        *network.wan.proto) echo telstra;;
        *network.wan.lte_ca) cat native 2>/dev/null;;
        *active_modem*|*m_ccci.path) echo ccci;;
        *m_ccci.kind) [ "$MODE" = other ] || echo fg360;;
        *m_ccci.network) echo wan;;
        *changes*) [ "$MODE" != dirty ] || echo change;;
        *"get 5gmodem.m_ccci.fg360_extended_ca") cat saved 2>/dev/null;;
        *"set 5gmodem.m_ccci.fg360_extended_ca=1") echo 1 >"$3/5gmodem";;
        *"set 5gmodem.m_ccci.fg360_extended_ca=0") echo 0 >"$3/5gmodem";;
        *"commit 5gmodem") [ "$MODE" != full ] && cp "$3/5gmodem" saved;;
    esac
}
logger() { :; }
ifstatus() { echo wan; }
jsonfilter() { case "$2" in *.up) echo true;; *) echo ccmni2;; esac; }
ip() {
    [ "$MODE" != down ] || return 1
    [ "$MODE" != lost ] || [ "$(cat flag)" = 0 ] || return 1
    echo 'inet6 2001:db8::1/64 scope global'
}
sleep() { :; }
ifdown() { echo "down $1" >>trace; }
ifup() { echo "up $1" >>trace; }
timeout() {
    case "$3" in
      --nw_radio_state_get) echo "MIPC_NW_RADIO_STATE_$(cat radio)" ;;
      --nw_radio_state_set)
        if [ "$4" = 0 ]; then echo OFF >radio; else echo ON >radio; fi ;;
      *) exit 5 ;;
    esac
}
''')
        helper = root/'fg360-mipc'
        helper.write_text('''#!/bin/sh
case "$1" in
 *RF_CAP*) [ "$MODE" = rf ] && echo '+ESBP: 0' || echo '+ESBP: 1' ;;
 AT+ESBP=7,*) echo "+ESBP: $(cat flag)" ;;
 AT+ESBP=5,*) echo "write ${1##*,}" >>trace
   [ "$MODE" = ignore ] || echo "${1##*,}" >flag
   if [ "$MODE" = late ] && [ "$(cat flag)" = 1 ]; then exit 7; fi ;;
 *) exit 3 ;;
esac
echo OK
''')
        helper.chmod(0o755)
        script = (SHARE/'fg360-ca.sh').read_text().replace('/tmp/sysinfo/board_name','board')
        (root/'run').write_text(script.replace('/usr/share/5gmodem',str(root)).replace('/tmp/5gmodem',str(root))
                                .replace('/tmp/telstra-power.lock',str(root/'power')))

    def call(self, arg, mode='ok'):
        return subprocess.run(['sh','run',arg],cwd=self.root,env=dict(os.environ,MODE=mode),
                              capture_output=True,text=True,timeout=4).stdout.strip()

    def apply(self, target, mode='ok'):
        self.assertEqual(self.call(target, mode), 'pending')
        for _ in range(100):
            time.sleep(.02)
            result = self.call('status', mode)
            if result != 'pending':
                return result
        self.fail('worker still running')

    def test_roundtrip(self):
        self.assertEqual(self.call('status'),'0 unsaved')
        self.assertEqual(self.apply('1'),'1 applied')
        self.assertEqual(self.call('1'),'1')
        self.assertEqual(self.apply('0'),'0 applied')
        self.assertEqual((self.root/'trace').read_text().splitlines(),
                         ['write 1','down wan','up wan','write 0','down wan','up wan'])

    def test_native_netifd_owns_profile(self):
        run = self.root/'run'
        run.write_text(run.read_text().replace('/usr/libexec/telstra/set-ca', './save-ca')
                      .replace('/usr/sbin/telstra-ca', './read-ca'))
        for name, body in [('save-ca', 'echo "$1" >native'), ('read-ca', 'cat actual')]:
            path = self.root/name
            path.write_text('#!/bin/sh\n' + body + '\n')
            path.chmod(0o755)
        (self.root/'saved').write_text('1')
        (self.root/'actual').write_text('factory')
        self.assertEqual(self.call('restore'), '')
        self.assertEqual(self.call('status'), '0')
        self.assertEqual(self.call('1', 'dirty'), 'busy')
        self.assertEqual(self.call('1', 'rf'), 'blocked')
        self.assertEqual(self.call('1'), 'pending')
        self.assertEqual(self.call('status'), '0 unsaved')
        (self.root/'actual').write_text('extended')
        self.assertEqual(self.call('status'), '1')
        self.assertEqual(self.call('0'), 'pending')
        self.assertEqual((self.root/'native').read_text().strip(), 'factory')
        self.assertFalse((self.root/'trace').exists())

    def test_guard(self):
        for mode in ('stock','dirty','down','rf'):
            self.assertIn(self.call('1', mode), ('','busy','blocked'))
        self.assertEqual(self.call('2'),'')
        (self.root/'flag').write_text('bad')
        self.assertEqual(self.call('1'),'')
        self.assertFalse((self.root/'trace').exists())

    def test_rollback(self):
        (self.root/'saved').write_text('0')
        for mode in ('lost','late'):
            self.assertEqual(self.apply('1',mode),'0 reverted')
            self.assertEqual((self.root/'radio').read_text().strip(),'ON')
        self.assertEqual(self.apply('1','ignore'),'0 unchanged')

    def test_save_existing_and_restore_once(self):
        (self.root/'flag').write_text('1')
        self.assertEqual(self.call('status'), '1')
        self.assertEqual(self.call('1'), '1')
        self.assertEqual((self.root/'saved').read_text().strip(), '1')
        self.assertFalse((self.root/'trace').exists())
        (self.root/'fg360-ca.boot').unlink()
        (self.root/'flag').write_text('0')
        self.call('restore')
        self.call('restore')
        self.assertEqual(self.call('status'), '1 applied')
        self.assertEqual((self.root/'trace').read_text().splitlines(), ['write 1','down wan','up wan'])
        (self.root/'fg360-ca.boot').unlink()
        self.call('restore')
        self.assertEqual((self.root/'trace').read_text().count('down'), 1)
        self.assertEqual(self.apply('0'), '0 applied')
        (self.root/'fg360-ca.boot').unlink()
        self.call('restore')
        self.assertEqual((self.root/'trace').read_text().count('down'), 2)
        self.assertEqual((self.root/'saved').read_text().strip(), '0')

    def test_unsuccessful_boot_never_loops(self):
        (self.root/'saved').write_text('1')
        self.call('restore', 'lost')
        self.call('restore')
        self.assertEqual(self.call('status'), '0 unsaved')
        self.assertEqual((self.root/'trace').read_text().count('write 1'), 1)
        self.assertEqual((self.root/'saved').read_text(), '1')
        self.assertEqual(self.call('0'), '0')
        self.assertEqual(self.call('status'), '0 reverted')

    def test_uci_commit_failure(self):
        self.assertEqual(self.apply('1', 'full'), '0 unsaved')
        self.assertFalse((self.root/'saved').exists())
        self.assertFalse(list(self.root.glob('ca-uci.*')))

    def test_defaults_only_on_compatible_connected_modem(self):
        for mode in ('stock', 'dirty', 'other', 'down', 'rf'):
            self.call('auto', mode)
        (self.root/'board').write_text('other')
        self.call('auto')
        self.assertFalse((self.root/'trace').exists())
        self.assertFalse((self.root/'fg360-ca.boot').exists())

    def test_explicit_factory_before_first_restore(self):
        self.assertEqual(self.call('0'), '0')
        self.assertEqual((self.root/'saved').read_text().strip(), '0')
        (self.root/'fg360-ca.boot').unlink()
        self.call('restore')
        self.assertEqual(self.call('status'), '0')
        self.assertFalse((self.root/'trace').exists())

    def test_default_failure_rolls_back_once(self):
        self.call('restore', 'lost')
        self.call('restore')
        self.assertEqual((self.root/'flag').read_text().strip(), '0')
        self.assertEqual((self.root/'radio').read_text().strip(), 'ON')
        self.assertEqual((self.root/'trace').read_text().splitlines(),
                         ['write 1','down wan','up wan','write 0','down wan','up wan'])
        self.assertFalse((self.root/'saved').exists())

    def test_postinst_on_running_wan(self):
        script = (SHARE/'postinst-bg.sh').read_text().split('_pb_step done')[0]
        script = script[script.rindex('if [ -d /sys/kernel/ccci'):].replace('/sys/kernel/ccci', str(self.root))
        script = script.replace('/tmp/5gmodem', str(self.root)).replace('$RES/fg360-ca.sh',str(self.root/'run'))
        subprocess.run(['sh','-c',script+'\nwait'],cwd=self.root,check=True,timeout=4)
        self.assertEqual(self.call('status'),'1 applied')
        self.assertFalse((self.root/'saved').exists())

    def test_hotplug_default_mobile_wan(self):
        hook = (SHARE.parents[2]/'etc/hotplug.d/iface/31-5gmodem-bands').read_text()
        # Run the boot dispatch only. The existing band restore is independent.
        hook = hook.split('CFG=5gmodem')[0]
        hook = hook.replace('/tmp/5gmodem', str(self.root)).replace('/sys/kernel/ccci', str(self.root))
        hook = hook.replace('/usr/share/5gmodem/fg360-ca.sh', str(self.root/'run')).replace('1000>&-', '')
        hook = 'uci() { cat saved 2>/dev/null; }\n' + hook + '\nwait\n'
        def event(action, interface):
            subprocess.run(['sh','-c',hook],cwd=self.root,check=True,timeout=4,
                           env=dict(os.environ,ACTION=action,INTERFACE=interface))
        (self.root/'saved').write_text('0')
        event('ifup','wan')
        (self.root/'saved').unlink()
        event('ifdown','wan')
        event('ifup','wanb')
        self.assertFalse((self.root/'trace').exists())
        event('ifup','wan')
        event('ifup','wan')
        self.assertEqual(self.call('status'),'1 applied')
        self.assertEqual((self.root/'trace').read_text().count('down'),1)
