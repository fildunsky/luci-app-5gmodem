#!/usr/bin/env python3
# A platform modem's ModemManager physdev ends in "<path>:<driver>". mmindex only
# accepted the exact final path component, so the built-in modem was not found
# and the Network page lost the operator, SIM and signal fields ModemManager owns.
import unittest

from test_runtime_audit import function, shell


MMCLI = function('mm_path_matches', 'lib.sh') + r'''
pidof() { return 0; }
mmcli() {
	case "$*" in
	'-L') echo '/org/freedesktop/ModemManager1/Modem/0' ;;
	'-m 0 -K') printf '%s\n' \
		'modem.generic.device : qcom-soc' \
		'modem.generic.physdev : /sys/devices/platform/soc@0/12340000.remoteproc/12340000.remoteproc:bam-dmux' ;;
	esac
}
'''


class MmIndexPhysdevSuffix(unittest.TestCase):
    def run_mmindex(self, path):
        result = shell(MMCLI + function('mm_index_for_path', 'modemswitch.sh')
                       + '\nmm_index_for_path ' + path)
        self.assertEqual((result.returncode, result.stderr), (0, ''))
        return result.stdout.strip()

    def test_stopped_manager_is_not_probed(self):
        result = shell(MMCLI + function('mm_index_for_path', 'modemswitch.sh')
                       + '\npidof() { return 1; }\nmm_index_for_path 12340000.remoteproc')
        self.assertEqual((result.returncode, result.stdout), (1, ''))

    def test_physdev_colon_suffix_matches(self):
        self.assertEqual(self.run_mmindex('12340000.remoteproc'), '0')

    def test_unrelated_physdev_does_not_match(self):
        result = shell(MMCLI + function('mm_index_for_path', 'modemswitch.sh')
                       + '\nmm_index_for_path 12340000.remoteprocX')
        self.assertEqual((result.returncode, result.stderr), (1, ''))
        self.assertEqual(result.stdout, '')

    def test_driver_normalization_keeps_pci_addresses_and_nested_paths(self):
        code = function('mm_path_matches', 'lib.sh') + """
mm_path_matches /sys/devices/pci/0000:01:00.0 0000:01:00.0 || exit 1
mm_path_matches /sys/devices/pci/0000:01:00.0 0000 && exit 2
mm_path_matches /sys/platform/12340000.remoteproc:bam-dmux/other 12340000.remoteproc && exit 3
exit 0
"""
        self.assertEqual(shell(code).returncode, 0)
