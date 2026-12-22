import os
from pathlib import Path
import tempfile
import unittest

from test_runtime_audit import SHARE, function, shell


PREFIX = r'''
CFG=5gmodem
active_path() { echo 1-1; }
secname() { echo m_1_1; }
uci() {
 case "$*" in
  *m_1_1.kind) echo "${KIND:-hilink}" ;;
  *m_1_1.vidpid) echo "${VIDPID:-12d1:1566}" ;;
  *m_1_1.at_port) echo "${ATPORT:-/dev/null}" ;;
  *m_1_1.ussd_port) echo "$SELECTED" ;;
  *sms.ussdport) echo /dev/zero ;;
  *sms.readport|*sms.sendport) echo "$SMSPORT" ;;
 esac
}
'''


class HilinkDebugSms(unittest.TestCase):
    def decision(self, **env):
        source = PREFIX + function('hl_sms_web', 'lib.sh') + r'''
hl_web_sms_disabled() { return 1; }
hl_web_metrics() { return 1; }
hl_sms_web m_1_1 "$SMSPORT"
'''
        return shell(source, dict(os.environ, **env)).returncode

    def test_huawei_shared_capacity_and_inbox_limits(self):
        src = function('_huawei_sms_usage', 'hilink.sh')
        for extra, used, total in [
                ('<LocalMax>500</LocalMax>', 235, 500),
                ('<LocalMax>500</LocalMax><LocalMaxInbox>250</LocalMaxInbox>', 230, 250),
                ('<LocalUsed>240</LocalUsed><LocalMax>500</LocalMax>', 240, 500),
                ('<LocalMax>100</LocalMax>', 235, ''),
                ('<SimMax>15</SimMax>', 230, '')]:
            proc = shell(src + "\necho '<LocalInbox>230</LocalInbox><LocalUnread>200</LocalUnread>"
                         "<LocalOutbox>3</LocalOutbox><LocalDraft>2</LocalDraft>" + extra + "' | _huawei_sms_usage")
            self.assertEqual(proc.stdout.strip(), f'<LocalInbox>{used}</LocalInbox><LocalMaxInbox>{total}</LocalMaxInbox>')
        self.assertNotEqual(shell(src + "\necho '<error/>' | _huawei_sms_usage").returncode, 0)

    def test_huawei_sms_uses_web_with_or_without_debug_port(self):
        for vidpid, port in [('12d1:1566', '/dev/null'), ('12d1:14db', '')]:
            self.assertEqual(self.decision(VIDPID=vidpid, ATPORT=port), 0)

    def test_explicit_web_sms_selection_works_while_at_remains_available(self):
        self.assertEqual(self.decision(VIDPID='19d2:1405', SMSPORT='192.168.8.1'), 0)
        self.assertEqual(self.decision(VIDPID='19d2:1405', SMSPORT='hilink'), 0)

    def test_non_hilink_and_other_debug_transports_keep_at(self):
        self.assertEqual(self.decision(KIND='at', VIDPID='12d1:1566'), 1)
        self.assertEqual(self.decision(VIDPID='19d2:1405', SMSPORT='/dev/null'), 1)

    def test_sms_actions_reach_web_api_with_debug_metrics(self):
        source = (SHARE / 'smsbridge.sh').read_text()
        start = source.index('if [ -z "$PORT" ] && [ -z "$_sms_bound" ]; then', source.index('_sms_transport()'))
        stop = source.index('\n[ -n "$PORT" ] || PORT=', start)
        branch = source[start:stop]
        with tempfile.TemporaryDirectory() as temp:
            worker = Path(temp) / 'hilink.sh'
            worker.write_text('#!/bin/sh\nprintf "%s\\n" "$*" > "$WORKDIR/call"\nprintf "%s\\n" "${HILINK_OUT:-}"\nexit "${HILINK_RC:-0}"\n')
            worker.chmod(0o755)
            call_file = Path(temp) / 'call'
            for action, expected in [('recv', 'smsread in 1-1'), ('sent', 'smsread out 1-1'),
                                     ('send', 'smssend 123 hello 1-1'), ('delete', 'smsdel 7 1-1')]:
                call_file.unlink(missing_ok=True)
                program = PREFIX + function('hl_web_sms_disabled', 'lib.sh') + '\n' + function('hl_sms_web', 'lib.sh') + '\n' + r'''
RES="$WORKDIR"; _TGT_SEC=m_1_1; _TGT_PATH=1-1
PORT=""; SND_TO=123; SND_TXT=hello; DEL=7
hl_web_metrics() { return 1; }
jsonfilter() { grep -q '"success":true' && echo true; }
_kb_out() { printf '%s\n' "$1"; }
''' + branch + '\necho wrong-at-transport\n'
                result = shell(program, dict(os.environ, WORKDIR=temp, BOX=action, SMSPORT='/dev/null', HILINK_OUT='{"success":true}'))
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(call_file.read_text().strip(), expected)
                if action == 'send':
                    self.assertEqual(result.stdout.strip(), 'sms sent sucessfully')

            program = PREFIX + function('hl_web_sms_disabled', 'lib.sh') + '\n' + function('hl_sms_web', 'lib.sh') + '\n' + r'''
RES="$WORKDIR"; _TGT_SEC=m_1_1; _TGT_PATH=1-1
PORT=""; SND_TO=123; SND_TXT=hello; DEL=7
hl_web_metrics() { return 1; }
jsonfilter() { grep -q '"success":true' && echo true; }
_kb_out() { printf '%s\n' "$1"; }
jsonfilter() { echo "modem busy"; }
''' + branch + '\necho wrong-at-transport\n'
            fail_res = shell(program, dict(os.environ, WORKDIR=temp, BOX='send', SMSPORT='/dev/null', HILINK_OUT='{"success":false,"error":"modem busy"}'))
            self.assertEqual(fail_res.returncode, 1)
            self.assertEqual(fail_res.stdout.strip(), 'modem busy')

            for reply in ('', 'invalid', '{}', '{"success":false}'):
                result = shell(program, dict(os.environ, WORKDIR=temp, BOX='send', HILINK_OUT=reply))
                self.assertEqual(result.returncode, 1)
                self.assertNotIn('sms sent', result.stdout)

    def test_only_f90_on_its_own_tty_uses_at_for_sms(self):
        with tempfile.TemporaryDirectory() as temp:
            (Path(temp) / 'metrics_1-1.json').write_text('{}')
            script = (PREFIX + function('hl_web_sms_disabled', 'lib.sh').replace('/tmp/5gmodem', temp)
                      + '\n' + function('hl_sms_web', 'lib.sh') + '\n' + '''
_catalog_dir="$CAT"
. "$CAT/catalog.sh"
uci() {
    case "$*" in
        *".kind") echo hilink ;;
        *".vidpid") echo "$VID" ;;
        *".at_port") echo /dev/null ;;
        *".path") echo 1-1 ;;
    esac
}
tty_usbpath() { echo "$OWNER"; }
snap_key() { echo "$1"; }
jsonfilter() { echo "$FW"; }
hl_web_metrics() { return 0; }
hl_sms_web m_1_1 hilink && echo web || echo "$HL_SMS_AT"
''')
            for vid, fw, owner, expected in [
                    ('19d2:0536', 'OLAX_F90_TEST', '1-1', '/dev/null'),
                    ('19d2:0536', 'OLAX_F90_TEST', '1-2', 'web'),
                    ('19d2:0536', 'OTHER', '1-1', 'web'),
                    ('19d2:0581', 'OLAX_F90_TEST', '1-1', 'web')]:
                result = shell(script, dict(os.environ, CAT=str(SHARE / 'modem'), FW=fw, VID=vid, OWNER=owner))
                self.assertEqual(result.stdout.strip(), expected, result.stderr)

    def test_only_direct_delivery_on_the_selected_f90_changes_cnmi(self):
        for selected, cnmi, expected in [
                ('/dev/null', '3,2,0,1,0', 'AT+CNMI=3,1,0,1,0'),
                ('/dev/null', '3,1,2,1,0', ''), ('', '3,2,0,1,0', ''),
                ('', '0,0,0,0,0', 'AT+CNMI=2,1,0,0,0')]:
            with tempfile.TemporaryDirectory() as temp:
                script = function('_cnmi_fix', 'smsbridge.sh').replace('/tmp/5gmodem', temp) + '''
PORT=/dev/null
_via_mm() { return 1; }
profile_get() { echo 1; }
at_long_busy() { return 1; }
uci() { :; }
logger() { :; }
sms_tool() {
    if [ "$4" = 'AT+CNMI?' ]; then echo "+CNMI: $REPLY"; else echo "$4" >> "$OUT"; fi
}
_cnmi_fix
'''
                out = Path(temp) / 'commands'
                result = shell(script, dict(os.environ, HL_SMS_AT=selected, REPLY=cnmi, OUT=str(out)))
                self.assertEqual(out.read_text().strip() if out.exists() else '', expected, result.stderr)

    def test_ussd_override_is_independent_and_bound_to_its_modem(self):
        source = PREFIX + function('_port', 'ussd.sh') + r'''
tty_usbpath() { echo "$OWNER"; }
_port
'''
        for selected, owner, expected in [('/dev/null', '1-1', '/dev/null'),
                                          ('/dev/null', '2-1', '/dev/zero'),
                                          ('/dev/missing', '1-1', '/dev/zero')]:
            result = shell(source, dict(os.environ, SELECTED=selected, OWNER=owner))
            self.assertEqual(result.stdout.strip(), expected, result.stderr)

    def test_saved_sms_ports_allow_hilink_only_for_hilink_modems(self):
        source = PREFIX + function('is_devpath', 'lib.sh') + '\n' + function('is_smsport', 'lib.sh') + '\nis_smsport "$VALUE"\n'
        for value, kind, expected in [('192.168.8.1', 'hilink', 0), ('hilink', 'hilink', 0),
                                     ('192.168.8.1', 'at', 1), ('999.1.1.1', 'hilink', 1),
                                     ('/dev/ttyUSB0', 'at', 0), ('/dev/ttyUSB0;reboot', 'hilink', 1)]:
            result = shell(source, dict(os.environ, VALUE=value, KIND=kind))
            self.assertEqual(result.returncode, expected, value)


class SmsPageRouting(unittest.TestCase):
    def test_explicit_target_wins_over_global_selection(self):
        src = (SHARE/'smsbridge.sh').read_text().split('_openstick_sms=""')[0]
        src = src.replace('. "$RES/lib.sh" 2>/dev/null', '')
        mock = """
uci() {
    case "$*" in
        *active_modem) echo ccci ;;
        *m_1_1.path) echo 1-1 ;;
    esac
}
"""
        src += 'echo "$_TGT_PATH/$1/$3"\n'
        for args, result in [('target 1-1 send 000 target', '1-1/send/target'),
                             ('send 000 target', 'ccci/send/target')]:
            proc = shell(mock + 'set -- ' + args + '\n' + src)
            self.assertEqual(proc.stdout.strip(), result)
        for args in ('target 2-1 recv', 'target ../bad recv'):
            self.assertNotEqual(shell(mock + 'set -- ' + args + '\n' + src).returncode, 0)
