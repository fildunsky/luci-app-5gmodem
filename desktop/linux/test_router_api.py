"""USB router enrollment, per-browser permissions and the OpenWrt CGI."""
import json
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from radio_common import RES
from web_modems import USBPanel
from web_peer import RouterSession, BIN


class PairTest(unittest.TestCase):
    def setUp(self):
        self.panel = USBPanel('1-1', '1', '0525:a4a1', 'usb0', '192.0.2.1', 'cdc_ncm')
        self.native = Mock()
        self.native.modem.return_value = {'id': self.panel.key}
        self.native.modems.return_value = [dict(path=self.panel.key, tty=[])]
        self.native.features.provider.web.device.return_value = SimpleNamespace(panel=self.panel)

    @patch('web_peer.Panel')
    def test_paired_overview_reads_only_this_sessions_cache(self, panel):
        state = dict(present=True, connected=True, model='Fixture', operator='Fixture LTE')
        panel.return_value.device = self.panel.number
        panel.return_value.request.side_effect = [{}, dict(modem=state)]
        client = RouterSession(self.native, self.panel, record=dict(
            certificate='fixture', password='x'*32, id='0'*16))
        source = SimpleNamespace(panel=self.panel)
        self.native.features.provider.web.modems = {client.path: source}
        self.native.overview.side_effect = lambda: [dict(path=client.path, modem='Router', age='2'),
                                                   dict(path='other', modem='Other', age='1')]
        first, second = client.overview()
        self.assertEqual((first['operator_name'], first['modem']), ('Fixture LTE', 'Fixture'))
        self.assertNotIn('operator_name', second)
        source.panel = None
        self.assertNotIn('operator_name', client.overview()[0])
        self.assertEqual(panel.return_value.request.call_count, 2)
        self.native.exec.assert_not_called()

    @patch('web_peer.Panel')
    def test_history_does_not_mix_usb_and_wan_counters(self, panel):
        api = panel.return_value
        api.device = self.panel.number
        sample = ['32', '512B', '256B', '40']
        api.request.side_effect = [{}, dict(modem=dict(present=True, model='Fixture')),
                                   dict(rows=[[10] + ['-']*7 + [[], sample.copy()]])]
        client = RouterSession(self.native, self.panel, record=dict(
            certificate='fixture', password='x'*32, id='0'*16))
        rows = client.exec(BIN+'5gmodem.sh', ['hist'])
        self.assertEqual(rows[0][9], ['32', '-', '-', '40'])

    @patch('web_peer.Panel')
    def test_paired_uplink_identity_is_local_to_usb_interface(self, panel):
        state = dict(present=True, model='Fixture', operator='Fixture LTE')
        panel.return_value.device = self.panel.number
        panel.return_value.request.side_effect = [{}, dict(modem=state)]
        client = RouterSession(self.native, self.panel, record=dict(
            certificate='fixture', password='x'*32, id='0'*16))
        item = self.native.modem.return_value
        item.update(connection=dict(interface='usb0'), name='5gmodem USB')
        initial = [dict(type='modem', iface='usb0', label='5gmodem USB', sub='usb0', metric=90),
                   dict(type='modem', iface='usb1', label='Other'), dict(visibility=True)]
        self.native.exec.side_effect = lambda *_: [r.copy() for r in initial]
        self.assertEqual(client.modems()[0]['operator'], 'Fixture LTE')
        for action in ('list', 'visibility'):
            rows = client.exec(BIN+'netpri.sh', [action])
            self.assertEqual(rows[0], dict(initial[0], label='Fixture LTE', sub='Fixture'))
            self.assertEqual(rows[1:], initial[1:])
        state['sim_state'] = 'absent'
        self.assertEqual(client.exec(BIN+'netpri.sh', ['list'])[0]['label'], 'Fixture')
        self.native.features.provider.web.device.return_value = SimpleNamespace(panel=None)
        self.assertEqual(client.exec(BIN+'netpri.sh', ['list']), initial)
        self.assertEqual(panel.return_value.request.call_count, 2)

    @patch('web_peer.Panel')
    def test_only_enrolled_usb_device_receives_login(self, panel):
        with patch('web_peer.router_certificate', return_value=None), self.assertRaises(ValueError):
            RouterSession(self.native, self.panel, 'x' * 32)
        panel.assert_not_called()
        panel.return_value.device = '2'
        with patch('web_peer.router_certificate', return_value='fixture'), self.assertRaises(ValueError):
            RouterSession(self.native, self.panel, 'x' * 32)
        panel.return_value.request.assert_not_called()

    @patch('web_peer.Panel')
    def test_paired_metrics_extend_public_telemetry_without_replacing_usb_link(self, panel):
        api = panel.return_value
        api.device = self.panel.number
        api.request.side_effect = [{}, dict(modem=dict(present=True, connected=True, technology='lte',
                                                       model='Radio', signal=68, at_supported=False),
                                            qmi=dict(rssi=-75, csq=19, rxdiv='2rx', pci=0, band='B3',
                                                     rx_chains=[dict(port=1, rsrp=-92.4, rsrq=-12)],
                                                     neighbors=[dict(pci=14, rsrp=-85)]),
                                            bearer=dict(connected=True, ipv4='192.0.2.3', duration=100))]
        self.native.exec.return_value = dict(path=self.panel.key, iface='usb0', modem='Fixture',
                                             ipaddr='192.0.2.2', mode='LTE | B3', csq='', rssi='')
        client = RouterSession(self.native, self.panel, record=dict(certificate='fixture', password='x'*32,
                                                                   id='0'*16))
        row = client.exec(BIN+'5gmodem.sh', ['cached', '5'])
        self.assertEqual((row['csq'], row['rssi'], row['antports']), ('19', '-75', '1:-92.4:-12:'))
        self.assertEqual((row['iface'], row['ipaddr'], row['modem']), ('usb0', '192.0.2.2', 'Fixture'))
        self.assertEqual((row['pci'], row['neighbors'][0]['pci'], row['conn_time_sec']), ('0','14',100))
        for model, expected in [('Radio', 'Radio'), ('0', '5gmodem USB')]:
            self.native.exec.return_value = dict(path=self.panel.key, usb_private=True, modem='5gmodem USB')
            client.remote.data['modem']['model'] = model
            self.native.modems.return_value = [dict(path=self.panel.key, model='5gmodem USB')]
            self.assertEqual(client.modems()[0]['model'], expected)
            self.assertEqual(client.exec(BIN+'5gmodem.sh', ['cached'])['modem'], expected)

    @patch('web_peer.router_certificate', return_value='fixture')
    @patch('web_peer.Panel')
    def test_sms_scope_and_modem_switch(self, panel, _):
        api = panel.return_value
        api.device = '1'
        def rpc(name, data=None):
            if name == 'login':
                return {}
            if name == 'status':
                return {'modem': {'present': True, 'model': 'Example', 'at_supported': False}}
            if name == 'sms':
                return [dict(id='1', text='Fixture', number='000', storage='sim')]
            raise AssertionError(name)
        api.request.side_effect = rpc
        paired = RouterSession(self.native, self.panel, 'x' * 32)
        self.assertIn('read-only: 1', paired.exec(BIN+'smsbridge.sh', ['status']))
        self.assertEqual(paired.exec(BIN+'smsbridge.sh', ['recv'])['msg'][0]['content'], 'Fixture')
        self.assertEqual(paired.modems()[0]['tty'], [])
        for cmd, args in [('smsbridge.sh', ['send', '000', 'Fixture']), ('smsbridge.sh', ['delete-start', '1']),
                          ('atcmd.sh', [paired.port, 'AT', '5'])]:
            with self.assertRaises(ValueError):
                paired.exec(BIN+cmd, args)
        self.native.modem.return_value = {'id': 'mm:1'}
        paired.exec(BIN+'smsbridge.sh', ['recv'], {'SMS_MODEM': 'mm_1'})
        self.native.exec.assert_called_once_with(BIN+'smsbridge.sh', ['recv'], {'SMS_MODEM': 'mm_1'})
        self.native.modem.return_value = {'id': self.panel.key}
        self.native.features.provider.web.device.return_value = SimpleNamespace(panel=None)
        with self.assertRaises(ValueError):
            paired.exec(BIN+'smsbridge.sh', ['recv'])


