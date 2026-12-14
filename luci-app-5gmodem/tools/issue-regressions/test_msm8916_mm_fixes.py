#!/usr/bin/env python3
import os
from pathlib import Path
import tempfile
import unittest

from test_runtime_audit import SHARE, function, shell


MM_PHYSDEV = r'''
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
            + prof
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

    def test_smsbridge_allows_via_mm_without_at_port(self):
        text = (SHARE / 'smsbridge.sh').read_text()
        self.assertIn('if [ -z "$PORT" ] && _via_mm; then\n\tPORT="mm:${_TGT_PATH:-0}"\nfi', text)
        self.assertIn('elif [ -n "$_LIVE_HIT" ]; then _AT_LOCKED=0\nelif _via_mm; then _AT_LOCKED=0', text)
        self.assertIn('if _via_mm; then\n\t\t\t_AT_LOCKED=0\n\t\telif [ -z "$PORT" ]; then', text)

    def test_ussd_mm_downs_up_iface_before_3g_switch_and_restores_first(self):
        text = (SHARE / 'ussd.sh').read_text()
        self.assertIn('ifdown "$MMIF"', text)
        self.assertIn("_mm_restore \"$2\" \"$MMCM\" \"$MMIF\"", text)
        restore_fn = function('_mm_restore', 'ussd.sh')
        self.assertLess(restore_fn.index('--set-allowed-modes'), restore_fn.index('ifup "$_mr_if"'))

    def test_setmodemm_default_retries_after_ifdown_when_busy(self):
        text = (SHARE / 'bands.sh').read_text()
        self.assertIn('if ! _smm_set_dflt && [ -n "$_smm_if" ]; then', text)
        self.assertIn('ifdown "$_smm_if" >/dev/null 2>&1', text)
        self.assertIn('[ -n "$_smm_downed" ] && ifup "$_smm_if"', text)


if __name__ == '__main__':
    unittest.main()
