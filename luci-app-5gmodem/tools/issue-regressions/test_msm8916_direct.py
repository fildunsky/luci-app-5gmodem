"""Simulate direct MSM8916 control. Never open a modem or change the network."""
import os
import unittest

from test_runtime_audit import SHARE, function, shell


GUARD = '\n'.join(function(name, 'lib.sh') for name in (
    'secname', 'mm_path_matches', '_qmi_target_iface', '_msm8916_qmi_free',
    'qmi_channel_free')).replace('[ -c "$dev" ]', '[ "$dev" = /dev/wwan0qmi0 ]')
MOCK = r"""
_AMP=4080000.remoteproc
_TGT=$_AMP
_vp=05c6:8916
QMI_TARGET_PATH=$_AMP
_QMI8916_PORT=/dev/wwan0qmi0
soc_modem_vidpid() { echo "${SOC-05c6:8916}"; }
soc_modem_node() { echo /sys/platform/4080000.remoteproc; }
readlink() { echo "/sys/platform/${NODE-4080000.remoteproc}/ctrl"; }
active_sec() { echo m_other; }
uci() {
    case "$3" in
      5gmodem.m_4080000_remoteproc.network) echo "${IFACE-mobile}" ;;
      network.mobile.proto) echo "${PROTO-qmi}" ;;
      network.mobile.device) echo "${PORT-/dev/wwan0qmi0}" ;;
      network.other.device) echo /dev/wwan1qmi0 ;;
      network.other.proto) echo qmi ;;
      *) echo other ;;
    esac
}
pidof() { [ -n "$MM" ]; }
mmcli() {
    [ "$MM" != error ] || return 1
    case "$1" in
      -L) echo /org/freedesktop/ModemManager1/Modem/1 ;;
      *) echo "modem.generic.physdev : /sys/platform/$MM"
         echo "modem.generic.ports.value[1] : ${MMPORT-wwan1qmi0} (qmi)" ;;
    esac
}
proto_in() { return 0; }
ubus() { [ "$2" = network.interface.mobile ] || return 1; echo '{"up": true, "pending": false}'; }
jsonfilter() { echo "${PENDING-false}"; }
pgrep() { [ -n "$BUSY" ]; }
_wdm() { echo /dev/wwan0qmi0; }
"""
PROFILE = (SHARE/'modemband/05c68916').read_text().replace(
    '/usr/share/5gmodem/modemswitch.sh', 'switch_mock').replace(
    '[ -c "$_QMI8916_WDM" ]', '[ "$_QMI8916_WDM" = /dev/wwan0qmi0 ]')
RADIO = r"""
_QMI8916_PORT=
QMI_TARGET_PATH=$_AMP
switch_mock() { case "$1" in wdm) _wdm ;; mmindex) echo "$IDX" ;; esac; }
qmicli() { return 1; }
qmicli_p() {
    [ "$1" = "$_QMI8916_PORT" ] && qmi_channel_free || return 1
    case "$2" in
      --dms-get-band-capabilities)
        echo "Bands: 'gsm-900, wcdma-2100, wcdma-900'"
        echo "LTE bands: '1, 3, 5, 8'" ;;
      --nas-get-system-selection-preference)
        echo "Mode preference: '${READBACK-lte}'"
        echo "Band preference: 'wcdma-2100, wcdma-850-us'"
        echo "LTE band preference: '1, 3, 20'" ;;
      --nas-set-system-selection-preference=*)
        echo "$2" >&3; [ -z "$REJECT" ] ;;
      --loc-start) echo loc ;;
      *) return 1 ;;
    esac
}
exec 3>&1
"""


class Direct(unittest.TestCase):
    def run_ash(self, body, **kwargs):
        result = shell(GUARD + '\n' + MOCK + body, dict(os.environ, **kwargs))
        self.assertEqual(result.stderr, '')
        return result

    def test_scoped_gps_only_on_selected_idle_control_port(self):
        gps = RADIO + function('_direct8916', 'gps.sh') + '\n' + function('_q', 'gps.sh') + '\n_q --loc-start'
        for env in ({}, dict(MM='other.remoteproc'), dict(PROTO='qmiraw')):
            self.assertEqual(self.run_ash(gps, **env).stdout.strip(), 'loc')
        for change in (dict(PENDING='true'), dict(PENDING=''), dict(BUSY='yes'),
                       dict(MM='4080000.remoteproc:bam-dmux'), dict(MM='error'),
                       dict(MM='other', MMPORT='wwan0qmi0'), dict(SOC='05c6:0000'),
                       dict(NODE='4080000.remoteproc2'), dict(PORT='/dev/wwan1qmi0'),
                       dict(IFACE=''), dict(PROTO='modemmanager')):
            with self.subTest(change=change):
                self.assertNotEqual(self.run_ash(gps, **change).returncode, 0)
        for port in ('/dev/wwan0qmi0', '/dev/wwan1qmi0', '/dev/cdc-wdm0'):
            self.assertNotEqual(self.run_ash('_QMI8916_PORT=; qmi_channel_free', PORT=port).returncode, 0)

    def profile(self, command, **env):
        return self.run_ash(RADIO + PROFILE + '\n' + command, **env)

    def test_read_only_masks_and_modes(self):
        result = self.profile('echo "$_BAND_MODE_WRITABLE"; getsupportedmodes; getsupportedbands; getbands; getsupportedbands3g; getbands3g; setbands 1')
        self.assertEqual(result.stdout.splitlines(), ['1', '1:Auto 2:3G 4:4G 8:2G', '1 3 5 8', '1 3', '1 8', '1'])
        self.assertNotEqual(result.returncode, 0)

    def test_exact_readback(self):
        for mode, value, valid in [('1', 'umts, gsm, lte', True), ('1', 'gsm, umts', False),
                                   ('1', 'lte, umts, gsm, 5gnr', False), ('1', '', False),
                                   ('4', 'lte', True), ('4', 'umts', False)]:
            result = self.profile('setmode ' + mode, READBACK=value)
            self.assertEqual(result.returncode == 0, valid, (mode, value, result))
            self.assertEqual(result.stdout.count('--nas-set-'), int(bool(value)))
        self.assertNotEqual(self.profile('setmode 4', REJECT='yes').returncode, 0)

    def test_changes_after_snapshot_cancel_write(self):
        for change in ('PENDING=true', 'BUSY=1', 'PORT=/dev/wwan1qmi0', 'MM=4080000.remoteproc'):
            result = self.profile(change + '; setmode 4')
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(result.stdout, '')

    def test_installed_manager_cannot_take_over_or_save_readonly_bands(self):
        source = (SHARE/'bands.sh').read_text()
        start = source.index('if [ "$_BAND_VIA" = "mmcli" ]; then')
        block = source[start:source.index('\nfi\n', start)+4]
        block = block.replace('[ -c "$_QWDM" ]', '[ -n "$_QWDM" ]')
        prefix = '_bs_sec=m_4080000_remoteproc\nModemManager() { :; }\n'
        script = prefix + 'set -- json\n' + block + '\n' + function('_needs_mm_takeover', 'bands.sh')
        result = self.profile(script + '\necho "$_PORT_OK $_BAND_READONLY $_BAND_MODE_WRITABLE"; _needs_mm_takeover', MM='other')
        self.assertEqual(result.stdout.strip(), '1 1 1')
        self.assertNotEqual(result.returncode, 0)
        for args in ('setbands 1', 'setbands3g 1', 'setall lte=1'):
            result = self.profile(prefix + '_SA_LTE=1; set -- ' + args + '\n' + block)
            self.assertEqual(result.returncode, 1)
            self.assertIn('read-only', result.stdout)