@unittest.skipUnless(shutil.which('ucode'), 'ucode required')
class RouterCGITest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        # Keep the actual request validation and dispatch. Only replace system
        # files, the unavailable host digest module and the physical MM calls.
        stub = "const sha256 = s => substr(hexenc(s) + sprintf('%064d',0), 0, 64);"
        def source(name):
            return (RES / name).read_text().replace("const sha256 = require('digest').sha256;", stub)
        cgi = source('usb-api.uc').replace('/var/run/5gmodem-api/', './').replace(
            '/etc/5gmodem/usb-api/peer.json', 'peer.json').replace('/proc/net/arp', 'arp').replace(
            '/sys/class/net/', './')
        (self.folder / 'api.uc').write_text(cgi)
        pair = source('usb-pair.uc').replace('/var/run/5gmodem-api/', './').replace(
            '/etc/5gmodem/usb-api/', './')
        (self.folder / 'usb-pair.uc').write_text(pair)
        (self.folder / 'control.uc').write_text(source('usb-control.uc'))
        (self.folder / 'cert.der').write_bytes(b'fixture certificate')
        (self.folder / 'usb-fields.uc').write_text(source('usb-fields.uc'))
        mm = source('usb-mm.uc')
        mm = mm[:mm.index('function mm(')] + r"""
function mm(args, raw) {
    let path = '/org/freedesktop/ModemManager1/Modem/1';
    if (args == '-L') return { 'modem-list': [path] };
    if (args == '-m 1') return { modem: { 'dbus-path': path, '3gpp': {}, generic: json(fs.readfile('radio')) } };
    let matchset = match(args, /^-m 1 --set-current-bands='([a-z0-9|-]+)'$/);
    if (!matchset) die('Unexpected command');
    let radio = json(fs.readfile('radio'));
    if (!fs.access('stale')) radio['current-bands'] = split(matchset[1], '|');
    fs.writefile('radio', sprintf('%J', radio));
}
""" + mm[mm.index('function number('):]
        mm = mm.replace('/tmp/5gmodem/metrics_', './metrics_').replace('/proc/uptime', './uptime')
        mm = mm.replace('SW_BG=1 /usr/share/5gmodem/5gmodem.sh', 'true')
        (self.folder / 'usb-mm.uc').write_text(mm)
        (self.folder / 'usb-native.uc').write_text(source('usb-native.uc').replace('/usr/share/5gmodem/', './'))
        self.password = 'x' * 32
        (self.folder / 'peer.json').write_text(json.dumps({'address': '192.0.2.1', 'usb': 'usb0',
            'digest': self.password.encode().hex()}))
        self.radio = self.folder / 'radio'
        self.original = ['egsm', 'utran-1', 'utran-8', 'eutran-1', 'eutran-3', 'ngran-78']
        self.radio.write_text(json.dumps({'device': '000.remoteproc', 'sim': '1',
            'current-bands': self.original, 'supported-bands': self.original, 'signal-quality': {'value': 70}}))
        (self.folder / 'arp').write_text('192.0.2.2 0x1 0x2 02:00:00:00:00:01 * br-lan\n')
        br = self.folder / 'br-lan/brif/usb0'
        br.mkdir(parents=True)
        (br / 'port_no').write_text('0x1\n')
        self.fdb = self.folder / 'br-lan/brforward'
        self.fdb.write_bytes(bytes.fromhex('02000000000101000000000000000000'))
        self.cookie = ''

    def request(self, route, data=None, code=200, **extra):
        body = json.dumps(data) if data is not None else ''
        env = dict(HOME=str(Path.home()), REMOTE_ADDR='192.0.2.2', SERVER_ADDR='192.0.2.1', HTTPS='on',
                   REQUEST_METHOD='POST' if body else 'GET', REQUEST_URI='/api/'+route,
                   HTTP_COOKIE=self.cookie, HTTP_HOST='192.0.2.1:9443', HTTP_ORIGIN='https://192.0.2.1:9443',
                   CONTENT_TYPE='application/json', CONTENT_LENGTH=str(len(body)))
        result = subprocess.run([shutil.which('ucode'), 'api.uc'], cwd=self.folder, input=body,
                                text=True, capture_output=True, env={**env, **extra}, timeout=5)
        self.assertEqual(result.returncode, 0, result.stderr)
        headers, payload = result.stdout.split('\n\n')
        self.assertTrue(headers.startswith('Status: ' + str(code)), headers.splitlines()[0])
        if 'Set-Cookie: ' in headers:
            self.cookie = headers.split('Set-Cookie: ')[1].split(';')[0]
        return json.loads(payload)

    def test_usb_only_auth_csrf_and_logout(self):
        self.request('history', code=401)
        self.request('sms', code=401)
        self.request('session', code=403, HTTPS='off')
        self.request('login', {'login':'root','password':'y'*32}, 401)
        data = self.request('login', {'login':'root','password':self.password})
        self.assertTrue(self.request('session')['authenticated'])
        self.request('history', code=404)
        self.request('bands', {'lte':'1'}, 403)
        self.request('at', {'command':'AT','_csrf':data['csrf']}, 409)
        self.request('sms/delete', {'_csrf':data['csrf']}, 404)
        self.request('logout', {'_csrf':data['csrf']})
        self.request('status', code=401)
        self.fdb.write_bytes(bytes.fromhex('02000000000102000000000000000000'))
        self.request('session', code=403)

    def admin(self, *args):
        return json.loads(subprocess.check_output(['ucode', 'control.uc', *args], cwd=self.folder))

    def test_onetime_code_replay_rotation_and_revoke(self):
        old = self.admin('issue')['code']
        code = self.admin('issue')['code']
        self.request('pair', {'code':old[-8:]}, 403)
        self.request('pair', {'code':code[-8:]}, 403, HTTPS='off')
        pair = self.request('pair', {'code':code[-8:], 'name':'Linux'})
        self.request('pair', {'code':code[-8:]}, 403)
        self.assertIn(dict(id=pair['id'], name='Linux'), self.admin('list'))
        self.admin('revoke', 'legacy')
        self.request('login', {'login':'root','password':self.password}, 401)
        self.request('login', dict(pair, login='root'))
        self.assertTrue(self.request('session')['authenticated'])
        self.admin('revoke', pair['id'])
        self.request('sms', code=401)
        self.request('login', dict(pair, login='root'), 401)

    def test_code_attempt_limit_and_timeout(self):
        code = self.admin('issue')['code']
        for _ in range(5):
            self.request('pair', {'code':'bad'}, 403)
        self.request('pair', {'code':code[-8:]}, 403)
        code = self.admin('issue')['code']
        file = self.folder / 'pending'
        file.write_text(json.dumps({**json.loads(file.read_text()), 'until':0}))
        self.request('pair', {'code':code[-8:]}, 403)

    def test_only_fresh_matching_radio_reaches_linux_and_openwrt(self):
        from openstick import peer_radio
        radio = json.loads(self.radio.read_text())
        radio.update({'physdev':'/sys/devices/platform/000.remoteproc', 'equipment-identifier':'000000000000000',
                      'state':'connected', 'access-technologies':['lte']})
        self.radio.write_text(json.dumps(radio))
        (self.folder/'uptime').write_text('140.1 200.0')
        (self.folder/'metrics_000_remoteproc_.stamp').write_text('135')
        snapshot = self.folder/'metrics_000_remoteproc_.json'
        row = dict(path='000.remoteproc', imei='000000000000000', phone='private', csq='19',
                   rssi='-74', rsrp='-99', rsrq='-7', sinr='0', pci='0', tac_dec='12',
                   pband='B3 (1800 MHz)', antports='0:-99.4:-7 1:-100.5:-9.1', rxdiv='2rx',
                   temps='pmic=44.5', mtemp='44 &deg;C', conn_time_sec='170',
                   neighbors=[dict(pci='11', band='B3', earfcn='1200', rsrp='-80', extra='private')])
        snapshot.write_text(json.dumps(row))
        self.request('login', dict(login='root',password=self.password))
        result = self.request('status')
        self.assertNotIn('private', json.dumps(result))
        self.assertNotIn('imei', result['modem'])
        self.assertEqual(result['bearer']['duration'], 170)
        self.assertIn(dict(name='PMIC', celsius=44.5), result['temperatures'])
        linux = peer_radio(result)['metrics']
        owrt = json.loads(subprocess.check_output(['ucode', str(RES/'openstick-api.uc'), 'snapshot'],
                                                  input=json.dumps(result).encode()))
        for sample in (linux, owrt):
            self.assertEqual((sample['csq'],sample['rssi'],sample['sinr']), ('19','-74','0'))
            self.assertEqual(sample['antports'], '1:-99.4:-7: 2:-100.5:-9.1:')
            self.assertEqual(sample['rxdiv'], '2rx')
            self.assertEqual(sample['neighbors'][0]['pci'], '11')
        for options in [dict(imei='123456789012345'),dict(path='1-1'),dict(waiting_sim=True)]:
            snapshot.write_text(json.dumps(dict(row, **options)))
            self.assertNotIn('qmi', self.request('status'))
        snapshot.write_text(json.dumps(row))
        (self.folder/'uptime').write_text('200.1 600.0')
        self.assertNotIn('qmi', self.request('status'))

    def test_mm_uses_luci_model_without_enabling_soc_at(self):
        for name, output in [('listmodems', 'devices'), ('5gmodem', 'snapshot')]:
            script = self.folder / (name + '.sh')
            script.write_text('#!/bin/sh\ncat ' + output + '\n')
            script.chmod(0o700)
        path = '000.remoteproc'
        (self.folder/'devices').write_text(json.dumps([dict(path=path, model='Fixture board')]))
        radio = json.loads(self.radio.read_text())
        radio.update(model='0', plugin='qcom-soc', ports=['wwan0at1 (at)'])
        self.radio.write_text(json.dumps(radio))
        for name, expected in [('', 'Fixture board'), ('Fixture modem', 'Fixture modem')]:
            (self.folder/'snapshot').write_text(json.dumps(dict(path=path, modem=name, protocol='modemmanager')))
            self.request('login', dict(login='root', password=self.password))
            modem = self.request('status')['modem']
            self.assertEqual(modem['model'], expected)
            self.assertFalse(modem['at_supported'])

    def test_trials_require_pairing_and_target_local_modem_only(self):
        for name, body in [('listmodems', '''echo '[{"path":"1-1"}]' '''), ('5gmodem', 'cat snapshot'),
                           ('bands', 'echo "$@" > call; cat reply'), ('cell-trial', ':')]:
            script = self.folder / (name + '.sh')
            script.write_text('#!/bin/sh\n' + body + '\n')
            script.chmod(0o700)
        pair = self.request('pair', {'code':self.admin('issue')['code'][-8:], 'name':'Fixture'})
        for proto in ('qmi', 'modemmanager'):
            (self.folder/'snapshot').write_text(json.dumps(dict(path='1-1', age=1, protocol=proto)))
            payload = dict(action='celltrial', args=['status'])
            csrf = self.request('login', dict(login='root', password=self.password))['csrf']
            self.request('native-bands', dict(payload, _csrf=csrf), 409)
            payload['_csrf'] = self.request('login', dict(pair, login='root'))['csrf']
            self.assertTrue(self.request('status')['modem']['cell_trials'])
            (self.folder/'reply').write_text('{"bands":{"celllock":"off","earfcn_only":0}}')
            self.assertEqual(self.request('native-bands', dict(payload, args=['info']))['value'], 'both mask')
            (self.folder/'reply').write_text('')
            args = ['scan','ping','keep','1900:0','1300:12']
            self.request('native-bands', dict(payload, args=args))
            self.assertEqual((self.folder/'call').read_text().strip(), 'celltrial for=1-1 ' + ' '.join(args))
            for bad in [args+['for=2-1'], args+['1:504'], args+['1:2;'], args+['1:1']*5,
                        ['stop','1:1'], ['hard',*args[1:]], ['scan','ping','keep',None]]:
                self.request('native-bands', dict(payload, args=bad), 409)
            rows = 'done\n2/2\n1900 0 yes 1900 0 -89 2.4 50 - - 100'
            (self.folder/'reply').write_text(rows)
            self.assertEqual(self.request('native-bands', payload)['value'], rows)
            self.request('native-bands', dict(payload, args=['stop']))
            self.assertEqual((self.folder/'call').read_text().strip(), 'celltrial for=1-1 stop')

    @patch('web_peer.Panel')
    def test_web_reads_router_trial_after_reopening(self, panel):
        for name, body in [('listmodems','cat devices'),('5gmodem','cat snapshot'),
                           ('bands','echo "$@" > call; cat report'), ('cell-trial',':')]:
            script = self.folder / (name + '.sh')
            script.write_text('#!/bin/sh\n' + body + '\n')
            script.chmod(0o700)
        (self.folder/'devices').write_text('[{"path":"1-1"}]')
        (self.folder/'snapshot').write_text(json.dumps(dict(path='1-1', age=1, protocol='qmi',
            mode='LTE', registration='1', neighbors=[dict(earfcn=1900,pci=0,rat='lte')])))
        peer = USBPanel('2-2','2','0525:a4a1','usb0','192.0.2.1','cdc_ncm')
        native = Mock()
        native.modem.return_value = {'id':peer.key}
        native.exec.return_value = dict(path=peer.key, modem='Fixture', mode='LTE', usb_private=True)
        native.features.provider.web.device.return_value.panel = peer
        pair = self.request('pair', {'code':self.admin('issue')['code'][-8:], 'name':'Fixture'})
        pair['certificate'] = 'fixture'
        panel.return_value.device = peer.number
        def dispatch(endpoint, data=None):
            if endpoint == 'login':
                reply = self.request(endpoint, data)
                self.csrf = reply['csrf']
                return reply
            return self.request(endpoint, dict(data, _csrf=self.csrf) if data else None)
        panel.return_value.request.side_effect = dispatch
        session = RouterSession(native, peer, record=pair)
        def run(*args):
            return session.exec(BIN+'bands.sh', ['celltrial', *args, 'for='+peer.key])
        row = session.exec(BIN+'5gmodem.sh', ['cached','5','for='+peer.key])
        self.assertTrue(row['cell_trials'])
        self.assertEqual(row['neighbors'][0]['pci'], '0')
        (self.folder/'report').write_text('{"bands":{"celllock":"off"}}')
        self.assertEqual(run('info'), 'cell mask')
        run('scan','ping','keep','1900:0')
        self.assertEqual((self.folder/'call').read_text().strip(), 'celltrial for=1-1 scan ping keep 1900:0')
        session = RouterSession(native, peer, record=pair)
        (self.folder/'report').write_text('done\n1/1\n1900 0 yes 1900 0 -89 2.4 50 - - 100')
        self.assertIn('yes 1900 0', run('status'))
        self.assertEqual(native.exec.call_count, 1)

    def test_local_profiles_use_targeted_luci_operations(self):
        def script(name, body):
            path = self.folder / (name + '.sh')
            path.write_text('#!/bin/sh\n' + body + '\n')
            path.chmod(0o700)

        script('listmodems', 'cat devices')
        script('5gmodem', 'test "$3" = for=1-1 && cat snapshot')
        script('bands', 'echo "$@" > call; cat reply')
        (self.folder/'reply').write_text('{"id":"1"}')
        script('smsbridge', 'test "$SMS_MODEM" = 1-1 && cat messages')
        (self.folder/'devices').write_text('[{"path":"1-1"}]')
        (self.folder/'messages').write_text(json.dumps({'msg': [
            dict(sender='000', content='Fixture', reference=5, part=2, total=2)]}))
        for proto in ('ccmni', 'qmi', 'qmiraw', 'mbim', 'mbimp', 'atc', 'xmm', 'fibocom', 'dhcp'):
            row = dict(path='1-1', age=2, iface_proto=proto, rsrp='-94', battery='70',
                       imei='000000000000000', s1band='B3', apn='private')
            (self.folder/'snapshot').write_text(json.dumps(row))
            csrf = self.request('login', {'login':'root','password':self.password})['csrf']
            status = self.request('status')
            self.assertEqual(status['measurements'], dict(rsrp='-94', battery='70', s1band='B3'))
            self.assertTrue(status['modem']['native_controls'])
            self.assertEqual(self.request('sms')[0]['part'], 2)
            payload = dict(_csrf=csrf, action='setall', args=['lte=1 3'])
            self.request('native-bands', payload)
            self.assertEqual((self.folder/'call').read_text().strip(), 'setall for=1-1 lte=1 3')
            for invalid in [['for=2-1'], ['lte=1','lte=3'], ['lte=1;'], []]:
                self.request('native-bands', dict(payload, args=invalid), 409)
            (self.folder/'snapshot').write_text(json.dumps(dict(row, age=100)))
            self.request('native-bands', payload, 409)
            self.request('logout', dict(_csrf=csrf))
        (self.folder/'devices').write_text('[{"path":"1-1"},{"path":"2-1"}]')
        self.request('login', {'login':'root','password':self.password}, 409)

    def test_lan_requires_local_interface_and_paired_gps(self):
        cgi = self.folder / 'api.uc'
        cgi.write_text(cgi.read_text().replace('ubus call network.interface.lan status', 'cat network'))
        peer = self.folder / 'peer.json'
        peer.write_text(json.dumps({**json.loads(peer.read_text()), 'usb': 'lan:br-lan'}))
        net = self.folder / 'network'
        net.write_text(json.dumps({'up': True, 'l3_device': 'br-lan',
                                   'ipv4-address': [{'address': '192.0.2.1'}]}))
        self.request('session', code=403, REMOTE_ADDR='192.0.2.3')
        self.request('session', code=403, HTTPS='off')
        self.request('session')
        def script(name, body):
            path = self.folder / (name + '.sh')
            path.write_text('#!/bin/sh\n' + body + '\n')
            path.chmod(0o700)
        script('listmodems', '''echo '[{"path":"ccci"}]' ''')
        module = self.folder / 'usb-native.uc'
        module.write_text(module.read_text().replace('/proc/device-tree/model', 'board'))
        (self.folder / 'board').write_bytes(b'Test Router\x00')
        script('5gmodem', '''if [ "$1 $2" = "hist for=ccci" ]; then
echo '[[10,"-90","-","-","-","0","1200","B3",[[2,"-99","-","-","-","0","3100","B7"]]]]'
exit 0
fi
echo '{"path":"ccci","iface_proto":"telstra","age":1,"backend":"fg360","ipaddr":"192.0.2.3","rx":"1.0 MiB","tx":"42 B","imei":"000000000000000","imsi":"invalid"}' ''')
        script('gps', '''test "$1 $2" = "caps for=ccci" || exit 1
echo '{"supported":1}' ''')
        code = self.admin('issue')['code']
        pair = self.request('pair', dict(code=code[-8:], name='Linux'))
        csrf = self.request('login', dict(pair, login='root'))['csrf']
        self.assertEqual(self.request('status')['lan_display'], {
            'board': 'Test Router', 'imei':'000000000000000', 'rx':'1.0 MiB',
            'tx':'42 B', 'thermal_family':'fg360'})
        self.assertEqual(self.request('history')['rows'][0][8][0][:2], [2, '-99'])
        self.request('history', dict(_csrf=csrf, path='other'), 404)
        self.assertEqual(self.request('native-gps', dict(_csrf=csrf, action='caps')), {'supported':1})
        self.request('native-gps', dict(_csrf=csrf, action='caps', path='other'), 409)
        self.request('native-gps', dict(_csrf=csrf, action='start'), 409)
        net.write_text('{"up":false}')
        self.request('session', code=403)

    def test_paired_cmux_uses_local_queue_and_one_literal_command(self):
        module = self.folder / 'usb-native.uc'
        module.write_text(module.read_text().replace('fs.readlink(port)', 'fs.readlink("port")'))
        port = self.folder/'port'
        port.symlink_to('/dev/gsmtty1')
        for script, text in [('listmodems', '[{"path":"ccci","tty":["/dev/ttyMTK0"]}]'),
                             ('5gmodem', '{"path":"ccci","iface_proto":"ccmni","age":1,"mm_running":"0","cport":"/dev/ttyMTK0"}')]:
            file = self.folder/(script+'.sh')
            file.write_text("#!/bin/sh\necho '" + text + "'\n")
            file.chmod(0o700)
        handler = self.folder/'atcmd.sh'
        handler.write_text("""#!/bin/sh
test "$AT_REQUIRE_LOCK" = 1 && test "$1" = /dev/ttyMTK0 && test "$#" = 3 || exit 1
printf '%s\\n' "$2" >> called
echo OK
""")
        handler.chmod(0o700)
        code = self.admin('issue')['code']
        pair = self.request('pair', dict(code=code[-8:], name='Linux'))
        csrf = self.request('login', dict(pair,login='root'))['csrf']
        self.assertTrue(self.request('status')['modem']['at_supported'])
        self.assertNotIn('lan_display', self.request('status'))
        def query(cmd, code):
            return self.request('at', dict(_csrf=csrf, command=cmd), code)
        commands = ['AT+CSQ', 'AT+CFUN?', 'AT+CFUN=0', "AT+TEST=\"example's $value\""]
        for cmd in commands:
            self.assertEqual(query(cmd, 200)['reply'], 'OK')
        for cmd in ('AT\rAT', 'AT\n', 'AT\x00', 'AT'+'A'*511, '', 'not AT'):
            query(cmd, 409)
        port.unlink()
        self.assertFalse(self.request('status')['modem']['at_supported'])
        query('AT+CSQ', 409)
        self.assertEqual((self.folder/'called').read_text().splitlines(), commands)

    def test_mask_preservation_and_readback(self):
        csrf = self.request('login', {'login':'root','password':self.password})['csrf']
        for val in ('', '2', '1 1', '0'):
            self.request('bands', {'_csrf':csrf, 'lte':val}, 409)
        self.assertEqual(json.loads(self.radio.read_text())['current-bands'], self.original)
        self.request('bands', {'_csrf':csrf, 'lte':'3'})
        expected = set(self.original) - {'eutran-1'}
        self.assertEqual(set(json.loads(self.radio.read_text())['current-bands']), expected)
        self.request('bands', {'_csrf':csrf, '3g':'8'})
        self.assertEqual(set(json.loads(self.radio.read_text())['current-bands']), expected - {'utran-1'})
        (self.folder / 'stale').touch()
        self.request('bands', {'_csrf':csrf, 'lte':'default'}, 409)

    def test_reconnect_only_after_confirmed_failure(self):
        helper = self.folder / 'usb-mm.uc'
        src = helper.read_text().replace('sleep(500);', '').replace('sleep(1000);', '')
        src = src.replace("require('ubus').connect()", 'testBus()')
        fake_bus = """
function testBus() {
    let up = { interface: 'cell', proto: 'modemmanager', l3_device: 'wwan0', available: true,
               up: true, pending: false, autostart: true };
    let down = { proto: 'modemmanager', available: true, up: false, pending: false,
                 errors: [{ code: 'MM_CONNECT_FAILED' }] };
    let n = 0;
    return { call: function(object, action) {
        if (action == 'dump') return { interface: [up] };
        check(object == 'network.interface.cell');
        if (action == 'up') {
            fs.writefile('calls', (fs.readfile('calls') || '') + 'U');
            return {};
        }
        let scenario = fs.readfile('scenario');
        if (scenario == 'pending') down.pending = true;
        if (scenario == 'manual') down.errors = [];
        if (scenario == 'raced' && ++n > 1) return up;
        if (scenario == 'failed' && fs.access('calls')) return up;
        return down;
    }};
}
"""
        src = src.replace('function connectedLink', fake_bus + 'function connectedLink')
        src = src.replace("if (!fs.access('stale'))", "radio.state = 'disabled'; if (!fs.access('stale'))")
        helper.write_text(src)
        csrf = self.request('login', {'login':'root','password':self.password})['csrf']
        for scenario, expected, code in [('pending', '', 409), ('manual', '', 409), ('raced', '', 200),
                                         ('failed', 'U', 200), ('permanent', 'U', 409)]:
            with self.subTest(scenario=scenario):
                (self.folder / 'scenario').write_text(scenario)
                calls = self.folder / 'calls'
                calls.unlink(missing_ok=True)
                model = json.loads(self.radio.read_text())
                model.update(state='connected', ports=['wwan0 (net)'])
                model['current-bands'] = self.original
                self.radio.write_text(json.dumps(model))
                self.request('bands', {'_csrf':csrf, 'lte':'3'}, code)
                self.assertEqual(calls.read_text() if calls.exists() else '', expected)
