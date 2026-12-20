"""Both hosts use the actual packaged Dell AT driver and MBIM parser."""
import re
import unittest
from profile_bands import cell_call
from profile_probes import parse_mbim_cells


class Cells(unittest.TestCase):
    def setUp(self):
        self.item = dict(transport='mm', capabilities=['at'], details=dict(profile='usb/413c81d7'))
        self.fw = 'T77W968.F1.0.0.4.9.GC.012'
        self.data = {}
        self.reject = None
        self.commands = []

    def send(self, cmd):
        self.commands.append(cmd)
        if cmd == 'AT+CGMR':
            return self.fw
        if cmd == 'AT+CFUN=1,1':
            return 'OK'
        path = cmd.split('"')[1]
        name = path.split('/')[-1]
        self.assertIn(name, ('pci_lock', 'earfcn_lock'))
        if cmd.endswith(name + '"'):
            return '^EFS: ' + path + ',' + self.data[name] + ',' if name in self.data else 'ERROR'
        if name == self.reject:
            return 'ERROR'
        if cmd.endswith(',0'):
            self.data.pop(name, None)
        else:
            self.data[name] = cmd.split('"')[3]
        return 'OK'

    def call(self, operation):
        return cell_call(self.item, operation, self.send)

    def test_roundtrip(self):
        self.assertEqual(self.call('get'), {'celllock': 'off', 'earfcn_only': 0})
        self.assertEqual(self.call('cell 1900 323'), {'celllock': 'cell 1900 323', 'earfcn_only': 0})
        self.assertEqual(self.data, {'earfcn_lock':'6c,07', 'pci_lock':'6c,07,43,01'})
        self.assertEqual(self.call('off'), {'celllock': 'off', 'earfcn_only': 0})
        self.assertEqual(self.data, {})
        self.assertEqual(self.commands.count('AT+CFUN=1,1'), 2)

    def test_reject_and_rollback(self):
        self.reject = 'pci_lock'
        with self.assertRaises(ValueError):
            self.call('cell 1900 323')
        self.assertEqual(self.data, {})
        self.assertNotIn('AT+CFUN=1,1', self.commands)

    def test_f2_keeps_four_byte_frequency_support(self):
        self.fw = 'T77W968.F2.0.0.0.5.GC.001'
        for pid, only in [('81e6', 1), ('81e4', 0)]:
            self.item['details']['profile'] = 'usb/413c' + pid
            self.assertEqual(self.call('get')['earfcn_only'], only)
            self.call('arfcn 1900')
            self.assertEqual(self.data, {'earfcn_lock': '6c,07,00,00'})
            self.assertEqual(self.call('get')['earfcn_only'], 1)
            self.call('off')
        self.call('cell 1900 0')
        self.assertEqual(self.data['pci_lock'], '6c,07,00,00')
        self.call('off')
        self.assertFalse(self.data)

    def test_guard(self):
        for op in ('cell 1900 504', 'cell 1900 1;AT', 'cell 99999 1'):
            with self.assertRaises(ValueError):
                self.call(op)
        self.fw = 'T77W968.F1.unknown'
        self.assertFalse(self.call('get'))
        self.assertFalse(self.data)
        self.item['details']['profile'] = 'usb/413c81e4'
        self.fw = 'T77W968.F2.0.0.1.0.VF.001'
        self.assertEqual(self.call('get').get('earfcn_only'), 1)
        with self.assertRaises(ValueError):
            self.call('cell 1900 1')
        self.assertFalse(self.data)

    def test_common_quectel(self):
        item = dict(name='RG500Q-EA', transport='mm', capabilities=['at'], details=dict(profile='usb/2c7c0800'))
        current = '0'

        def send(command):
            nonlocal current
            if command == 'at+qnwlock="common/4g"':
                return '+QNWLOCK: "common/4g",' + current
            self.assertIn(command, ('at+qnwlock="common/4g",1,1900,12', 'at+qnwlock="common/4g",0'))
            current = command.split(',', 1)[1]
            return 'OK'

        for op, state in [('get', 'off'), ('cell 1900 12', 'cell 1900 12'), ('off', 'off')]:
            self.assertEqual(cell_call(item, op, send), {'celllock': state})

    def test_mbim(self):
        reply = """LTE Serving cell:
    Cell id: 1234
    EARFCN: 3400
    Physical cell id: 0
    TAC: 10
    RSRP: -91 dBm
    RSRQ: -11 dBm
Neighboring LTE cells: 2
    Cell id: unknown
    EARFCN: 1900
    Physical cell id: 12
    RSRP: -88 dBm
    Cell id: unknown
    EARFCN: 3400
    Physical cell id: 700
    RSRP: -30 dBm
NR serving cell:
    EARFCN: 20
    Physical cell id: 10"""
        serving, others = parse_mbim_cells(reply)
        self.assertEqual(serving, dict(id=1234, pci=0, tac=10, earfcn=3400, rsrp=-91, rsrq=-11))
        self.assertEqual(others, [dict(earfcn=1900, pci=12, rsrp=-88, band='B3')])
        self.assertEqual(parse_mbim_cells('LTE serving cell: n/a'), ({}, []))


