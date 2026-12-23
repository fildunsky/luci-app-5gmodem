import json
from pathlib import Path
import tempfile
import unittest

from test_runtime_audit import SHARE, function, shell


class RadioRecovery(unittest.TestCase):
    def test_partial_number_and_product_serial(self):
        with tempfile.TemporaryDirectory() as tmp:
            # The sed heredoc contains a standalone "}" before the function ends.
            source = (SHARE / 'collect.sh').read_text()
            start = source.index('_anon_rules() {')
            end = source.index('\n_anon() {', start)
            src = source[start:end].replace('/tmp/5gmodem/', tmp + '/')
            res = shell(src + f"""
uci() {{ :; }}
ip() {{ :; }}
RES={tmp}
_anon_rules >{tmp}/rules
echo 'number: 000*0000000 product: USB_SN:DEMO0000' | sed -E -f {tmp}/rules
""")
            self.assertEqual(res.stdout.strip(), 'number: <phone> product: USB_SN:<serial>', res.stderr)

    def test_bearer_timeout_is_scoped_to_attempt_and_interface(self):
        src = function('mbim_bearer_history', 'collect.sh')
        lines = ['modem (1): Device not managed by ModemManager',
                 'modem (2): mbim[2] Connect to network',
                 'other (2): ERROR: mbim message timeout',
                 'modem (2): Failed to connect bearer']
        def verdict():
            log = ''.join('netifd: ' + line + '\n' for line in lines)
            return shell(src + "\nlogread() { cat <<'END'\n" + log +
                         "END\n}\nmbim_bearer_history modem").stdout
        self.assertNotIn('timed out', verdict())
        lines.extend(['modem (2): ERROR: mbim message timeout', lines[-1]])
        self.assertIn('after attach', verdict())
        lines.extend(['modem (3): mbim[3] Connect to network', 'modem (3): mbim[3] Connected'])
        self.assertIn('connected on retry', verdict())
        lines.extend(lines[-2:])
        self.assertNotIn('timed out', verdict())

    def test_neighbors_recover_after_busy_port(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = (SHARE / 'modem/_vzw_neighbors').read_text()
            src = src.replace('/tmp/5gmodem/', tmp + '/').replace('/proc/uptime', tmp + '/clock')
            res = shell(f"""
DEVICE=/dev/mock PCI=15 EARFCN=1275
echo 10 >{tmp}/clock
_vzw_query() {{
  echo "$1" >>{tmp}/calls
  case "$1" in
    VZWRSRP?) [ "$ready" = yes ] && echo '+VZWRSRP: "23","525","-820",15,1275,-980' ;;
  esac
}}
{src}
ready=yes
_vzw_neighbors
echo 41 >{tmp}/clock
_vzw_neighbors
echo "[$NEIGHBORS]"
""")
            self.assertEqual(len(Path(tmp, 'calls').read_text().splitlines()), 3, res.stderr)
            cells = json.loads(res.stdout)
            self.assertEqual([x['serving'] for x in cells], [0, 1])
            self.assertEqual(cells[0]['rsrq'], '')

    def test_local_index_requires_newer_matching_package(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = '\n'.join(function(n, 'update.sh') for n in ('version_gt', 'cached_feed_release'))
            src = src.replace('/var/opkg-lists/5gmodem', tmp + '/index')
            for pm, pkg in [('apk','luci-app-5gmodem'), ('opkg','luci-app-5gmodem-lite')]:
                Path(tmp, 'index').write_text(f'Package: {pkg}\nFilename: {pkg}_4.0.2-r1_all.ipk\n')
                setup = src + f"""
FEED=https://example.invalid PKG={pkg} PM={pm}
apk() {{ printf '  9.0.0-r1:\\n    other\\n  4.0.2-r1:\\n    %s/apk/packages.adb\\n' "$FEED"; }}
mtk_helper_version() {{ printf '%s' "$helper"; }}
"""
                self.assertEqual(json.loads(shell(setup+'cached_feed_release 4.0.1').stdout)['tag_name'], 'v4.0.2')
                for args in ('cached_feed_release 4.0.2', 'helper=1 cached_feed_release 4.0.1'):
                    self.assertEqual(shell(setup+args).returncode, 1)
