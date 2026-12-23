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

    def test_act13_without_serving_nr(self):
        for nr in (None, {}, dict(rsrp=None, band='n?', arfcn=None)):
            self.data['nr'] = nr
            self.data['lte']['carriers'] = 1
            self.assertEqual(self.status()['mode'], 'LTE | B3')
            self.data['lte']['carriers'] = 2
            self.assertEqual(self.status()['mode'], 'LTE-A | B3')

    def test_utran_ignores_stale_lte(self):
        for act in (2, 4, 5, 6):
            self.data['network']['act'] = act
            result = self.status()
            self.assertEqual(result['mode'], '3G')
            self.assertNotIn('pband', result)
            self.assertNotIn('s1band', result)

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
        self.script = (SHARE / 'fg360-telstra-bands.sh').read_text().replace('/usr/share/5gmodem/fg360-radio.sh', str(SHARE / 'fg360-radio.sh'))
        for path in ('/usr/share/5gmodem/fg360-mipc', '/usr/sbin/', '/usr/libexec/telstra/', '/tmp/5gmodem/'):
            self.script = self.script.replace(path, str(self.root) + ('/fg360-mipc' if path.endswith('fg360-mipc') else '/'))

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
jsonfilter() {
    if [ "$#" -gt 2 ]; then cat; return; fi
    case "$2" in
        @.up) cut -d' ' -f1 ;;
        @.l3_device) cut -d' ' -f4 ;;
        *) cat ;;
    esac
}
set -- "$ACTION" "$VALUE"
''' + self.script, dict(os.environ, ROOT=str(self.root), ACTION=args[0], VALUE=args[1] if len(args)>1 else '', **env))

    def test_read_apply_restore_and_unsupported(self):
        j = json.loads(self.invoke('mgmtjson').stdout)['bands']
        self.assertEqual(j['enabled'], [1, 3, 7, 32, 38])
        self.assertEqual(j['currentmode'], '19')
        self.assertEqual([m['label'] for m in j['modes']], ['Auto','3G','4G','4G+5G','5G'])
        self.assertIn('1:3G', self.invoke('getsupportedmodes').stdout.split())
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

    def test_radio(self):
        helper = self.root/'fg360-mipc'
        helper.write_text(r'''#!/bin/sh
echo "$1" >> "$ROOT/trace"
case "$1" in
 radio-version) echo 1; exit ;;
 'AT+EMMCHLCK?') echo "+EMMCHLCK: $(cat "$ROOT/cell")" ;;
 AT+EMMCHLCK=*) [ -n "$IGNORE" ] || echo "${1#*=}" > "$ROOT/cell" ;;
 'AT+E5GOPT?') printf '+E5GOPT: %s\r\n' "$(cat "$ROOT/arch")" ;;
 AT+E5GOPT=*) [ -n "$IGNORE" ] || echo "${1#*=}" > "$ROOT/arch" ;;
 'AT+EFMAXPWR?') echo '+EFMAXPWR: 1,(),()'; echo '+EFMAXPWR: 4,(),()'
    echo "+EFMAXPWR: 7,(77,78),(184,$(cat "$ROOT/dbm"))" ;;
 'AT+EFMAXPWR=7,2,77,78,184,208,1') [ -n "$IGNORE" ] || echo 208 > "$ROOT/dbm" ;;
 'AT+EDMFAPP=6,4') echo '+EDMFAPP: 6,4,"LTE PCC",1,10,100,5'
    [ -n "$LTE" ] || echo '+EDMFAPP: 6,4,"NR PCC",78,10,640000,11' ;;
 *) exit 2 ;;