class Trials(unittest.TestCase):
    def setUp(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from unittest.mock import patch
        from threading import Lock
        import luci_adapter
        self.api = luci_adapter.LuCIAdapter.__new__(luci_adapter.LuCIAdapter)
        self.api.trials = {}
        self.api.trial_gate = Lock()
        self.api.network_jobs = None
        self.api.trial_rpc = self.rpc
        self.device = dict(transport='mm', capabilities=['at'], details=dict(imei='000000000000000'))
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name)
        source = luci_adapter.RES
        (root / 'lte-earfcn.tsv').symlink_to(source / 'lte-earfcn.tsv')
        script = (source / 'cell-trial.sh').read_text()
        script = script.replace('sleep 1\n', 'sleep 0.001\n').replace('latency=$(ping_ms)', 'latency=30')
        (root / 'cell-trial.sh').write_text(script)
        patched = patch.object(luci_adapter, 'RES', root)
        patched.start()
        self.addCleanup(patched.stop)
        self.calls = []
        self.lock = 'off'
        self.mask = '1 3 7'
        self.error = False

    def rpc(self, key, request):
        request, _, expected = request.partition(' expected ')
        if request.startswith('apply '):
            self.assertEqual(expected, self.lock)
        self.calls.append(request)
        if request == 'identity':
            return 'selected'
        if request == 'sample':
            return '1 1900 12 -84 19 test0 999999999'
        if request == 'lock':
            return self.lock
        if request == 'bands':
            return self.mask
        if request.startswith('mask '):
            self.mask = request[5:]
        elif request.startswith('apply '):
            self.lock = request[6:]
            if self.error and self.lock != 'off':
                raise ValueError('Lost response')
        else:
            raise AssertionError(request)
        return 'ok'

    def scenario(self, mode='scan'):
        from time import sleep
        self.api.trial(self.device, [mode, 'ping', 'band', '1900:12'])
        folder, worker = next(iter(self.api.trials.values()))
        self.addCleanup(folder.cleanup)
        if mode != 'scan':
            for _ in range(250):
                if self.api.trial(self.device, ['status']).splitlines()[0] == mode:
                    break
                sleep(.01)
            self.api.trial(self.device, ['stop'])
        worker.join(timeout=4)
        self.assertFalse(worker.is_alive())
        return self.api.trial(self.device, ['status']).splitlines()

    def test_scan(self):
        state, progress, baseline, sample = self.scenario()
        self.assertEqual(progress, '1/1')
        self.assertEqual(state, 'done')
        self.assertIn('yes 1900 12 -84 19 30', sample)
        self.assertEqual([x for x in self.calls if ' ' in x],
                         ['mask 3', 'apply cell 1900 12', 'apply off', 'mask 1 3 7'])

    def test_cancel(self):
        for mode in ('soft', 'hard'):
            self.assertEqual(self.scenario(mode)[0], 'cancelled')
            self.assertEqual((self.lock, self.mask), ('off', '1 3 7'))

    def test_lost_reply(self):
        self.error = True
        self.assertEqual(self.scenario()[0], 'failed')
        self.assertEqual((self.lock, self.mask), ('off', '1 3 7'))

    def test_ownership_change(self):
        from time import monotonic
        from luci_adapter import LuCIAdapter
        from threading import Lock
        self.api.device_lock = Lock()
        original = self.api.trial_key(self.device)
        for devices, age in [([self.device], 45), ([self.device, self.device], 0),
                             ([dict(self.device, details=dict(imei='123456789012345'))], 0)]:
            self.api.snapshots = devices, monotonic() - age
            with self.assertRaises(ValueError):
                LuCIAdapter.trial_rpc(self.api, original, 'apply off')

    def test_existing_lock(self):
        self.lock = 'cell 3400 1'
        self.assertEqual(self.scenario()[0], 'failed')
        self.assertFalse(any(' ' in x for x in self.calls))

    def test_invalid(self):
        with self.assertRaises(ValueError):
            self.api.trial(self.device, ['scan', 'ping', 'keep', '1900:1;exit'])


