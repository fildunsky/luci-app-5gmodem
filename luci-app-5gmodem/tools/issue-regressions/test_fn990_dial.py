"""Simulate the two FN990 WDM compositions without touching live modems."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

from test_runtime_audit import ROOT, SHARE, function, shell


class Fn990Dial(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.usb = self.root / '1-1'
        self.usb.mkdir()
        (self.usb / 'idVendor').write_text('1bc7')
        self.interface = self.root / '1-1:1.2'
        self.node = self.interface / 'usbmisc/cdc-wdm1'
        self.node.mkdir(parents=True)
        for i in ('cdc-wdm0', 'cdc-wdm1'):
            (self.root / i).symlink_to('/dev/null')
        (self.root / 'ctl/cdc-wdm1').mkdir(parents=True)
        (self.root / 'ctl/cdc-wdm1/device').symlink_to(self.interface)
        for handler in ('modemmanager', 'mbim', 'mbimp', 'qmi', 'qmiraw'):
            (self.root / (handler + '.sh')).touch()
        self.env = dict(os.environ, RUN=tmp.name, RES=tmp.name, AMP='1-1',
                        _catalog_dir=str(SHARE / 'modem'))
        self.compose('1071', 'cdc_mbim')

    def compose(self, product, driver):
        (self.usb / 'idProduct').write_text(product)
        link = self.interface / 'driver'
        link.unlink(missing_ok=True)
        link.symlink_to(self.root / driver)

    def simulate(self, source, **env):
        source = source.replace('/sys/bus/usb/devices', '$RUN').replace('/sys/class/usbmisc', '$RUN/ctl')
        source = source.replace('/lib/netifd/proto', '$RUN').replace('/dev/cdc-wdm', '$RUN/cdc-wdm')
        source = source.replace('/dev/${_w', '$RUN/${_w').replace('/usr/share/5gmodem/', '$RUN/')
        return shell('. "$_catalog_dir/catalog.sh"\nlogger() { :; }\n' + source, dict(self.env, **env))

    def select(self, req='auto', saved='', busy='0'):
        source = (SHARE / 'mkiface.sh').read_text()
        select = source[source.index('\n_mki_vp=""'):source.index('\n_MM_WANT=0')]
        (self.root / 'iscompal.sh').write_text('is_compal() { return 1; }')
        inhibit = self.root / 'mm-inhibit.sh'
        inhibit.write_text('#!/bin/sh\necho "$@" >> "$RUN/calls"\nexit "$BUSY"\n')
        inhibit.chmod(0o755)
        result = self.simulate(function('_proto_cls', 'lib.sh') + '\n' + function('proto_in', 'lib.sh') + '''
WANTWDM=/dev/cdc-wdm0
uci() { echo "$SAVED"; }
pidof() { return 0; }
lt4220_legacy_qmi_port() { return 1; }
soc_modem_node() { return 1; }
json() { echo "$1"; }
''' + select + '\necho "$PROTO ${DEV##*/}"', REQ=req, SAVED=saved, BUSY=busy)
        self.assertEqual(result.stderr, '')
        return result.stdout.strip()

    def test_mbim_auto_and_manual_with_and_without_mm(self):
        self.assertEqual(self.select(), 'modemmanager cdc-wdm1')
        self.assertEqual(self.select(saved='qmiraw'), 'modemmanager cdc-wdm1')
        self.assertEqual(self.select('mbimp'), 'mbimp cdc-wdm1')
        self.assertFalse((self.root / 'calls').exists())
        self.assertEqual(self.select('mbim'), 'mbim cdc-wdm1')
        self.assertEqual(self.select(saved='mbim'), 'mbim cdc-wdm1')
        (self.root / 'modemmanager.sh').unlink()
        self.assertEqual(self.select(), 'mbim cdc-wdm1')
        self.assertEqual((self.root / 'calls').read_text().splitlines(), ['handoff 1-1'] * 3)

    def test_qmi_auto_raw_and_explicit_mm(self):
        self.compose('1070', 'qmi_wwan')
        self.assertEqual(self.select(saved='mbimp'), 'qmiraw cdc-wdm1')
        self.assertEqual(self.select(saved='modemmanager'), 'modemmanager cdc-wdm1')
        self.assertEqual(self.select('qmi'), 'qmi cdc-wdm1')
        (self.root / 'qmiraw.sh').unlink()
        self.assertEqual(self.select(), 'qmi cdc-wdm1')

    def test_wrong_protocol_missing_port_and_busy_mm(self):
        for req in ('qmi', 'qmiraw'):
            self.assertIn('requires mbim', self.select(req))
        self.compose('1070', 'qmi_wwan')
        for req in ('mbim', 'mbimp'):
            self.assertIn('requires qmi', self.select(req))
        self.compose('1071', 'qmi_wwan')
        self.assertEqual(self.select(), 'nomodem')
        self.compose('1071', 'cdc_mbim')
        self.node.rmdir()
        self.assertEqual(self.select(), 'nomodem')
        self.assertFalse((self.root / 'calls').exists())
        self.node.mkdir()
        self.assertIn('not released', self.select('mbim', busy='1'))

    def test_mm_slow_to_appear_does_not_trigger_fallback(self):
        source = function('mm_recover_missing', 'mm-inhibit.sh')
        result = self.simulate('''
mmcli() { :; }
pidof() { return 0; }
jsonfilter() { echo 1-1; }
_mm_map_refresh() { :; }
_mm_index_of() { return 1; }
_proto_for_path() { echo modemmanager; }
secname() { echo m_1_1; }
uci() { echo modem; }
mm_auto_allowed() { return 0; }
_mm_excluded() { return 1; }
_mm_ifup_if_down() { echo unexpected; }
logger() { echo "$*"; }
''' + source + '\nmm_recover_missing\nmm_recover_missing\n')
        self.assertEqual((result.stdout, result.stderr), ('', ''))
        self.assertFalse(list(self.root.glob('*.qmihint')))

    def test_handoff_matches_usb_path_even_after_renumbering(self):
        source = '\n'.join(function(name, 'mm-inhibit.sh') for name in
                           ('_mm_map_refresh', '_mm_index_of', '_mm_handoff'))
        for mode, status in [('gone', 0), ('renumbered', 1), ('error', 1), ('probing', 1)]:
            result = self.simulate(source + '''
mmcli() {
    if [ "$1" = -L ]; then
        echo /Modem/12
        if [ ! -f "$RUN/held" ]; then echo /Modem/1
        elif [ "$MODE" = renumbered ]; then echo /Modem/3
        elif [ "$MODE" = error ]; then return 1; fi
    elif [ "$2" = 12 ]; then echo "modem.generic.device : $RUN/1-2"
    else echo "modem.generic.device : $RUN/1-1"; fi
}
_mm_probing() { [ "$MODE" = probing ]; }
_mm_hold() { echo "$1"; touch "$RUN/held"; echo 12345 > "$2"; }
sleep() { :; }
kill() { return 0; }
rm -f "$RUN/held" "$RUN/1-1.pid"
_mm_handoff 1-1
''', MODE=mode)
            self.assertEqual(result.stdout.strip(), str(self.usb))
            self.assertEqual(result.returncode, status, result.stderr)
            self.assertEqual((self.root / '1-1.pid').exists(), status == 0)

    def test_repair_only_for_matching_owner_and_wrong_composition(self):
        action = self.root / 'mkiface.sh'
        action.write_text('#!/bin/sh\necho "$MODEM_PATH $@" >> "$RUN/actions"\n')
        action.chmod(0o755)
        for product, driver, proto, path, expected in (
                ('1071', 'cdc_mbim', 'modemmanager', '1-1', False),
                ('1071', 'cdc_mbim', 'mbim', '1-1', False),
                ('1071', 'cdc_mbim', 'qmiraw', '1-2', False),
                ('1071', 'cdc_mbim', 'qmiraw', '1-1', True),
                ('1070', 'qmi_wwan', 'mbimp', '1-1', True),
                ('1070', 'qmi_wwan', 'qmiraw', '1-1', False)):
            self.compose(product, driver)
            # Use a real sysfs-style interface symlink for device/.. .
            ctl = self.root / 'ctl/cdc-wdm1/device'
            ctl.unlink()
            device = self.usb / '1-1:1.2'
            device.mkdir(exist_ok=True)
            (device / 'driver').unlink(missing_ok=True)
            (device / 'driver').symlink_to(self.root / driver)
            ctl.symlink_to(device)
            calls = self.root / 'actions'
            calls.write_text('')
            result = self.simulate(function('fix_iface_proto', 'msw/iface.sh') + '''
uci() {
    case "$3" in
        network.test.proto) echo "$PROTO" ;;
        network.test.device) echo "$RUN/cdc-wdm1" ;;
        network.test.modem_path) echo "$OWNER" ;;
        *) echo "unexpected uci $*" >&2 ;;
    esac
}
fix_iface_proto test
''', PROTO=proto, OWNER=path)
            self.assertEqual(result.stderr, '')
            self.assertEqual(calls.read_text().strip(), '1-1 test auto' if expected else '', proto)

    def test_owner_set_before_netifd_reload(self):
        source = (SHARE / 'mkiface.sh').read_text()
        block = source[source.index('_mk_set_owner()'):source.index('ubus call network reload', source.index('_mk_set_owner()'))]
        block = block.replace('/var/run/5gmodem-mm-inhibit', '$RUN')
        for proto, exclude in [('modemmanager', '0'), ('mbimp', '0'), ('mbim', '1'), ('qmiraw', '1')]:
            result = self.simulate(function('_proto_cls', 'lib.sh') + '\n' + function('proto_in', 'lib.sh') + '''
uci() { [ "$2" != set ] || echo "$3"; }
MSEC=test
_mki_dial=mbim
MMEXCLARG=1
''' + block, PROTO=proto)
            self.assertEqual(result.stdout.strip(), '5gmodem.test.mm_exclude=' + exclude)

    def test_luci_filters_only_tagged_compositions(self):
        js = (ROOT / 'htdocs/luci-static/resources/view/modem5g/5gdebug.js').read_text()
        block = js[js.index('var protoAvail = {}'):js.index('var m, s, o;', js.index('var protoAvail = {}'))]
        result = subprocess.run(['node', '-e', '''
const uci = {get: () => ''};
for (const mode of ['mbim', 'qmi', '']) {
    const res = {5: ['mbim','mbimp','qmi','qmiraw','modemmanager'].map(name=>({name:name+'.js'})),
                 7:'cdc_mbim', 8:'usb_dial='+mode};
''' + block + '''
    console.log(Object.keys(protoAvail).filter(k=>protoAvail[k]).join(','));
}'''], capture_output=True, text=True, check=True)
        self.assertEqual(result.stdout.splitlines(), ['mbim,mbimp,modemmanager', 'qmi,qmiraw,modemmanager',
                                                      'mbim,mbimp,qmi,qmiraw,modemmanager'])
