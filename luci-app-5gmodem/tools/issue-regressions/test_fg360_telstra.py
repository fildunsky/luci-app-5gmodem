"""Offline Telstra rpcd and MIPC wrapper contracts. No device or network access."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from test_runtime_audit import SHARE, shell


class Power(unittest.TestCase):
    def test_only_explicit_native_restart(self):
        src = (SHARE/'reboot_modem.sh').read_text()
        branch = src[src.index('if [ "$_rb_am" = ccci ]; then'):src.index('_rb_if=""')]
        with tempfile.TemporaryDirectory() as tmp:
            tool = Path(tmp)/'telstra-power'
            marker = Path(tmp)/'ran'
            tool.write_text(f'#!/bin/sh\necho "$1" > {marker}\n')
            tool.chmod(0o755)
            branch = (branch.replace('. /usr/share/5gmodem/lib.sh', ':')
                      .replace('/usr/sbin/telstra-power', str(tool))
                      .replace('/usr/libexec/telstra/telstra-power', str(tool)))
            for target, port, native, airplane in [('ccci', '', 0, 0), ('', '', 0, 0),
                                                   ('ccci', 'tty', 0, 0), ('ccci', '', 1, 0),
                                                   ('ccci', '', 0, 1)]:
                result = shell(f"""
_fg=1
_rb_am=ccci
MODE=hard
FOR={target}
PORT={port}
fg360_native() {{ return 0; }}
fg360_telstra() {{ return {native}; }}
uci() {{ echo {airplane}; }}
""" + branch, os.environ.copy())
                expected = bool(target and not (port or native or airplane))
                self.assertEqual(json.loads(result.stdout)['success'], expected)
                self.assertEqual(marker.exists(), expected)
                if expected:
                    self.assertEqual(marker.read_text().strip(), 'restart')
                    marker.unlink()


@unittest.skipUnless(shutil.which('ucode'), 'requires ucode with fs')
class Status(unittest.TestCase):
    def setUp(self):
        self.data = dict(modem=dict(sim='READY', antenna='external', firmware='test'),
                         network=dict(mccmnc='25002', act=13, registration='home network'),
                         lte=dict(band='B?', earfcn=1300, pci=0, rsrp=-92.5, rsrq=-10, sinr=14,
                                  rssi=-68, bandwidths=[20, 10], carriers=2),
                         nr=dict(band='n78', arfcn=640000, pci=None, rsrp=-83),
                         cells=[dict(rat='5G', arfcn=640000, pci=123),
                                dict(rat='4G', arfcn=2850, pci=4, rsrp=-94)],
                         wan=dict(up=True, device='ccmni1', uptime=3661, ipv4='192.0.2.1',
                                  rx_bytes=2048, tx_bytes=256),
                         temps=dict(md_rf=39, soc_max=51, nrpa_ntc=34))

    def status(self, device='ccmni1'):
        return json.loads(subprocess.check_output(
            ['ucode', SHARE / 'fg360-telstra.uc', device, '21', '2001:db8::1'],
            input=json.dumps(self.data), text=True, timeout=5))

    def test_nsa(self):
        s = self.status()
        self.assertEqual(s['mode'], '5G NSA | B3 + n78')
        self.assertEqual(s['pband'], 'B3 @ 20 MHz')
        self.assertEqual(s['s1rsrp'], '-83')
        self.assertEqual(s['rsrp'], '-92.5')
        self.assertEqual(s['pci'], '0')
        self.assertNotIn('s1pci', s)
        self.assertEqual(s['neighbors'], [dict(rat='LTE', earfcn='2850', pci='4', rsrp='-94', band='B7')])
        self.assertEqual(s['operator_mnc'], '02')
        self.assertNotEqual(s['operator_name'], '25002')
        self.assertEqual(s['csq'], '21')
        self.assertEqual(s['conn_time'], '0d, 01:01:01')
        self.assertEqual(s['rx'], '2.0 KiB')
        self.assertEqual(s['ipaddr6'], '2001:db8::1')
        self.assertEqual(s['antenna_mode'], 'external')
        self.assertIn('md_rf=39', s['temps'])

    def test_modem_thermal_zones(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            script = root / 'status.uc'
            script.write_text((SHARE / 'fg360-telstra.uc').read_text().replace('/sys/class/thermal/', tmp + '/'))
            for idx, (name, value) in enumerate([('md_4g', '41633'), ('md_5g', '39217'),
                                                  ('rf_ntc', '38000'), ('md_3g', 'invalid'),
                                                  ('pmic_temp', '45102'), ('pmic_vcore', '41000'),
                                                  ('pmic_vproc', '40700'), ('pmic_vgpu', '-127000')]):
                path = root / f'thermal_zone{idx}'
                path.mkdir()
                (path / 'type').write_text(name + '\n')
                (path / 'temp').write_text(value + '\n')
            def read():
                return json.loads(subprocess.check_output(
                    ['ucode', script, 'ccmni1'], input=json.dumps(self.data), text=True, timeout=5))
            self.assertEqual(read()['mtemp'], '39.2 &deg;C')
            self.data.update(nr=None, network=dict(act=7))
            result = read()
            self.assertEqual(result['mtemp'], '41.6 &deg;C')
            self.assertIn('rf_ntc=38', result['temps'])
            self.assertNotIn('md_3g', result['temps'])
            self.assertIn('pmic=45.1', result['temps'])
            self.assertIn('pmic_vcore=41', result['temps'])
            self.assertIn('pmic_vproc=40.7', result['temps'])
            self.assertNotIn('pmic_vgpu', result['temps'])
            (root / 'thermal_zone0/temp').write_text('999999')
            self.assertEqual(read()['mtemp'], '39.0 &deg;C')

    def test_down_wrong_device_and_missing_sim(self):
        self.assertNotIn('ipaddr', self.status('ccmni2'))
        self.data['wan']['up'] = False
        self.data['nr'] = None
        self.data['network']['act'] = 7
        self.assertEqual(self.status()['mode'], 'LTE-A | B3')
        self.assertNotIn('conn_time_sec', self.status())
        self.data['wan']['up'] = True
        for sim in ['SIM NOT INSERTED', 'SIM PIN']:
            self.data['modem']['sim'] = sim
            self.assertFalse({'mode', 'neighbors', 'ipaddr', 'csq', 'operator_name'} & self.status().keys())

    def test_sa_and_empty_rpc(self):
        self.data.update(lte={}, cells=[])
        self.data['network']['act'] = 11
        self.assertEqual(self.status()['mode'], '5G SA | n78')
        self.data = {}
        with self.assertRaises(subprocess.CalledProcessError):
            self.status()


class Controls(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        low = sum(1 << (b - 1) for b in (1, 3, 7, 32))
        high = 1 << (38 - 33)
        self.mask = f'AAAAAAAA BBBBBBBB {low:08X}{high:08X} CCCCCCCCDDDDDDDDEEEEEEEE'
        (self.root / 'mask').write_text(self.mask)
        for f in ('telstra-at', 'telstra-bands'):
            (self.root / f).write_text('''#!/bin/sh
case "$1" in
 AT+ERAT?) echo '+ERAT: 0,0,19' ;;
 AT+EPBSEH?) value=$(tr ' ' ',' < "$ROOT/mask")
    if [ -n "$SHORT" ]; then value=$(echo "$value" | sed 's/00000000,CCCCCCCC/,CCCCCCCC/'); fi
    echo "+EPBSEH: $value" ;;
 *) echo "$*" >> "$ROOT/attempt"
    if [ -z "$IGNORE" ]; then echo "$*" > "$ROOT/mask"; fi ;;
esac
''')
            (self.root / f).chmod(0o755)
        self.script = (SHARE / 'fg360-telstra-bands.sh').read_text()
        for path in ('/usr/sbin/', '/usr/libexec/telstra/', '/tmp/5gmodem/'):
            self.script = self.script.replace(path, str(self.root) + '/')

    def invoke(self, *args, **env):
        return shell('''
uci() {
    case "$2:$3" in
        get:network.wan.proto) echo telstra ;;
        get:network.wan.band_steer) echo "$STEER" ;;
        get:network.wan.band_mask_all) echo "$BASE" ;;
        set:*|commit:*) echo "$*" >> "$ROOT/writes" ;;
    esac
}
ubus() { echo "$*" >> "$ROOT/writes"; echo true; }
jsonfilter() { cat; }
set -- "$ACTION" "$VALUE"
''' + self.script, dict(os.environ, ROOT=str(self.root), ACTION=args[0], VALUE=args[1] if len(args)>1 else '', **env))

    def test_read_apply_restore_and_unsupported(self):
        j = json.loads(self.invoke('mgmtjson').stdout)['bands']
        self.assertEqual(j['enabled'], [1, 3, 7, 32, 38])
        self.assertEqual(j['currentmode'], '19')
        for bad in ['lte=0', 'lte=4', 'lte=1 65', 'sa=78', 'lte=']:
            self.assertTrue(json.loads(self.invoke('setall', bad).stdout)['failed'])
        self.assertFalse((self.root / 'attempt').exists())
        result = json.loads(self.invoke('setall', 'lte=3 38').stdout)
        self.assertTrue(result['id'])
        self.assertEqual(result['applied'], ['lte'])
        self.assertEqual((self.root / 'mask').read_text().strip(), self.mask.replace('80000045', '00000004'))
        self.assertIn('call telstra-cell reconnect', (self.root / 'writes').read_text())
        self.assertEqual(self.invoke('setbands', 'default', BASE=self.mask).returncode, 0)
        self.assertEqual((self.root / 'mask').read_text().strip(), self.mask)

    def test_low_bands_only_short_readback(self):
        result = json.loads(self.invoke('setall', 'lte=7', SHORT='1').stdout)
        self.assertEqual(result['applied'], ['lte'])
        self.assertEqual(self.invoke('getbands', SHORT='1', BASE=self.mask).stdout.strip(), '7')
        self.assertEqual(self.invoke('setbands', 'default', SHORT='1', BASE=self.mask).returncode, 0)
        self.assertEqual((self.root / 'mask').read_text().strip(), self.mask)

    def test_auto_selection_and_failed_readback(self):
        view = json.loads(self.invoke('json', STEER='1').stdout)
        self.assertTrue(view['readonly'] and view['mode_writable'])
        self.assertIn(38, view['enabled'])
        self.assertNotEqual(self.invoke('setbands', '3', STEER='1').returncode, 0)
        self.assertFalse((self.root / 'attempt').exists())
        self.assertNotEqual(self.invoke('setbands', '3', IGNORE='1').returncode, 0)
        self.assertFalse((self.root / 'writes').exists())

    def test_mode_allowlist(self):
        self.assertNotEqual(self.invoke('setmode', '17').returncode, 0)
        self.assertFalse((self.root / 'writes').exists())
        self.assertEqual(self.invoke('setmode', '19').returncode, 0)
        self.assertIn('network.wan.rat_mode=19', (self.root / 'writes').read_text())

    def test_refused_mode_and_malformed_masks_do_not_change_config(self):
        self.assertNotEqual(self.invoke('setmode', '3').returncode, 0)
        self.assertNotIn('rat_mode', (self.root / 'writes').read_text())
        for malformed in ('', self.mask[:-1], self.mask + ' 1', self.mask.replace('45', 'ZZ')):
            (self.root / 'mask').write_text(malformed)
            self.assertNotEqual(self.invoke('setbands', '3').returncode, 0)
        self.assertFalse((self.root / 'attempt').exists())