class Supplemental(unittest.TestCase):
    def test_mbim_probe(self):
        from test_direct_link import Fake, MBIM, Radio
        from unittest.mock import Mock
        services = "Service: 'basic-connect'\nCIDs: base-stations-info (11)"
        cells = "LTE Serving cell:\n   EARFCN: 1900\n   Physical cell id: 0\n   RSRP: -91 dBm"
        replies = {'--query-subscriber-ready-status': "Ready state: 'initialized'",
                   '--query-register-state': MBIM, '--query-device-services': services,
                   '--ms-query-base-stations-info': cells}
        run = Mock(side_effect=lambda *args, **kw: replies.get(args[4], ''))
        radio = Radio(Fake(), run)
        radio.owned = True
        for _ in range(2):
            data = radio.read()
            self.assertEqual(data['serving_cell']['pci'], 0)
            self.assertEqual(data['band'], 'B3')
        self.assertEqual(sum('--ms-query-base-stations-info' in c.args for c in run.call_args_list), 1)
        self.assertTrue(all('-p' in c.args for c in run.call_args_list))

    def test_no_atr(self):
        from test_direct_link import Fake, Radio
        from unittest.mock import Mock
        from diagnostics import sample
        dev = Fake()
        dev.protocol = 'qmi'
        run = Mock(side_effect=["Registration state: 'not-registered-searching'",
                                "Card state: 'error'\nError: 'no-atr-received'", ''])
        data = Radio(dev, run).read()
        self.assertEqual(data['sim_state'], 'unknown')
        self.assertEqual(sample({}, data, True)['sim_error'], 'no-atr-received')

    def test_serial_mbim(self):
        from diagnostic_system import SystemChecks
        checks = SystemChecks()
        checks.data = lambda *_: {'modem': {'generic': {'primary-port': 'ttyUSB1',
                                'drivers': ['cdc_mbim'], 'state-failed-reason': 'sim-error'}}}
        report = checks.manager(dict(id='mm:/org/freedesktop/ModemManager1/Modem/1',
                                     transport='mm', primary_port='ttyUSB1'))
        self.assertIn('serial port', report['control_warning'])
        self.assertIn('ATR', report['sim_check'])


