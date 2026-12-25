import json
import unittest
from test_runtime_audit import SHARE, function, shell


class MM200(unittest.TestCase):
    def sample(self, state='9', xml=None, home=""):
        script = '\n'.join(function(name, 'hilink.sh') for name in
                           ('xval', '_human', '_mm200_bytes', '_mark_radio', '_ufi_metrics', '_ufi_read', '_ufi_field', 'mm200_metrics_json'))
        script += """
sig_percent() { echo 77; }
_hl_path() { echo 1-1; }
_hl_ctx() { _HC_A=192.0.2.1; _HC_S=eth1; }
jsafe() { printf '%s' "$1"; }
_web_identity() { :; }
curl() {
    case "$*" in
        *mark_home.w.xml) echo "$HOME_XML" ;;
        *mark_title.w.xml) echo "$TITLE" ;;
        *mark_conn.w.xml) echo "$STATUS" ;;
        *) exit 1 ;;
    esac
}
mm200_metrics_json 1-1
"""
        return shell(script, dict(PATH='/usr/bin:/bin', RES=str(SHARE),
            HOME_XML=home, TITLE='<title><cspn>Test</cspn><netstatus>9</netstatus><roam>1</roam></title>',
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

    def test_mobile_router_signal(self):
        home = '<status><rssi_info>-91dBm,-8dB,12dB,-59dB</rssi_info><cell_info>00101,256,123,001010ABC0000100</cell_info></status>'
        row = json.loads(self.sample(home=home).stdout)
        self.assertEqual([row[key] for key in ('rsrp','rsrq','sinr','rssi','pci','enbid','lac_hex','signal')],
                         ['-91','-8','12','-59','123','1','0ABC','77'])
        self.assertNotIn('rsrp', json.loads(self.sample('0', home=home).stdout))
        self.assertNotIn('lac_hex',json.loads(self.sample(home=home.replace('0000100','0000101')).stdout))
        self.assertNotIn('rsrp',json.loads(self.sample(home=home.replace('-91dBm','-999')).stdout))

    def test_mobile_router_read_only_inbox(self):
        src = '\n'.join(function(n,'hilink.sh') for n in ('xval','_mark_parse_sms','_mark_sms'))
        src += '''
_mark_ready() { :; }
_mark_request() {
    [ "$1" = wxml/sms_box.xml ] || exit 1
    printf '%s' "$BOX"
}
_mark_sms out 1-1
'''
        msg='<sms_id>2</sms_id><sms_src>1,Test</sms_src><sms_body><![CDATA[1,hello "test"]]></sms_body><sms_time>01-01-2026 01:00:00</sms_time>'
        count='<sms_count>0,0,1,0</sms_count>'
        def parse(xml):
            return shell(src,dict(PATH='/usr/bin:/bin',BOX=xml))
        row=json.loads(parse(count+msg).stdout)['msg'][0]
        self.assertEqual((row['content'],row['index']),('hello "test"',100002))
        for bad in (msg,count,count+msg+msg,count.replace(',1,',',2,')+msg+msg):
            self.assertNotEqual(parse(bad).returncode,0)

    def test_mobile_router_ussd_not_repeated(self):
        src = '\n'.join(function(n,'hilink.sh') for n in ('xval','_mark_ussd'))
        src += '''
jsafe() { echo "$1"; }
sleep() { :; }
_mark_ready() { :; }
_mark_request() {
    echo "$1" >&2
    case "$1" in ussd_res.w.xml) echo '<res><![CDATA[test]]></res>' ;; esac
}
_mark_ussd '*000#' 1-1
'''
        out=shell(src,dict(PATH='/usr/bin:/bin'))
        self.assertEqual(json.loads(out.stdout)['reply'],'test')
        self.assertEqual(out.stderr.count('ussd_send.xml'),1)
        self.assertEqual(out.stderr.count('ussd_cancel.xml'),1)
