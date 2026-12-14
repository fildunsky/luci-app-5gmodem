#!/usr/bin/env python3
import os
from pathlib import Path
import tempfile
import unittest

from test_runtime_audit import SHARE, function, shell


MM_PHYSDEV = function('mm_path_matches', 'lib.sh') + r'''
mmcli() {
	case "$*" in
	'-L') echo '/org/freedesktop/ModemManager1/Modem/0' ;;
	*' -K'|*'-K') printf '%s\n' \
		'modem.generic.device : qcom-soc' \
		'modem.generic.physdev : /sys/devices/platform/soc@0/4080000.remoteproc/4080000.remoteproc:bam-dmux' \
		'modem.generic.model : HMUF02-V5' \
		'modem.generic.current-modes : allowed: 4g; preferred: none' \
		'modem.generic.supported-bands.value[1] : utran-1' \
		'modem.generic.supported-bands.value[2] : utran-8' \
		'modem.generic.supported-bands.value[3] : eutran-1' \
		'modem.generic.supported-bands.value[4] : eutran-3' \
		'modem.generic.current-bands.value[1] : utran-8' \
		'modem.generic.current-bands.value[2] : eutran-3' ;;
	esac
}
'''


class Msm8916MmFixes(unittest.TestCase):
    def test_mobile_mm_idx_matches_physdev_colon_suffix(self):
        src = (
            "CFG=5gmodem\n"
            "uci() { echo 4080000.remoteproc; }\n"
            + MM_PHYSDEV
            + function('_mm_idx', 'mobile.sh')
            + "\n_mm_idx\n"
        )
        r = shell(src)
        self.assertEqual((r.returncode, r.stderr, r.stdout.strip()), (0, '', '0'))

    def test_iface_for_path_strips_physdev_colon_suffix(self):
        src = (
            "uci() {\n"
            "  case \"$*\" in\n"
            "    'show network') echo 'network.modem=interface' ;;\n"
            "    *'network.modem.proto') echo modemmanager ;;\n"
            "    *'network.modem.device') echo qcom-soc ;;\n"
            "  esac\n"
            "}\n"
            "fg360_native() { return 1; }\n"
            "ifup_state_dev() { :; }\n"
            "mmcli() { echo 'modem.generic.physdev : /sys/devices/platform/soc@0/4080000.remoteproc/4080000.remoteproc:bam-dmux'; }\n"
            + function('mm_path_matches', 'lib.sh') + '\n'
            + function('iface_for_path', 'msw/iface.sh')
            + "\niface_for_path 4080000.remoteproc\n"
        )
        r = shell(src)
        self.assertEqual((r.returncode, r.stderr, r.stdout.strip()), (0, '', 'modem'))

    def test_05c68916_profile_reads_mmcli_bands_and_modes(self):
        prof = (SHARE / 'modemband/05c68916').read_text()
        src = (
            "active_modem() { echo 4080000.remoteproc; }\n"
            "uci() { echo HMUF02-V5; }\n"
            + MM_PHYSDEV
            + "mmindex() { echo 0; }\n"
            + prof.replace('/usr/share/5gmodem/modemswitch.sh mmindex', 'mmindex')
            + "\necho \"info=$(getinfo)\"\n"
            + "echo \"lte_sup=$(getsupportedbands)\"\n"
            + "echo \"lte_cur=$(getbands)\"\n"
            + "echo \"g3_sup=$(getsupportedbands3g)\"\n"
            + "echo \"g3_cur=$(getbands3g)\"\n"
            + "echo \"mode=$(getmode)\"\n"
        )
        r = shell(src)
        self.assertEqual(r.returncode, 0, r.stderr)
        lines = dict(line.split('=', 1) for line in r.stdout.strip().splitlines())
        self.assertEqual(lines, {
            'info': 'HMUF02-V5',
            'lte_sup': '1 3',
            'lte_cur': '3',
            'g3_sup': '1 8',
            'g3_cur': '8',
            'mode': '4',
        })

    def simulate(self, body, **options):
        with tempfile.TemporaryDirectory() as work:
            temp = Path(work)
            trace = temp / 'trace'
            trace.touch()
            switch = temp / 'modemswitch.sh'
            switch.write_text('#!/bin/sh\n[ "$*" = "mmindex 4080000.remoteproc" ] && echo "$IDX"\n')
            switch.chmod(0o755)
            helpers = '\n'.join(function(name, 'lib.sh') for name in
                                ('mm_path_matches', 'mm_iface_up_for', 'secname'))
            src = helpers + r'''
CFG=5gmodem
_bs_am=4080000.remoteproc
_bs_sec=m_4080000_remoteproc
active_modem() { echo "$_bs_am"; }
uci() {
    case "$*" in
        *'get 5gmodem.m_4080000_remoteproc.network') echo cellular ;;
        *'get network.cellular.proto') echo modemmanager ;;
        *'get network.cellular.device') echo "$DEVICE" ;;
        *'get 5gmodem.sms.sms_via_mm') echo 1 ;;
        *'get '*) return 1 ;;
        *) echo "$*" >>"$TRACE" ;;
    esac
}
logger() { :; }
note_foreign_uci() { :; }
_st() { :; }
sleep() { :; }
ifstatus() { echo "$UP"; }
jsonfilter() { cat; }
ifdown() { echo "down $1" >>"$TRACE"; }
ifup() { echo "up $1" >>"$TRACE"; }
ubus() { echo reload >>"$TRACE"; }
mmcli() {
    [ "$1 $2" = "-m 0" ] || { echo "wrong modem" >>"$TRACE"; return 1; }
    case "$3" in
        -K)
            printf '%s\n' 'modem.generic.device : qcom-soc' \
                'modem.generic.supported-capabilities.value[1] : gsm-umts, lte' \
                'modem.generic.supported-modes.value[1] : allowed: 3g; preferred: none' \
                'modem.generic.supported-modes.value[2] : allowed: 3g, 4g; preferred: 4g' \
                'modem.generic.supported-bands.value[1] : eutran-3' \
                'modem.generic.supported-bands.value[2] : eutran-1' \
                'modem.generic.supported-bands.value[3] : utran-8' \
                'modem.generic.supported-bands.value[4] : utran-1'
            [ "$STATE" = missing ] && return 0
            echo "modem.generic.current-modes : allowed: $CURRENT; preferred: $PREF"
            if [ -f "$RES/bands" ] && [ "$STATE" != unchanged ]; then
                cat "$RES/bands"
            else
                echo "modem.generic.current-bands.length : 3"
                echo "modem.generic.current-bands.value[1] : egsm"
                echo "modem.generic.current-bands.value[2] : utran-8"
                [ "$STATE" = partial ] && return 0
                echo "modem.generic.current-bands.value[3] : eutran-3"
            fi ;;
        --set-current-bands=*)
            echo "$3" >>"$TRACE"
            echo "${3#*=}" | tr '|' '\n' | awk '{print "modem.generic.current-bands.value[" NR "] : " $1}' >"$RES/bands" ;;
        --set-allowed-modes=*)
            echo "$3 $4" >>"$TRACE"
            [ "$STATE" = timeout ] && { echo timeout >&2; return 1; }
            if [ "$STATE" = busy ] || { [ "$STATE" = retry ] && ! grep -q '^down' "$TRACE"; }; then
                echo 'QMI protocol error: DeviceInUse' >&2
                return 1
            fi ;;
    esac
}
''' + body.replace('/usr/share/5gmodem/modemswitch.sh', '"$RES/modemswitch.sh"')
            env = dict(os.environ, RES=work, TRACE=str(trace), IDX='0', DEVICE='qcom-soc',
                       CURRENT='4g', PREF='none', UP='true', STATE='normal')
            result = shell(src, dict(env, **options))
            self.assertEqual(result.stderr, '', result.stderr)
            return result, [line.strip() for line in trace.read_text().splitlines()]

    def test_mask_replaces_only_requested_technology(self):
        profile = (SHARE / 'modemband/05c68916').read_text()
        for cmd, expected in [('setbands 1', 'eutran-1|egsm|utran-8'),
                              ('setbands3g default', 'utran-1|utran-8|egsm|eutran-3')]:
            result, trace = self.simulate(profile + '\n' + cmd)
            self.assertEqual((result.returncode, trace), (0, ['--set-current-bands=' + expected]))

    def test_band_write_requires_target_and_complete_mask(self):
        profile = (SHARE / 'modemband/05c68916').read_text()
        for options in [dict(IDX=''), dict(STATE='missing'), dict(STATE='partial')]:
            result, trace = self.simulate(profile + '\nsetbands 1', **options)
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(trace, [])
        result, trace = self.simulate(profile + '\nsetbands3g 99')
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(trace, [])
        result, trace = self.simulate(profile + '\nsetbands 1', STATE='unchanged')
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(len(trace), 1)

    def test_profile_only_offers_reported_modes_and_checks_the_change(self):
        profile = (SHARE / 'modemband/05c68916').read_text()
        result, trace = self.simulate(profile + '\ngetsupportedmodes\nsetmode 4')
        self.assertEqual((result.stdout.strip(), trace), ('1:Auto 2:3G', []))
        self.assertNotEqual(result.returncode, 0)
        result, trace = self.simulate(profile + '\nsetmode 2')
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(trace, ['--set-allowed-modes=3g'])

    def test_stale_page_cannot_write_another_modem_by_index(self):
        code = (SHARE / 'bands.sh').read_text()
        start = code.index('if [ "$1" = "mmsetbands" ]; then')
        block = code[start:code.index('\nfi\n', start) + 4]
        block = block.replace('/dev/cdc-wdm*', '"$RES"/wdm*')
        result, trace = self.simulate('BANDS_ACTIVE_MODEM=$_bs_am\nset -- mmsetbands eutran-1 0\n'
                                      + block, IDX='1')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('selected modem changed', result.stdout)
        self.assertEqual(trace, [])

    def auto(self, **options):
        code = (SHARE / 'bands.sh').read_text().split('\n\t"setmodemm")\n', 1)[1]
        code = code.split('\n\t"restorebands")', 1)[0]
        body = '\n'.join(function(f, 'bands.sh') for f in ('_mm_vals', '_mm_narrowed'))
        return self.simulate(body + '\nset -- setmodemm default\ncase "$1" in setmodemm)\n'
                             + code + '\nesac\nwait\n', **options)

    def test_auto_retries_only_on_busy_live_target(self):
        setmode = '--set-allowed-modes=3g|4g --set-preferred-mode=4g'
        result, trace = self.auto(STATE='missing')
        self.assertIn('"error"', result.stdout)
        self.assertEqual(trace, [])
        for options in [dict(STATE='timeout'), dict(STATE='busy', UP='false'),
                        dict(STATE='busy', DEVICE='/sys/devices/usb/1-2')]:
            result, trace = self.auto(**options)
            self.assertIn('"error"', result.stdout)
            self.assertEqual(trace, [setmode])
        result, trace = self.auto(STATE='busy')
        self.assertIn('"error"', result.stdout)
        self.assertEqual(trace, [setmode, 'down cellular', setmode, 'up cellular'])
        result, trace = self.auto(STATE='retry')
        self.assertIn('"result":"ok"', result.stdout)
        self.assertEqual(trace[:3], [setmode, 'down cellular', setmode])
        self.assertEqual(trace[-3:], ['-q commit network', 'reload', 'up cellular'])

    def test_ussd_restores_only_previous_state_even_on_exit(self):
        body = '\n'.join(function(f, 'ussd.sh') for f in ('_mm_switch_3g', '_mm_restore'))
        body += '\nMMPATH=$_bs_am\nMMID=0\n_mm_switch_3g\nexit 1\n'
        for options in [dict(STATE='missing'), dict(IDX='1')]:
            _, trace = self.simulate(body, **options)
            self.assertEqual(trace, [])
        commands = ['--set-allowed-modes=3g', '--set-allowed-modes=3g|4g --set-preferred-mode=4g']
        for up in ['true', 'false']:
            _, trace = self.simulate(body, UP=up, CURRENT='3g, 4g', PREF='4g')
            self.assertEqual(trace, ['down cellular', *commands, 'up cellular'] if up == 'true' else commands)

    def test_sms_without_tty_uses_saved_path_for_send_and_retry(self):
        funcs = ('_active_is_mm', '_via_mm', '_smstool', '_send_one', '_q_enqueue',
                 '_norm_num',)
        body = '\n'.join(function(f, 'smsbridge.sh') for f in funcs)
        sms = (SHARE / 'smsbridge.sh').read_text()
        body += sms[sms.index('\n_q_send_one() {'):sms.index('\n_send_pdu() {')]
        routing = sms.split('\n_MM_PORT=""\n', 1)[1]
        routing = routing.split('\n_SMS_SIM_ONLY=', 1)[0]
        body += r'''
_TGT_PATH=$_bs_am
_TGT_SEC=$_bs_sec
SMSQ_MAX_TRIES=3
SMSQ_MAX_AGE=90
SMSQ_DIR=$RES
printf '#!/bin/sh\nexit 1\n' >"$RES/sms_tool_mm"
chmod +x "$RES/sms_tool_mm"
_sms_run() {
    [ "$2" = "$RES/sms_tool_mm" ] && [ "$5" = send ] || return 1
    echo "$1 $MM_MODEM_PATH $4" >>"$TRACE"
    return "$RC"
}
_port_is_mm() { echo registry >>"$TRACE"; return 1; }
_send_pdu() { echo AT >>"$TRACE"; return 1; }
BOX=send
PORT=
''' + routing + r'''
[ "$(_smstool)" = "$RES/sms_tool_mm" ] || exit 1
RC=124
_send_one "$PORT" +0000 example
[ "$?" = 4 ] || exit 1
RC=0
_send_one "$PORT" +0000 example || exit 1
_q_enqueue +0000 example "$PORT" || exit 1
_TGT_PATH=1-2
MM_MODEM_PATH=1-2
_q_send_one "$SMSQ_DIR"/*.sms || exit 1
set -- "$SMSQ_DIR"/*.sms
[ ! -f "$1" ]
'''
        result, trace = self.simulate(body)
        self.assertEqual(result.returncode, 0)
        self.assertEqual(trace, [f'{t} 4080000.remoteproc mm:4080000.remoteproc' for t in (20, 20, 60)])

    def test_missing_sms_target_never_falls_back_to_any(self):
        code = (SHARE / 'sms_tool_mm').read_text().split('\nMMIDX=', 1)[1].split('\nsms_index()', 1)[0]
        result, trace = self.simulate('\nMM_MODEM_PATH=1-2\nMMIDX=' +
                                      code.replace('>&2', '>/dev/null') + '\necho "$MMIDX"')
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual((trace, result.stdout), ([], ''))


if __name__ == '__main__':
    unittest.main()