esac
echo OK
''')
        helper.chmod(0o755)
        (self.root/'cell').write_text('0')
        (self.root/'arch').write_text('5')
        (self.root/'dbm').write_text('184')
        def run(*cmd, **env):
            prefix = "set -- " + ' '.join(cmd) + '\n'
            before = self.script
            self.script = prefix + before
            try:
                return self.invoke('unused', **env)
            finally:
                self.script = before
        view = json.loads(run('json').stdout)
        self.assertEqual((view['celllock'],view['mode5g']), ('off','nsa'))
        self.assertTrue(view['select5g'])
        for cmd in [('setcelllock','cell','46590','22'), ('setcelllock','cell','1200','504'),
                    ('set5gmode','9'), ('settxpower','78','40')]:
            self.assertNotEqual(run(*cmd).returncode,0)
        self.assertNotEqual(run('setcelllock','cell','1200','22',IGNORE='1').returncode,0)
        self.assertEqual(run('setcelllock','cell','1200','22').returncode,0)
        self.assertEqual(run('getcelllock').stdout.strip(),'cell 1200 22')
        self.assertNotEqual(run('setcelllock','off',CELL_TRIAL_OWNER='1',CELL_TRIAL_EXPECTED='cell 1200 21').returncode,0)
        self.assertEqual(run('setcelllock','off').returncode,0)
        (self.root/'cell').write_text('1,11,0,640000,1')
        self.assertNotEqual(run('setcelllock','off').returncode,0)
        self.assertNotEqual(run('setcelllock','cell','1200','22').returncode,0)
        self.assertNotEqual(run('set5gmode','sa',IGNORE='1').returncode,0)
        for mode in ('sa','sa+nsa','nsa'):
            self.assertEqual(run('set5gmode',mode).returncode,0)
            self.assertEqual(run('get5gmode').stdout.strip(),mode)
        self.assertNotEqual(run('set5gmode','sa',STEER='1').returncode,0)
        self.assertEqual(json.loads(run('txpowerjson').stdout)['current_nr_bands'],[78])
        self.assertNotEqual(run('settxpower','78','26',LTE='1').returncode,0)
        self.assertNotIn('AT+EFMAXPWR=', (self.root/'trace').read_text())
        self.assertNotEqual(run('settxpower','78','26',IGNORE='1').returncode,0)
        self.assertEqual(run('settxpower','78','26').returncode,0)
        self.assertFalse((self.root/'writes').exists())

    def test_temporary_3g(self):
        self.script = (self.script.replace('/sys/class/net/', str(self.root)+'/')
                       .replace(' -lt 35 ', ' -lt 0 '))
        for name, body in {
            'telstra-at': """
case "$1" in
 AT+ERAT?) echo "+ERAT: 13,0,$(cat "$ROOT/rat"),0,0" ;;
 AT+CREG?) echo '+CREG: 0,1' ;;
 AT+COPS?) if [ "$(cat "$ROOT/rat")" = 1 ]; then echo "+COPS: 0,2,00000,${ACT:-2}"; else echo '+COPS: 0,2,00000,13'; fi ;;
esac""",
            'fg360-mipc': 'echo submit >> "$ROOT/trace"; echo OK; exit "${RESULT:-0}"',
        }.items():
            f = self.root/name
            f.write_text('#!/bin/sh\n'+body+'\n')
            f.chmod(0o755)
        (self.root/'ccmni1').mkdir()
        (self.root/'ccmni1/operstate').write_text('down')
        self.script = """
sleep() { :; }
ifstatus() { echo 'true false true ccmni1'; }
timeout() {
    echo "$4" >> "$ROOT/trace"
    [ "$4" != "$FAIL" ] || return 1
    echo "$4" > "$ROOT/rat"
}
""" + self.script
        for args, code, steps in [
                ({}, 0, ['1','submit','19']),
                (dict(ACT='13'), 31, ['1','19']),
                (dict(FAIL='1'), 30, ['1','19']),
                (dict(RESULT='75'), 75, ['1','submit','19']),
                (dict(FAIL='19'), 32, ['1','submit','19','19'])]:
            (self.root/'rat').write_text('19')
            (self.root/'trace').write_text('')
            (self.root/'writes').write_text('')
            result = self.invoke('ussd3g', **args)
            self.assertEqual(result.returncode, code, result.stderr)
            self.assertEqual((self.root/'trace').read_text().splitlines(), steps)
            writes = (self.root/'writes').read_text()
            self.assertNotIn('commit', writes)
            if code != 32:
                self.assertIn('network.interface.wan up', writes)
        (self.root/'rat').write_text('1')
        (self.root/'trace').write_text('')
        self.assertEqual(self.invoke('ussd3g').returncode, 0)
        self.assertEqual((self.root/'trace').read_text().splitlines(), ['submit'])
        self.assertEqual(self.invoke('setmodelive','3').returncode,0)
        self.assertNotIn('commit', (self.root/'writes').read_text())
        self.assertEqual(self.invoke('setmode','1').returncode,0)
        self.assertIn('network.wan.rat_mode=1', (self.root/'writes').read_text())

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