class DriverCoverage(unittest.TestCase):
    """Exercise inherited OpenWrt drivers without relying on filename suffixes."""
    def setUp(self):
        self.commands = []
        self.active = False
        self.dell = Cells()
        self.dell.setUp()

    def send(self, command):
        self.commands.append(command)
        if command.startswith(('AT^EFS', 'AT+CGMR')):
            return self.dell.send(command)
        if command.startswith('AT+CFUN='):
            return 'OK'
        if command in ('AT^LTE_LOCK?', 'AT+LTE_LOCK?'):
            return command[2:-1] + (': (12,1900)' if self.active else ': ()')
        if command in ('AT^LTE_LOCK=12,1900', 'AT+LTE_LOCK=12,1900', 'AT*CELL=2,3,0,1900,12',
                       'AT^CELLLOCK=1,"03",1,1900,12', 'AT+EMMCHLCK=1,7,0,1900,12,3',
                       'at+qnwlock="common/4g",1,1900,12', 'at+qnwlock="common/lte",2,1900,12'):
            self.active = True
            return 'OK'
        if command in ('AT^LTE_LOCK', 'AT+LTE_LOCK', 'AT*CELL=0', 'AT^CELLLOCK=0', 'AT+EMMCHLCK=0',
                       'at+qnwlock="common/4g",0', 'at+qnwlock="common/lte",0'):
            self.active = False
            return 'OK'
        if command in ('AT^WCDMA_LOCK?', 'AT+WCDMA_LOCK?', 'AT+NR5G_LOCK?', 'AT^NR5G_LOCK?'):
            return 'ERROR'
        responses = {
            'AT+EMMCHLCK?': ('+EMMCHLCK: ', '1,7,0,1900,12,3'),
            'AT*CELL?': ('*CELL: ', '2,3,0,1900,12'),
            'AT^CELLLOCK?': ('^CELLLOCK: ', '1,"03",1,1900,12'),
            'at+qnwlock="common/4g"': ('+QNWLOCK: "common/4g",', '1,1900,12'),
            'at+qnwlock="common/lte"': ('+QNWLOCK: "common/lte",', '2,1900,12')}
        self.assertIn(command, responses)
        prefix, active = responses[command]
        return prefix + (active if self.active else '0')

    def test_catalog(self):
        from profile_audit import profiles
        from profile_catalog import RES
        from profile_runtime import _prepare
        from shutil import which
        from unittest.mock import patch

        def inherited(name):
            text = (RES / 'modemband' / name).read_text()
            if 'getcelllock()' in text:
                return text
            for target in re.findall(r'(?m)^\. "?\$RES/([\w-]+)', text):
                result = inherited(target)
                if result:
                    return result

        # Use a private runtime so simulated CFUN delays don't slow the suite.
        from pathlib import Path
        tree, fields = _prepare.__wrapped__(RES, which('busybox'))
        self.addCleanup(tree.cleanup)
        with (Path(tree.name) / 'framework').open('a') as framework:
            framework.write('\nsleep() { :; }\n')
        runner = patch('profile_runtime._prepare', return_value=(tree, fields))
        runner.start()
        self.addCleanup(runner.stop)
        tested = set()
        for key, name, bands, file in profiles():
            driver = inherited(file) if bands else None
            if not driver:
                continue
            with self.subTest(profile=file):
                self.commands.clear()
                self.dell.fw = ('T77W968.F1.0.0.4.9.GC.012' if key.endswith('81d7')
                                else 'T77W968.F2.0.0.0.5.GC.001')
                item = dict(transport='mm', name=name, capabilities=['at'], details=dict(profile=key))
                view = cell_call(item, 'get', self.send)
                if '_CELLLOCK_WRITEONLY=1' in driver:
                    self.assertFalse(view)
                    with self.assertRaises(ValueError):
                        cell_call(item, 'cell 1900 12', self.send)
                    self.assertFalse(self.commands)
                    continue
                self.assertEqual(view.get('celllock'), 'off')
                op = 'arfcn 1900' if view.get('earfcn_only') else 'cell 1900 12'
                self.assertEqual(cell_call(item, op, self.send, expected='off')['celllock'], op)
                self.assertEqual(cell_call(item, 'off', self.send, expected=op)['celllock'], 'off')
                self.assertFalse(self.active or self.dell.data)
                tested.add(file)
        self.assertGreaterEqual(len(tested), 68)

    def test_qnwlock_lte(self):
        def query(cmd):
            return 'ERROR' if cmd == 'at+qnwlock="common/4g"' else self.send(cmd)
        item = dict(transport='mm', capabilities=['at'], details=dict(profile='usb/2c7c0125'))
        self.assertEqual(cell_call(item, 'cell 1900 12', query)['celllock'], 'cell 1900 12')
        self.assertTrue(self.active)
        self.assertEqual(cell_call(item, 'off', query)['celllock'], 'off')

    def test_changed_lock_and_shared_usb_id(self):
        item = dict(transport='mm', name='RXM-G1', capabilities=['at'], details=dict(profile='usb/05c690d5'))
        self.assertFalse(cell_call(item, 'get', self.send))
        self.assertFalse(self.commands)
        item['name'] = 'T99W175'
        self.active = True
        with self.assertRaises(ValueError):
            cell_call(item, 'off', self.send, expected='cell 3400 1')
        self.assertTrue(self.active)
        self.assertTrue(all(c.endswith('?') for c in self.commands))

    def test_direct_owner_and_web(self):
        from direct_link import Owner
        from direct_fibocom import Fibocom
        from luci_adapter import LuCIAdapter, modem_path
        from types import SimpleNamespace
        from unittest.mock import patch
        from connection import NetworkError
        from profile_catalog import RES
        from profile_runtime import _prepare
        from pathlib import Path
        from shutil import which
        tree, runtime = _prepare.__wrapped__(RES, which('busybox'))
        self.addCleanup(tree.cleanup)
        with (Path(tree.name) / 'framework').open('a') as framework:
            framework.write('\nsleep() { :; }\n')
        dev = SimpleNamespace(id='direct:ttyUSB9', profile='usb/0e8d7127', protocol='fibocom',
                              lease=None, check=lambda: None)
        owner = Owner(dev, Fibocom(dev, self.send))
        self.addCleanup(owner.probes.close)
        owner.publish(dict(transport='direct', primary_port='ttyUSB9', id=dev.id,
                           details=dict(profile=dev.profile, imei='000000000000000'),
                           name='FM350-GL', control='fibocom', sim_state='ready', capabilities=[]))
        api = LuCIAdapter.__new__(LuCIAdapter)
        api.active = modem_path(owner.sample)
        api.snapshots = [owner.sample], owner.sample['at']
        path = 'for=' + api.active
        key = api.trial_key(owner.sample)
        self.assertTrue(key)
        from threading import Lock
        api.device_lock = Lock()
        with patch('profile_runtime._prepare', return_value=(tree, runtime)), patch(
                'direct_client.request', side_effect=lambda port, *a: owner.request(*a)):
            view = api.exec('/usr/share/5gmodem/bands.sh', ['mgmtjson', path])
            self.assertEqual(view['bands']['celllock'], 'off')
            self.assertEqual(api.trial_rpc(key, 'apply cell 1900 12 expected off'), 'cell 1900 12')
            self.assertEqual(api.trial_rpc(key, 'apply off expected cell 1900 12'), 'off')
            self.assertEqual(self.commands.count('AT+CFUN=1'), 2)
            with self.assertRaises(NetworkError):
                owner.request('cell', 'old', ['off', ''])
            with self.assertRaises(ValueError):
                owner.request('cell', dev.id, ['AT+CFUN=0', ''])
            self.assertNotIn('AT+CFUN=0', self.commands)

    def test_restore_radio_on_transport_failure(self):
        def query(cmd):
            self.commands.append(cmd)
            if cmd == 'AT+EMMCHLCK?':
                return '+EMMCHLCK: 0'
            if cmd.startswith('AT+EMMCHLCK=1'):
                raise OSError('lost response')
            return 'OK'
        item = dict(transport='mm', capabilities=['at'], details=dict(profile='usb/0e8d7127'))
        with self.assertRaises((ValueError, OSError)):
            cell_call(item, 'cell 1900 12', query, expected='off')
        self.assertEqual(self.commands[-1], 'AT+CFUN=1')
