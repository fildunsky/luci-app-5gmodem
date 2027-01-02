"""Run the generic AT USSD worker with two synthetic port owners."""
import json
import os
from pathlib import Path
import tempfile
import unittest

from test_runtime_audit import SHARE, function, shell


class UssdOwner(unittest.TestCase):
    def run_worker(self, scenario):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root/'1-1').mkdir()
            (root/'1-1/devnum').write_text('7\n')
            (root/'active').write_text('1-2\n' if scenario == 'secondary' else '1-1\n')
            (root/'mode').write_text('4\n')
            (root/'owner').write_text('1-1\n')
            lib = '\n'.join(function(name, 'lib.sh') for name in
                            ('at_attachment_id', 'snap_key', 'usb_attachment_id',
                             'secname', 'iface_recovery_id', '_b64'))
            lib = lib.replace('/sys/bus/usb/devices', temp).replace('/tmp/5gmodem', temp)
            (root/'lib.sh').write_text(lib + r"""
active_path() { cat "$D/active"; }
tty_usbpath() {
    if [ "$1" = /dev/zero ] && [ -f "$D/foreign" ]; then echo 1-2; else cat "$D/owner"; fi
}
openstick_netdev() { return 1; }
standby_active() { [ -f "$D/standby" ]; }
sleep() { /bin/sleep 0.01; }
logger() { :; }
uci() {
    case "$3" in
        5gmodem.m_1_1.network) echo wanA ;;
        5gmodem.m_1_2.network) echo wanB ;;
        5gmodem.m_1_1.ussd_3g) echo 1 ;;
        network.wanA.modem_path) if [ -f "$D/remap" ]; then echo 1-2; else echo 1-1; fi ;;
        network.wanA) echo network.wanA=interface ;;
    esac
}
at_lock() {
    [ "$2" = 20 ] || return 0
    case "$SCENARIO" in
        interrupt) exit 143 ;;
        before_send) echo 1-2 > "$D/owner" ;;
    esac
}
at_unlock() { :; }
at_query() {
    if [ "$(cat "$D/mode")" = 3 ]; then act=2; else act=7; fi
    echo "+COPS: 0,0,\"Test\",$act"
}
ifup() { echo "up $1" >> "$D/log"; }
sms_tool() {
    [ "$1" != -h ] || return 1
    echo sent >> "$D/log"
    case "$SCENARIO" in
        removed) rm "$D/1-1/devnum" ;;
        replaced) echo 8 > "$D/1-1/devnum" ;;
        recycled) echo 44 > "$D/usb_event_1_1_" ;;
        other_port) echo 1-2 > "$D/owner" ;;
        control_port) touch "$D/foreign" ;;
        remapped) touch "$D/remap" ;;
        standby) touch "$D/standby" ;;
    esac
    echo OK
}
""")
            (root/'atlock.sh').touch()
            bands = root/'bands.sh'
            bands.write_text('#!/bin/sh\n. "$D/lib.sh"\n' + function('_bands_ussd_current', 'bands.sh') + r"""
for arg do case "$arg" in for=*) BANDS_ACTIVE_MODEM=${arg#for=} ;; esac; done
target=${BANDS_ACTIVE_MODEM:-$(active_path)}
echo "$target $1 ${2%%for=*}" >> "$D/log"
if [ "$SCENARIO" = queue ] && [ "$1/$2" = setmodelive/4 ]; then
    echo 91 > "$D/usb_event_1_1_"
fi
_bands_ussd_current /dev/zero || exit 1
case "$1" in
    getsupportedmodes) echo '0:Auto 3:3G 4:4G' ;;
    getmode) if [ "$SCENARIO" = auto ] && [ ! -f "$D/switched" ]; then echo 'busy port'; else cat "$D/mode"; fi ;;
    setmodelive)
        echo "write $target $2" >> "$D/log"
        if [ "$2" = 3 ]; then
            echo 1-2 > "$D/active"
            touch "$D/switched"
        elif [ "$SCENARIO" = retry ] && [ ! -f "$D/retry" ]; then
            touch "$D/retry"
            exit 1
        fi
        echo "$2" > "$D/mode" ;;
esac
""")
            bands.chmod(0o755)
            source = (SHARE/'ussd.sh').read_text().replace('/usr/share/5gmodem', temp).replace('/tmp/5gmodem', temp)
            # Wait for the real worker, including its EXIT trap, before reading its log.
            source = source.replace('\ncat "$ST"\nsleep 1', '\nwait\ncat "$ST"')
            source = source.replace('_st running starting\n(', r"""
_reg_for_port() { return 0; }
_reg_field() { case "$1" in path) echo 1-1 ;; active) echo true ;; esac; }
_st running starting
(""")
            result = shell("set -- send '*000#' /dev/null\n" + source,
                           dict(os.environ, D=temp, SCENARIO=scenario))
            self.assertEqual((result.returncode, result.stderr), (0, ''))
            if scenario != 'interrupt':
                self.assertEqual(json.loads(result.stdout)['status'], 'done')
            calls = (root/'log').read_text().splitlines()
            self.assertFalse(any('1-2' in c or 'wanB' in c for c in calls), calls)
            self.assertEqual(calls.count('sent'), int(scenario not in ('before_send', 'interrupt')), calls)
            return [c for c in calls if c.startswith(('write ', 'up '))]

    def test_selected_modem_changes_during_switch(self):
        for case, targets in [('normal', ['4']), ('auto', ['0']), ('retry', ['4','4']), ('interrupt', ['4'])]:
            with self.subTest(case=case):
                self.assertEqual(self.run_worker(case), ['write 1-1 3'] +
                                 ['write 1-1 ' + mode for mode in targets] + ['up wanA'])

    def test_unplug_replacement_and_port_reassignment(self):
        for case in ('removed', 'replaced', 'recycled', 'other_port', 'before_send', 'queue'):
            with self.subTest(case=case):
                self.assertEqual(self.run_worker(case), ['write 1-1 3'])

    def test_restore_radio_without_bringing_up_reassigned_or_disabled_interface(self):
        for case in ('remapped', 'standby'):
            with self.subTest(case=case):
                self.assertEqual(self.run_worker(case), ['write 1-1 3', 'write 1-1 4'])

    def test_explicit_secondary_port_sends_once_without_changing_modes(self):
        self.assertEqual(self.run_worker('secondary'), [])

    def test_separate_control_port_cannot_write_to_a_different_device(self):
        self.assertEqual(self.run_worker('control_port'), ['write 1-1 3', 'up wanA'])
