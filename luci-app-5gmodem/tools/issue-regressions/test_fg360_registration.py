import json
import os
from pathlib import Path
import tempfile
import unittest

from test_runtime_audit import SHARE, function, shell


class Fg360Registration(unittest.TestCase):
    def setUp(self):
        fixture = tempfile.TemporaryDirectory()
        self.addCleanup(fixture.cleanup)
        self.root = Path(fixture.name)

        (self.root / 'sys/kernel/ccci').mkdir(parents=True)
        (self.root / 'sys/class/net/ccmni3').mkdir(parents=True)
        self.write('/usr/bin/mipc_wan_cli', executable=True)
        self.write('/lib/netifd/proto/mipc.sh')
        self.api = self.write('/usr/libexec/fg360-mea-webui/fg360_api.lua', 'FG360_STATUS_LIBRARY')

        for name in ('lib.sh', 'atcmd.sh', 'listmodems.sh', 'msw/setup.sh', 'msw/iface.sh', 'mkiface.sh'):
            source = (SHARE / name).read_text()
            source = source.replace('/dev/null', '@DEV_NULL@')
            for path in ('/usr/share/5gmodem', '/usr/libexec/fg360-mea-webui', '/usr/bin/mipc_wan_cli',
                         '/lib/netifd/proto/mipc.sh', '/lib/netifd/proto/telstra.sh',
                         '/usr/libexec/rpcd/telstra-cell', '/usr/sbin/telstra-at', '/tmp/5gmodem', '/sys', '/dev'):
                source = source.replace(path, str(self.root) + path)
            self.write('/usr/share/5gmodem/' + name, source.replace('@DEV_NULL@', '/dev/null'))

    def write(self, path, content='', executable=False):
        target = self.root / path.lstrip('/')
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content)
        if executable:
            target.chmod(0o755)
        return target

    def run_device(self, script, link='up', proto='mipc', **env):
        mock = r'''
CFG=5gmodem
RES="$FAKE/usr/share/5gmodem"
uci() {
    case "$*" in
        "-q get network.wan.proto") printf '%s\n' "$WAN_PROTO" ;;
        "-q get 5gmodem.@5gmodem[0].active_modem") : ;;
        "-q show network") printf '%s\n' "network.wan6.proto='mipc'" "network.mobile.proto='mipc'" ;;
        "-q set "*|"-q delete "*|"-q commit "*) printf '%s\n' "$*" >> "$FAKE/writes" ;;
        *) return 1 ;;
    esac
}
ubus() {
    case "$*" in
        "call network.interface.wan status")
            [ "$LINK" = up ] && echo '{"l3_device":"ccmni3"}' || echo '{"up":false}' ;;
        *) printf 'unexpected ubus: %s\n' "$*" >> "$FAKE/writes"; return 9 ;;
    esac
}
jsonfilter() { sed -n 's/.*"l3_device":"\([^"]*\)".*/\1/p'; }
ifup() { printf 'unexpected ifup: %s\n' "$*" >> "$FAKE/writes"; return 9; }
at_for_path() { printf 'unexpected AT probe: %s\n' "$*" >> "$FAKE/writes"; return 9; }
'''
        return shell(mock + script, dict(os.environ, FAKE=str(self.root), LINK=link,
                                        WAN_PROTO=proto, **env))

    def test_list_without_tty_and_when_vendor_link_is_down(self):
        for link in ('up', 'down'):
            with self.subTest(link=link):
                result = self.run_device('\nset -- --refresh; . "$RES/listmodems.sh"', link)
                self.assertEqual(result.returncode, 0, result.stderr)
                modem, = json.loads(result.stdout)
                self.assertEqual(modem['path'], 'ccci')
                self.assertEqual(modem['model'], 'Fibocom FG360')
                self.assertEqual(modem['vidpid'], '')
                self.assertEqual(modem['tty'], [])
                self.assertEqual(modem['net'], ['ccmni3'] if link == 'up' else [])

        self.api.write_text('unrelated vendor')
        self.assertEqual(json.loads(self.run_device('\nset -- --refresh; . "$RES/listmodems.sh"').stdout), [])

    def test_setup_references_the_configured_protocol_without_dialling(self):
        result = self.run_device('''
. "$RES/lib.sh"
. "$RES/msw/setup.sh"
. "$RES/msw/iface.sh"
setup_one_modem ccci && ensure_iface ccci m_ccci && iface_for_path ccci
''', link='down', proto='dhcp')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), 'mobile')
        commands = (self.root / 'writes').read_text().splitlines()
        self.assertIn('-q set 5gmodem.m_ccci.network=mobile', commands)
        self.assertIn('-q set 5gmodem.m_ccci.iface_proto=mipc', commands)
        self.assertIn('-q delete 5gmodem.m_ccci.at_port', commands)
        self.assertTrue(all(line.startswith(('-q set 5gmodem.', '-q delete 5gmodem.', '-q commit 5gmodem'))
                            for line in commands), commands)

    def test_mkiface_leaves_mipc_untouched(self):
        result = self.run_device('\nset -- modem auto; . "$RES/mkiface.sh"', MODEM_PATH='ccci')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout),
                         dict(result='existing', iface='wan', proto='mipc', device='ccmni3'))
        self.assertFalse((self.root / 'writes').exists())

    def test_telstra_keeps_its_own_wan_and_never_takes_over_ethernet(self):
        self.api.unlink()
        self.write('/lib/netifd/proto/telstra.sh')
        listing = '\nset -- --refresh; . "$RES/listmodems.sh"'
        self.assertEqual(json.loads(self.run_device(listing, proto='telstra').stdout), [])
        self.write('/usr/libexec/rpcd/telstra-cell', '/usr/sbin/telstra-at', executable=True)
        self.assertEqual(json.loads(self.run_device(listing, proto='dhcp').stdout), [])
        for link in ('up', 'down'):
            modem, = json.loads(self.run_device(listing, link, 'telstra').stdout)
            self.assertEqual(modem['backend'], 'fg360')
            self.assertEqual(modem['net'], ['ccmni3'] if link == 'up' else [])
        result = self.run_device('\nset -- modem auto; . "$RES/mkiface.sh"', proto='telstra', MODEM_PATH='ccci')
        self.assertEqual(json.loads(result.stdout),
                         dict(result='existing', iface='wan', proto='telstra', device='ccmni3'))
        self.assertFalse((self.root / 'writes').exists())
        result = self.run_device('''
. "$RES/lib.sh"
. "$RES/msw/setup.sh"
. "$RES/msw/iface.sh"
setup_one_modem ccci && ensure_iface ccci m_ccci && iface_for_path ccci
''', proto='telstra')
        self.assertEqual(result.stdout.strip(), 'wan')
        commands = (self.root / 'writes').read_text().splitlines()
        self.assertIn('-q set 5gmodem.m_ccci.iface_proto=telstra', commands)
        self.assertTrue(all('5gmodem' in c for c in commands), commands)

    def test_telstra_at_uses_only_the_read_only_wrapper(self):
        self.write('/lib/netifd/proto/telstra.sh')
        self.write('/usr/libexec/rpcd/telstra-cell', executable=True)
        self.write('/usr/sbin/telstra-at', '''#!/bin/sh
[ "$#" = 1 ] && [ "$1" = "AT+CSQ" ] || exit 3
echo '+CSQ: 21,99'
''', executable=True)
        script = '\nset -- ccci "$COMMAND"; . "$RES/atcmd.sh"'
        result = self.run_device(script, proto='telstra', COMMAND='at+csq')
        self.assertEqual(result.stdout.strip(), '+CSQ: 21,99')
        for command in ('AT+CFUN=4', 'AT+CSQ;AT'):
            self.assertNotEqual(self.run_device(script, proto='telstra', COMMAND=command).returncode, 0)

    def test_telstra_routes_keep_wired_and_mobile_separate(self):
        source = '\n'.join(function(name, 'netpri.sh') for name in
                           ('ms_map_build', 'modem_section', 'is_modem', 'iface_type'))
        result = self.run_device(source + '''
. "$RES/lib.sh"
_uci5g_dump() { echo "5gmodem.m_ccci.network='wan'"; }
uci5g_get() { echo wan; }
ifup_state() { echo eth0; }
_is_wifi_cfg() { return 1; }
ucinet_has() { [ "$1" = wan ] || [ "$1" = wanb ]; }
ms_map_build
iface_type wan
iface_type wanb
uplink_policy_net wan_6
''', proto='telstra')
        self.assertEqual(result.stdout.splitlines(), ['modem', 'wan', 'wan'])
