import json
from pathlib import Path
import subprocess
import tempfile
import unittest

from test_runtime_audit import SHARE


class MissingUsb(unittest.TestCase):
    def test_missing_usb_before_cache_and_poll(self):
        src = (SHARE / '5gmodem.sh').read_text()
        start = src.index('_resolve_missing_path()')
        end = src.index('if [ "$1" = "peek" ]; then', start)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / '2-1').mkdir()
            (root / 'selfresolve').write_text('0')
            for port, classes in [('3-1', ['08']), ('4-2', ['08', 'ff']), ('5-2', ['09']), ('6-2', ['02'])]:
                (root / port).mkdir()
                for index, value in enumerate(classes):
                    interface = root / f'{port}:1.{index}'
                    interface.mkdir()
                    (interface / 'bInterfaceClass').write_text(value + '\n')
            script = '''
_POLL_AM=$2
_ACT_AM=$2
cut() { echo 1; }
''' + src[start:end].replace('/sys/bus/usb/devices', tmp).replace('/tmp/5gmodem', tmp) + '''
echo continue
'''
            for mode in ('peek', 'cached', 'json'):
                for path in ('1-1', '10-2.3', '2-1', '3-1', '4-2', '5-2', '6-2', 'ccci', '0000:01:00.0', 'mt60', ''):
                    with self.subTest(mode=mode, path=path):
                        out = subprocess.check_output(['busybox', 'sh', '-ec', script, 'test', mode, path],
                                                      text=True).strip()
                        if path in ('1-1', '10-2.3', '3-1', '5-2'):
                            self.assertEqual(json.loads(out), dict(error='Device not found', onbus='0', path=path))
                        else:
                            self.assertEqual(out, 'continue')

    def test_hotplug_replaces_only_the_affected_snapshot_and_rejects_late_writer(self):
        src = (SHARE / '5gmodem.sh').read_text()
        lib = (SHARE / 'lib.sh').read_text()
        hp = (SHARE.parents[2] / 'etc/hotplug.d/usb/71-5gmodem-resolve').read_text()
        event = hp[hp.index('# Invalidate only'):hp.index('rm -f /tmp/5gmodem/listmodems.cache')]
        begin = src[src.index('_MKEY=$(snap_key'):src.index('# USSD owns')]
        peek = src[src.index('if [ "$1" = "peek" ]; then'):src.index('if fg360_native "$_POLL_AM"; then')]
        key = lib[lib.index('snap_key() {'):lib.index('sms_fwd_info() {')]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for path in ('1-1','1-2'):
                (root/path).mkdir()
                (root/path/'devnum').write_text('2\n')
            def run(script):
                script = script.replace('/sys/bus/usb/devices',tmp).replace('/tmp/5gmodem',tmp)
                return subprocess.check_output(['busybox','ash','-c',script],cwd=tmp,text=True)
            stubs = '''
alias_for_path() { :; }
_history_record() { echo sample >> "$HIST"; }
uptime_s() { cut -d. -f1 /proc/uptime; }
'''
            def poll(path, body):
                return run('_POLL_AM='+path+'\n'+key+begin+stubs+body)
            def read(path='1-1'):
                return json.loads(poll(path, 'set -- peek\n'+peek))
            def write(path, name):
                return poll(path, """echo '{"modem":"%s","signal":"10"}' > candidate
_publish_snapshot candidate at""" % name)
            self.assertEqual(read(),{})
            write('1-1','A')
            write('1-2','C')
            a = read()
            self.assertEqual(a['modem'],'A')
            (root/'1-1/devnum').write_text('3\n')
            self.assertEqual(read(),{},'before hotplug, a fresh snapshot is still stale')
            write('1-1','B')
            self.assertNotEqual(a['usb_generation'],read()['usb_generation'])
            # Even a reused devnum must invalidate a writer in flight.
            run('DEVPATH=/usb/1-1; SEQNUM=17\n'+event)
            self.assertEqual(read(),{})
            self.assertFalse((root/'hist_1_1_').exists())
            self.assertEqual(read('1-2')['modem'],'C')
            write('1-1','replacement')
            result = poll('1-1', '''_USB_GEN=3-0
echo '{"modem":"late"}' > candidate
_publish_snapshot candidate at''')
            self.assertIn('error',json.loads(result))
            self.assertEqual(read()['modem'],'replacement')
            self.assertEqual((root/'hist_1_1_').read_text(),'sample\n')
            history = src[src.index('if [ "$1" = "hist" ]; then'):].split('\nfi\n',1)[0] + '\nfi\n'
            for gen, expected in [('3-0','[]'), ('3-17','sample')]:
                self.assertEqual(poll('1-1','_history_read() { cat "$HIST"; }\n'
                                      + 'set -- hist for=1-1 generation=' + gen + '\n' + history).strip(), expected)
