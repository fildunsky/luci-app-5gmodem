import json
import unittest
from test_runtime_audit import SHARE, function, shell


class MM200(unittest.TestCase):
    def sample(self, state='9', xml=None):
        script = '\n'.join(function(name, 'hilink.sh') for name in
                           ('xval', '_human', '_mm200_bytes', 'mm200_metrics_json'))
        script += """
_hl_path() { echo 1-1; }
_hl_ctx() { _HC_A=192.0.2.1; _HC_S=eth1; }
jsafe() { printf '%s' "$1"; }
_web_identity() { :; }
curl() {
    case "$*" in
        *mark_title.w.xml) echo "$TITLE" ;;
        *mark_conn.w.xml) echo "$STATUS" ;;
        *) exit 1 ;;
    esac
}
mm200_metrics_json 1-1
"""
        return shell(script, dict(PATH='/usr/bin:/bin', RES=str(SHARE),
            TITLE='<title><cspn>Test</cspn><netstatus>9</netstatus><roam>1</roam></title>',
            STATUS=xml or f'<status><netstatus>{state}</netstatus><op_mode>LTE,LTE</op_mode>'
            '<active_time>00:09:10</active_time><tx>1.50 MBytes</tx><rx>1.00 GBytes</rx></status>'))

    def test_session(self):
        result = self.sample()
        self.assertEqual(result.returncode, 0, result.stderr)
        row = json.loads(result.stdout)
        self.assertEqual((row['registration'], row['mode'], row['conn_time_sec']), ('5','LTE','550'))
        self.assertEqual((row['rx_bytes'], row['tx_bytes']), ('1073741824','1572864'))
        self.assertNotIn('rsrp', row)

    def test_disconnect_or_other_web_panel(self):
        row = json.loads(self.sample('0').stdout)
        self.assertFalse(row['data_connected'])
        self.assertNotIn('rx_bytes', row)
        self.assertFalse(row['operator_name'])
        self.assertNotEqual(self.sample(xml='<html>login</html>').returncode, 0)
