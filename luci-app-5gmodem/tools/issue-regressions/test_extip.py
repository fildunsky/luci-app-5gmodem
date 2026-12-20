import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

from test_runtime_audit import ROOT, SHARE, function, shell


class ExternalAddress(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.source = (SHARE / 'extip.sh').read_text().replace(
            '/tmp/5gmodem', temp.name).replace('/usr/share/5gmodem', str(SHARE))
        self.env = dict(os.environ, RUN=temp.name, ENABLED='1', FAKE4='198.51.100.42',
                        FAKE6='2001:db8::1', COUNTRY='kz', ENDPOINT='', LEGACY='', CC_URL='')
        self.stub = r'''
uci() {
    case "$3" in
        network.modem_6) echo "$STATIC6" ;;
        *.extip_enabled) echo "$ENABLED" ;;
        *.extip_url) echo "$ENDPOINT" ;;
        *.speedtest_ip_url) echo "$LEGACY" ;;
        *.extip_cc_url) echo "$CC_URL" ;;
    esac
}
ip() { echo "default dev test0"; }
_fetch_fake() {
    echo "$*" >> "$RUN/calls"
    case " $* " in
        *" -6 "*) echo "$FAKE6" ;;
        *"api.country.is/198.51.100.42"*) echo '{"ip":"198.51.100.42","country":"KZ"}' ;;
        *"country.invalid"*) echo "$COUNTRY" ;;
        *) echo "$FAKE4" ;;
    esac
}
curl() { _fetch_fake "$@"; }
wget() { _fetch_fake "$@"; }
'''

    def run_ip(self, *args, wget=False, **env):
        script = self.stub + self.source
        if wget:
            script = script.replace('if command -v curl', 'if false')
        res = subprocess.run(['busybox', 'sh', '-c', script, 'extip.sh', *args],
                             env={**self.env, **env}, text=True, capture_output=True, timeout=5)
        self.assertEqual((res.returncode, res.stderr), (0, ''))
        return json.loads(res.stdout)

    def test_missing_iface_never_borrows_default_cache(self):
        self.stub += 'ifstatus() { return 1; }\njsonfilter() { return 1; }\n'
        default = self.run_ip('now')
        self.assertEqual(default['ip'], self.env['FAKE4'])
        calls = (self.root / 'calls').read_text()
        for op in ('get', 'now'):
            self.assertEqual(self.run_ip(op, 'missing_usb'), {'enabled': 1})
        self.assertEqual((self.root / 'calls').read_text(), calls)
        self.assertEqual(self.run_ip('get')['ip'], default['ip'])

    def test_defaults_and_speedtest(self):
        for wget in (False, True):
            with self.subTest(wget=wget):
                info = self.run_ip('now', wget=wget, FAKE4='{"ip":"198.51.100.42","country":"KZ"}')
                self.assertEqual((info['ip'], info['ip6'], info['cc']),
                                 ('198.51.100.42', '2001:db8::1', 'KZ'))
                self.assertEqual(info['src'], 'api.country.is')
                calls = (self.root / 'calls').read_text()
                self.assertNotIn('http://', calls)
                self.assertNotIn('api.country.is/198.51.100.42', calls)
                self.assertIn('https://api6.ipify.org', calls)
                (self.root / 'calls').unlink()
        speed = (SHARE / 'speedtest.sh').read_text()
        self.assertIn('IPURL=$(_url4)', speed)
        self.assertNotIn('http://ip-api.', speed)
        ui = (ROOT / 'htdocs/luci-static/resources/view/modem5g/5gsettings.js').read_text()
        self.assertIn('https://api.country.is/', ui)
        self.assertIn('https://api.country.is/{ip}', ui)
        self.assertNotIn('http://ip-api.', ui)

    def test_disabled_and_configured_urls(self):
        self.assertEqual(self.run_ip('now', ENABLED='0'), {'enabled': 0})
        self.assertFalse((self.root / 'calls').exists())
        for key in ('ENDPOINT', 'LEGACY'):
            info = self.run_ip('now', **{key: 'http://custom.invalid/ip'})
            self.assertEqual(info['src'], 'custom.invalid')
            self.assertEqual(info['cc'], 'KZ')
        self.assertIn('https://api.country.is/198.51.100.42', (self.root / 'calls').read_text())

    def test_existing_json_providers(self):
        for field in ('countryCode', 'country_code', 'country'):
            data = self.run_ip('probe', 'https://test.invalid/', '4',
                               FAKE4=json.dumps({'ip': '198.51.100.42', field: 'us'}))
            self.assertEqual(data['cc'], 'US')
        self.assertNotIn('api.country.is/', (self.root / 'calls').read_text())

    def test_upgrade_clears_only_exact_old_presets(self):
        migrate = (ROOT / 'root/etc/uci-defaults/43-5gmodem-extip-migrate.sh').read_text()
        stub = r'''
uci() {
    case "$2:$3" in
        show:5gmodem) echo '5gmodem.@5gmodem[0]=5gmodem' ;;
        get:*.extip_url) echo "$ENDPOINT" ;;
        get:*.extip_cc_url) echo "$CC_URL" ;;
        delete:*|commit:*) echo "$2 $3" ;;
    esac
}
'''
        old_ip = 'http://ip-api.com/line/?fields=countryCode,query'
        old_cc = 'http://ip-api.com/line/{ip}?fields=countryCode'
        for url, cc, removed in [
                (old_ip, old_cc, ['extip_url', 'extip_cc_url']),
                (old_ip, 'http://custom.invalid/{ip}', ['extip_url']),
                ('https://api.ipify.org', old_cc, ['extip_cc_url']),
                (old_ip + '&extra=1', old_cc + '&extra=1', []),
                ('', '', [])]:
            with self.subTest(url=url, cc=cc):
                result = shell(stub + migrate, dict(self.env, ENDPOINT=url, CC_URL=cc))
                self.assertEqual((result.returncode, result.stderr), (0, ''))
                expected = ['delete 5gmodem.@5gmodem[0].' + k for k in removed]
                if removed:
                    expected.append('commit 5gmodem')
                self.assertEqual(result.stdout.splitlines(), expected)

    def test_speedtest_direct_and_proxy(self):
        source = (SHARE / 'extip-common.sh').read_text() + function('_geo', 'speedtest.sh')
        result = shell(self.stub + source + '''
GEOUA="Test browser"
_geo 6 "$(_url4)"
_geo 5 "https://country.invalid/" "http://127.0.0.1:1234"
''', self.env)
        self.assertEqual((result.returncode, result.stderr), (0, ''))
        direct, proxy = (self.root / 'calls').read_text().splitlines()
        self.assertNotIn(' -x ', direct)
        self.assertIn(' -4 ', direct)
        self.assertIn('-A Test browser https://api.country.is/', direct)
        self.assertIn(' -x http://127.0.0.1:1234 ', proxy)
        self.assertTrue(proxy.endswith('https://country.invalid/'))

    def test_existing_installs_keep_their_choice(self):
        defaults = (ROOT / 'root/etc/uci-defaults/55-5gmodem-extip-defaults.sh').read_text()
        defaults = defaults.replace('/etc/config/5gmodem', str(SHARE / 'extip.sh'))
        stub = r'''
uci() {
    case "$2:$3" in
        get:*.widgets_seeded) echo "$SEEDED" ;;
        get:*.extip_enabled) echo "$ENABLED" ;;
        set:*) echo "$3" ;;
    esac
}
'''
        for seeded, enabled in [('1', ''), ('', '0'), ('', '1'), ('1', '0'), ('', '')]:
            with self.subTest(seeded=seeded, enabled=enabled):
                result = shell(stub + defaults, dict(self.env, SEEDED=seeded, ENABLED=enabled))
                self.assertEqual((result.returncode, result.stderr), (0, ''))
                if seeded or enabled:
                    self.assertFalse(result.stdout)
                else:
                    self.assertIn('.extip_enabled=1', result.stdout)

    def test_unsaved_country_lookup_and_unavailable_country(self):
        info = self.run_ip('probe', 'https://test.invalid/', '4', '', 'https://country.invalid/{ip}',
                           COUNTRY='unavailable')
        self.assertEqual((info['ip'], info['cc']), ('198.51.100.42', ''))
        self.assertIn('https://country.invalid/198.51.100.42', (self.root / 'calls').read_text())

    def test_ipv6_whole_token(self):
        for address in ('2001:db8::1', '2001:db8:0:1:2:3:4:5', '2001:db8:1234::',
                        '2001:DB8:0::2:abcd', '::1234'):
            with self.subTest(ip=address):
                data = self.run_ip('probe', 'https://test.invalid', '6',
                                   FAKE6=json.dumps({'ip': address}))
                self.assertEqual(data.get('ip'), address)
        for value in ('2001:db8::1::2', '2001:db8:::1', '2001:db8:1', '2001:db8::12345',
                      '2001:db8:0:1:2:3:4:5:6', '198.51.100.42', '2001:db8::badz', ''):
            with self.subTest(invalid=value):
                self.assertEqual(self.run_ip('probe', 'https://test.invalid', '6', FAKE6=value)['ok'], 0)

    def test_no_country_request_for_invalid_ipv4(self):
        for value in ('2001:db8::1', '100.64.0.1', '256.0.0.1', '::ffff:198.51.100.42'):
            self.assertEqual(self.run_ip('probe', 'https://test.invalid', '4', FAKE4=value)['ok'], 0)
        self.assertNotIn('/country/', (self.root / 'calls').read_text())

    def test_scoped_ipv6_source_and_country_lookup_fallback(self):
        (self.root / 'net').mkdir()
        (self.root / 'net' / 'test1').write_text('')
        script = self.stub + r'''
ip() {
    case "$*" in
        "-4 route show default") echo "default dev eth0" ;;
        "-6 route show default") : ;;  # Source-specific routing table only.
        "-6 -o addr show dev test1 scope global")
            echo "2: test1 inet6 fd00::1/64 scope global"
            echo "2: test1 inet6 2001:db8::2/64 scope global tentative"
            echo "2: test1 inet6 2001:db8::3/64 scope global deprecated"
            echo "2: test1 inet6 2001:db8::4/64 scope global dadfailed"
            echo "2: test1 inet6 2001:db8::99/64 scope global" ;;
        "-4 -o addr show dev test1") echo "2: test1 inet 192.0.2.2/24" ;;
    esac
}
_fetch_fake() {
    echo "$*" >> "$RUN/calls"
    case " $* " in
        *" -6 "*) echo "2001:db8::1" ;;
        *"api.country.is/2001:db8::1"*) echo '{"ip":"2001:db8::1","country":"KZ"}' ;;
        *"http://custom.invalid/ip"*) echo "" ;;
    esac
}
curl() { _fetch_fake "$@"; }
''' + self.source.replace('/sys/class/net', str(self.root / 'net'))
        res = subprocess.run(['busybox', 'sh', '-c', script, 'extip.sh', 'now', 'test1'],
                             env={**self.env, 'ENDPOINT': 'http://custom.invalid/ip'},
                             text=True, capture_output=True, timeout=5)
        self.assertEqual((res.returncode, res.stderr), (0, ''))
        info = json.loads(res.stdout)
        self.assertEqual((info['dev'], info['ip'], info['ip6'], info['cc']),
                         ('test1', '', '2001:db8::1', 'KZ'))
        calls = (self.root / 'calls').read_text().splitlines()
        v4_call = [c for c in calls if 'custom.invalid' in c][0]
        v6_call = [c for c in calls if 'api6.ipify.org' in c][0]
        cc_call = [c for c in calls if 'api.country.is/2001:db8::1' in c][0]
        self.assertIn('--interface test1', v4_call)
        self.assertIn('--interface 2001:db8::99', v6_call)
        self.assertNotIn('--interface', cc_call)
        self.assertNotIn('-4', cc_call.split())
        self.assertNotIn('-6', cc_call.split())

    def modem_network(self):
        net = self.root / 'net'
        net.mkdir()
        for dev in ('wwan0', 'wwan1', 'eth0'):
            (net / dev).touch()
        self.source = self.source.replace('/sys/class/net', str(net))
        self.stub += r'''
ifstatus() {
    case "$1" in
        modem) echo "$PARENT" ;;
        modem_4) echo "$CHILD4" ;;
        modem_6) echo "$CHILD6" ;;
    esac
}
jsonfilter() { cat; }
ip() {
    case "$*" in
        "-4 route show default") echo "default dev wwan0" ;;
        "-6 route show default") [ -z "$DEFAULT6" ] || echo "default dev $DEFAULT6" ;;
        "-6 -o addr show dev wwan0 scope global")
            [ -z "$V6" ] || echo "2: wwan0 inet6 $V6/64 scope global" ;;
        "-6 -o addr show dev wwan1 scope global")
            echo "3: wwan1 inet6 2001:db8:1::1/64 scope global" ;;
        "-4 -o addr show dev wwan0") echo "2: wwan0 inet 192.0.2.2/24" ;;
    esac
}
'''
        self.env.update(PARENT='', CHILD4='', CHILD6='', DEFAULT6='', V6='', STATIC6='')

    def test_only_dynamic_v6_does_not_borrow_default_ipv4(self):
        self.modem_network()
        info = self.run_ip('now', 'modem', CHILD6='wwan1')
        self.assertEqual((info.get('ip'), info.get('ip6')), ('', self.env['FAKE6']))
        calls = (self.root / 'calls').read_text()
        self.assertNotIn(' -4 ', calls)
        self.assertIn('--interface 2001:db8:1::1', calls)

    def test_default_ipv4_does_not_inherit_other_wan_ipv6(self):
        self.modem_network()
        for wget in (False, True):
            info = self.run_ip('now', 'modem', wget=wget, PARENT='wwan0', DEFAULT6='eth0')
            self.assertEqual((info['ip'], info['ip6']), (self.env['FAKE4'], ''))
        self.assertNotIn(' -6 ', (self.root / 'calls').read_text())

    def test_source_routed_ipv6_on_default_ipv4_device(self):
        self.modem_network()
        info = self.run_ip('now', 'modem', PARENT='wwan0', V6='2001:db8::2')
        self.assertEqual(info['ip6'], self.env['FAKE6'])
        self.assertIn('--interface 2001:db8::2', (self.root / 'calls').read_text())

    def test_split_devices_and_lost_v6_child_invalidate_cached_ip(self):
        self.modem_network()
        for parent in ('', 'wwan0'):
            info = self.run_ip('now', 'modem', PARENT=parent, CHILD4='wwan0', CHILD6='wwan1')
            self.assertEqual((info['ip'], info['ip6']), (self.env['FAKE4'], self.env['FAKE6']))
        self.assertIn('--interface 2001:db8:1::1', (self.root / 'calls').read_text())
        self.stub += 'flock() { return 1; }\n'  # Keep the asynchronous refresh out of this cache check.
        self.assertFalse(self.run_ip('get', 'modem', CHILD4='wwan0').get('ip6'))

    def test_wget_uses_only_matching_default_family(self):
        self.modem_network()
        for dev, expected in [('eth0', ''), ('wwan0', self.env['FAKE6'])]:
            info = self.run_ip('now', 'modem', wget=True, PARENT='wwan0',
                               V6='2001:db8::2', DEFAULT6=dev)
            self.assertEqual((info['ip'], info['ip6']), (self.env['FAKE4'], expected))

    def test_separately_configured_suffix_is_not_a_child(self):
        self.modem_network()
        info = self.run_ip('now', 'modem', PARENT='wwan0', CHILD6='wwan1', STATIC6='interface')
        self.assertEqual((info['ip'], info['ip6']), (self.env['FAKE4'], ''))

    def test_unscoped_cache_is_independent_of_default_ipv4_device(self):
        self.modem_network()
        self.env.update(PARENT='wwan0', DEFAULT6='eth0')
        self.run_ip('now')
        self.run_ip('now', 'modem')
        self.assertEqual(self.run_ip('get')['ip6'], self.env['FAKE6'])
        self.assertEqual(self.run_ip('get', 'modem')['ip6'], '')

    def test_ipv6_source_change_expires_scoped_cache(self):
        self.modem_network()
        self.stub += 'flock() { return 1; }\n'
        self.env.update(PARENT='wwan0', V6='2001:db8::2')
        self.run_ip('now', 'modem')
        self.assertEqual(self.run_ip('get', 'modem')['ip6'], self.env['FAKE6'])
        self.assertFalse(self.run_ip('get', 'modem', V6='2001:db8::3').get('ip6'))

    def test_wget_does_not_guess_when_ipv6_routes_disagree(self):
        self.modem_network()
        info = self.run_ip('now', 'modem', wget=True, PARENT='wwan0', V6='2001:db8::2',
                           DEFAULT6='wwan0\ndefault from 2001:db8:1::/64 dev eth0')
        self.assertEqual((info['ip'], info['ip6']), (self.env['FAKE4'], ''))
        self.assertNotIn(' -6 ', (self.root / 'calls').read_text())

    def test_wget_route_change_drops_cached_address(self):
        self.modem_network()
        self.stub += 'flock() { return 1; }\n'
        self.env.update(PARENT='wwan0', V6='2001:db8::2', DEFAULT6='wwan0')
        self.run_ip('now', 'modem', wget=True)
        self.assertEqual(self.run_ip('get', 'modem', wget=True)['ip6'], self.env['FAKE6'])
        self.assertFalse(self.run_ip('get', 'modem', wget=True, DEFAULT6='eth0').get('ip6'))
