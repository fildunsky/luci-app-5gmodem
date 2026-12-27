"""Offline FG360 tests. Only synthetic identifiers and PDUs."""
import json
import os
import signal
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from test_runtime_audit import SHARE


def deliver_pdu(text, header=b''):
    # Synthetic SMS-DELIVER from 00, UCS-2, 2026-01-01 00:00 UTC.
    envelope = bytes([0, 0x40 if header else 0, 2, 0x81, 0, 0, 8])
    timestamp = bytes([0x62, 0x10, 0x10, 0, 0, 0, 0])
    payload = header + text.encode('utf-16-be')
    return (envelope + timestamp + bytes([len(payload)]) + payload).hex().upper()


PDU = deliver_pdu('A')
RAW = ('+CPMS: "SM", 1, 15, "SM", 1, 15\r\nOK\r\n+CMGF: 0\r\nOK\r\n'
       '+CMGL: 1, 0,, 16\r\n' + PDU + '\r\nOK\r\n')


@unittest.skipUnless(shutil.which('ucode'), 'requires ucode')
class Bridge(unittest.TestCase):
    def test_distance_only_from_matching_lte_anchor(self):
        src = (SHARE/'fg360-telstra.uc').read_text()
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/'read.uc'
            def read(ta='8', act=7, rat=7, pci=0, channel=1300, count=2,
                     sim='READY', reg='home network', end='OK'):
                raw = ('### AT+ECELL\r\n'
                       f'+ECELL: {count},{rat},"00000101","000A",001,01,{pci},40,20,-360,-40,{ta},12,,0,{channel},'
                       '7,"00000102","000B",001,01,0,40,20,-372,-40,15,12,,0,1300\r\n'
                       f'{end}\r\n')
                path.write_text(src.replace("let extra = '';", 'let extra = '+json.dumps(raw)+';'))
                payload = dict(modem=dict(sim=sim), network=dict(act=act,registration=reg),
                               wan=dict(up=True), lte=dict(band='B3',earfcn=1300,pci=0,rsrp=-90))
                if act in (11,13):
                    payload['nr'] = dict(band='n78',arfcn=640000,pci=10,rsrp=-95)
                return json.loads(subprocess.check_output(
                    ['ucode',path],text=True,input=json.dumps(payload),timeout=3))

            self.assertEqual(read()['bs_distance'], '625')
            self.assertEqual(read('9', act=13)['bs_distance'], '703')
            self.assertEqual(read('')['cid_dec'], '257')
            for value in ('', '0', '-1', '1.5', '1283', '268435455', '4294967295'):
                self.assertNotIn('bs_distance', read(value))
            for args in (dict(act=11), dict(act=2), dict(rat=11), dict(pci=1),
                         dict(channel=1400), dict(count=1), dict(sim='ABSENT'),
                         dict(reg='searching'), dict(end='ERROR')):
                self.assertNotIn('bs_distance', read(**args), args)

    def test_metrics_timeout_preserves_only_completed_blocks(self):
        payload = dict(modem=dict(sim='READY'), network=dict(act=7), wan=dict(up=False))
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/'read.uc'
            helper = Path(tmp)/'mipc'
            path.write_text((SHARE/'fg360-telstra.uc').read_text().replace(
                '/usr/share/5gmodem/fg360-mipc', str(helper)))
            def read(end):
                helper.write_text('#!/bin/sh\n'
                                  'printf "### AT+CGSN\\n000000000000000\\nOK\\n"\n'
                                  'printf "### AT+CIMI\\n123456789012345\\n"\n' + end + '\n')
                helper.chmod(0o755)
                return json.loads(subprocess.check_output(
                    ['ucode', path, '', '', '', '', '1'], input=json.dumps(payload),
                    text=True, timeout=3))
            result = read('kill -ALRM $$')
            self.assertEqual(result.get('imei'), '000000000000000')
            self.assertNotIn('imsi', result)
            for failure in ('exit 75', 'exit 7', 'kill -TERM $$'):
                self.assertNotIn('imei', read(failure))

    def inbox(self, data, *args):
        return subprocess.run(['ucode', SHARE / 'fg360-inbox.uc', *args], input=data,
                              capture_output=True, text=True, timeout=4)

    def test_inbox(self):
        item = json.loads(self.inbox(RAW).stdout)['msg'][0]
        self.assertEqual((item['content'], item['native_read']), ('A', 0))
        changed = RAW.replace('0041', '0042')
        self.assertNotEqual(item['index'], json.loads(self.inbox(changed).stdout)['msg'][0]['index'])
        self.assertNotEqual(self.inbox(changed, 'delete', item['index']).returncode, 0)
        self.assertNotEqual(self.inbox(RAW, 'delete', 'all').returncode, 0)
        self.assertNotEqual(self.inbox(RAW.replace('1, 15', '2, 15')).returncode, 0)
        self.assertNotEqual(self.inbox(RAW[:-5]).returncode, 0)

    def test_multipart(self):
        data = RAW.replace(PDU, deliver_pdu('A', bytes([5, 0, 3, 7, 2, 1]))).replace(',, 16', ',, 22')
        msg = json.loads(self.inbox(data).stdout)['msg'][0]
        self.assertEqual([msg[k] for k in ('reference','total','part','content')], [7,2,1,'A'])

    def test_extended_status(self):
        payload = dict(modem=dict(sim='READY'), network=dict(act=7,registration='home network'),
                       wan=dict(up=False), lte=dict(band='B3',earfcn=1300,pci=3,rsrp=-89))
        raw = ('### AT+CGSN\n000000000000000\nOK\n### AT+CIMI\n123456789012345\nOK\n'
               '### AT+EDMFAPP=6,4\n+EDMFAPP: 6,4,"LTE PCC",3,3,1300,5,4,2,1,4,2\n'
               '+EDMFAPP: 6,4,"LTE SCC 1",1,1,7,5,2850,5,255,1,255,3,255\n'
               '+EDMFAPP: 6,4,"NR PCC",78,10,640000,11,7,4,1,4,1\n'
               '+EDMFAPP: 6,4,"NR SCC 1",1,0,77,11,650000,11,7,4,1,4,1\nOK\n'
               '### AT+EDMFAPP=6,9\n+EDMFAPP: 6,9,"LTE PCC RX0",-95\n+EDMFAPP: 6,9,"LTE SCC 1 RX2",-91\nOK\n'
               '### AT+EDMFAPP=6,10\n+EDMFAPP: 6,10,"LTE SCC 1",5,0,46,14,60,-140\n'
               '+EDMFAPP: 6,10,"NR SCC 1",0,0,0,60,62,0,0,0,0,0,60,-80\nOK\n')
        with tempfile.TemporaryDirectory() as tmp:
            src = (SHARE/'fg360-telstra.uc').read_text()
            path = Path(tmp)/'read.uc'
            path.write_text(src.replace("let extra = '';", 'let extra = '+json.dumps(raw)+';'))
            def read():
                return json.loads(subprocess.check_output(['ucode',path],text=True,input=json.dumps(payload)))
            result = read()
            self.assertEqual(result['imsi'], '123456789012345')
            self.assertEqual(result['antports'], '1:-95:')
            self.assertEqual(result['s1antports'], '3:-91:')
            self.assertEqual(result['s1rsrp'], '-94')
            self.assertEqual(result['pmimo'], '2')
            self.assertEqual([result[k] for k in ('pulbw','pulmimo','pulmod')], ['15 MHz','1','16QAM'])
            self.assertNotIn('s1ulbw',result)
            payload['network']['act'] = 13
            self.assertEqual(read()['mode'], '5G NSA | B3 + n78 + B7 + n77')
            payload['lte']['pci'] = 7
            self.assertEqual(read()['mode'], 'LTE | B3')
            payload['lte']['pci'] = 3
            payload['nr'] = dict(band='n78',arfcn=640000,pci=10)
            mixed = read()
            self.assertEqual(mixed['s1band'],'n78 @ 100 MHz')
            self.assertEqual(mixed['s1ulmod'],'QPSK')
            self.assertEqual(mixed['s3rsrp'],'-96')
            self.assertNotIn('s3ulbw',mixed)
            payload['nr']['pci'] = 12
            self.assertNotIn('s1ulmod',read())
            del payload['nr']
            payload['lte']['pci'] = 7
            self.assertNotIn('pulbw',read())
            self.assertNotIn('antports',read())
            self.assertNotIn('s1band',read())
            payload['modem']['sim'] = 'ABSENT'
            self.assertNotIn('imsi',read())
            self.assertEqual(read()['imei'], '000000000000000')


@unittest.skipUnless(shutil.which('cc'), 'requires C compiler')
class Native(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        src = (SHARE.parents[3]/'src/fg360-mipc.c').read_text()
        (self.root/'main.c').write_text(src.replace('/tmp/telstra/cli.lock', 'cli.lock')
            .replace('/opt/telstra/lib/libmipc_msg.so', './fake.so'))
        (self.root/'fake.c').write_text(r'''
#include <stdio.h>
#include <stdint.h>
#include <string.h>
#include <stdlib.h>
#include <signal.h>
static char command[600];
int mipc_init(const char *s) { return 0; }
void mipc_deinit(void) {}
void *mipc_msg_init(uint16_t s, uint8_t c) { return command; }
int mipc_msg_add_tlv(void *r,uint16_t t,uint16_t n,const void *s) {
    memcpy(command,s,n); command[n]=0; fprintf(stderr,"%s\n",command); return 0;
}
void mipc_msg_set_timeout_once(uint32_t t) {}
void *mipc_msg_sync_timeout(void *r) {
    if (getenv("ALARM_AT") && !strcmp(command,getenv("ALARM_AT"))) raise(SIGALRM);
    if (!strcmp(command,"AT+CPMS?")) return "+CPMS: \"SM\", 1, 15,\r\nOK\r\n";
    if (!strcmp(command,"AT+CMGF?")) return "+CMGF: 0\r\nOK\r\n";
    if (!strncmp(command,"AT+CMGR=",8)) return "+CMGR: 0,,16\r\n@PDU@\r\nOK\r\n";
    if (!strncmp(command,"AT+CMGS=",8)) return getenv("NO_PROMPT") ? "ERROR" : "\r\n> ";
    if (!strncmp(command,"001100",6) && !getenv("NO_ACK")) return "+CMGS: 7\r\nOK\r\n";
    return "OK\r\n";
}
void *mipc_msg_get_val_ptr(void *r,uint16_t t,uint16_t *n) { if(!t) return NULL; *n=strlen(r); return r; }
void mipc_msg_deinit(void *r) {}
int mipc_msg_register_ind_api(int s,int t,void (*cb)(void*,void*),void *u,int x) {
    if (getenv("FRAME")) {
        if (s==0x10) {
            if (!getenv("NO_START")) cb("+CIREPI:0\r\n",u);
            cb(getenv("FRAME"),getenv("WRONG_CHANNEL") ? NULL : u);
            if (getenv("EXTRA")) cb("+OTHER: 1",u);
            if (!getenv("NO_END")) cb("+CIREPI:1\r\n",u);
        }
    }
    if (s==0x20) cb(getenv("URC") ? getenv("URC") : "+CUSD: 0,\"sample\",15",u);
    return 0;
}
'''.replace('@PDU@', PDU))
        for args in (['-fPIC','-shared','fake.c','-o','fake.so'], ['main.c','-o','mipc','-ldl']):
            subprocess.run(['cc',*args],cwd=self.root,check=True)

    def invoke(self, action, data='', **env):
        return subprocess.run(['./mipc',action],cwd=self.root,input=data+'\n',timeout=3,
                              env=env,capture_output=True,text=True)

    def test_alarm_in_metrics_batch(self):
        result = self.invoke('metrics', ALARM_AT='AT+ICCID')
        self.assertEqual(result.returncode, -signal.SIGALRM)
        self.assertEqual(result.stdout, '### AT+CGSN\nOK\n\n### AT+CIMI\nOK\n\n')
        self.assertEqual(self.invoke('metrics', ALARM_AT='AT+CGSN').stdout, '')
        self.assertEqual(self.invoke('metrics').returncode, 0)

    def test_profile_allowlist(self):
        for value in (0, 1):
            self.assertEqual(self.invoke(f'AT+ESBP=5,"SBP_SKIP_GLOBAL_SKU_CA_BAND_CUSTOMIZATION",{value}').returncode, 0)
        for name in ('SBP_CHECKING_CA_WITH_RF_CAP', 'SBP_SKIP_GLOBAL_SKU_CA_BAND_CUSTOMIZATION'):
            self.assertEqual(self.invoke(f'AT+ESBP=7,"{name}"').returncode, 0)
        for cmd in ('AT+ESBP=5,"SBP_CHECKING_CA_WITH_RF_CAP",0',
                    'AT+ESBP=5,"SBP_SKIP_CA_CUSTOMIZATION",1',
                    'AT+ESBP=5,"SBP_SKIP_GLOBAL_SKU_CA_BAND_CUSTOMIZATION",2'):
            self.assertEqual(self.invoke(cmd).returncode, 3)

    def test_radio_commands(self):
        for command in ['AT+EMMCHLCK=1,7,0,1200,0','AT+EMMCHLCK=0','AT+E5GOPT=7',
                        'AT+EFMAXPWR=7,2,3,78,184,208,1']:
            self.assertEqual(self.invoke(command).returncode,0)
        for command in ['AT+EMMCHLCK=1,7,0,1,504','AT+EMMCHLCK=1,7,0,1,0;AT',
                        'AT+EMMCHLCK=1,11,0,1,0','AT+E5GOPT=0','AT+E5GOPT=3\rAT',
                        'AT+EFMAXPWR=7,1,78,233,1','AT+EFMAXPWR=7,2,78,78,184,208,1',
                        'AT+EFMAXPWR=7,2,78,184,1','AT+EFMAXPWR=4,1,3,184,1']:
            self.assertEqual(self.invoke(command).returncode,3)

    def test_only_selected_message(self):
        for op in ('delete','markread'):
            for store,pdu in [('ME',PDU),('SM',PDU[:-1]+'2')]:
                bad = self.invoke(op,store+' 1 '+pdu)
                self.assertNotEqual(bad.returncode,0)
                self.assertNotIn('AT+CMGD',bad.stderr)
                self.assertNotIn('AT+CMGR=1\n',bad.stderr)
            ok = self.invoke(op,'SM 1 '+PDU)
            self.assertEqual(ok.returncode,0,ok.stderr)
            self.assertEqual(ok.stdout,'')
            self.assertIn('AT+CMGR=1,1',ok.stderr)
            self.assertIn('AT+CMGD=1\n' if op=='delete' else 'AT+CMGR=1\n',ok.stderr)

    def test_no_retry_without_ack(self):
        result = self.invoke('send','0011000281000008AA020041',NO_ACK='1')
        self.assertNotEqual(result.returncode,0)
        self.assertEqual(result.stderr.count('AT+CMGS='),1)
        self.assertEqual(result.stderr.count('001100'),1)
        self.assertIn('\033',result.stderr)
        refused = self.invoke('send','0011000281000008AA020041',NO_PROMPT='1')
        self.assertNotIn('001100',refused.stderr)
        self.assertNotEqual(refused.returncode,0)
        self.assertEqual(self.invoke('send','0011000281000008AA020041').returncode,0)

    def test_framed_ucs2_on_primary_channel(self):
        frame = '\r\n041F04400438043204350442\r\n'
        result = self.invoke('ussd', '*000#', FRAME=frame)
        self.assertIn('+CUSD: 0,"041F04400438043204350442",72', result.stdout)
        self.assertEqual(result.stdout.count('+CUSD:'), 1)
        self.assertEqual(result.stderr.count('AT+CUSD='), 1)
        for flag in ('NO_START','NO_END','WRONG_CHANNEL','EXTRA'):
            self.assertIn('sample', self.invoke('ussd','*000#',FRAME=frame,**{flag:'1'}).stdout)
        for invalid in ('041F', '\r\n123456\r\n', '\r\nZZZZ\r\n', '\r\n'+'0041'*257+'\r\n'):
            self.assertIn('sample', self.invoke('ussd','*000#',FRAME=invalid).stdout)

    def test_late_network_refusal(self):
        # Exercise the actual wait budget without sleeping in the test.
        code = (self.root/'main.c').read_text()
        self.assertIn('poll(&fd, 1, 30000)',code)
        self.assertIn('alarm(ussd ? 38',code)
        result = self.invoke('ussd','*000#',URC='+CUSD: 4\r\n')
        self.assertIn('+CUSD: 4',result.stdout)
        self.assertEqual(result.stderr.count('AT+CUSD='),1)

    def test_async_ussd_and_rejections(self):
        self.assertIn('+CUSD:', self.invoke('ussd','*000#').stdout)
        merged = self.invoke('ussd','*000#',URC='+OTHER: 0\r\n +CUSD: 2,"a\nb",15\r\n+NEXT: 1')
        self.assertIn('+CUSD: 2,"a\nb",15',merged.stdout)
        self.assertNotIn('+OTHER',merged.stdout)
        self.assertNotIn('+NEXT',merged.stdout)
        for action,data in [('ussd','1;AT'),('AT+CMGD=1',''),('send','0'),('delete','all')]:
            result = self.invoke(action,data)
            self.assertNotEqual(result.returncode,0)
            self.assertEqual(result.stderr,'')


class Services(unittest.TestCase):
    @unittest.skipUnless(shutil.which('ucode'), 'requires ucode')
    def test_ussd_ack_is_not_a_reply(self):
        src = (SHARE/'ussd.sh').read_text()
        func = src[src.index('_fg_ussd()'):src.index('_native_ussd()')]
        with tempfile.TemporaryDirectory() as tmp:
            helper = Path(tmp)/'fg360-mipc'
            helper.write_text('#!/bin/sh\ncat >/dev/null\nprintf "%s\\n" "$FAKE"\n')
            helper.chmod(0o755)
            def run(reply):
                return subprocess.run(['sh','-c',func+'\n_fg_ussd send "*000#"'],
                                      env=dict(os.environ,RES=tmp,FAKE=reply),
                                      capture_output=True,text=True,timeout=3)
            self.assertNotEqual(run('OK').returncode,0)
            self.assertTrue(json.loads(run('OK\n+CUSD: 1,"menu",15').stdout)['actionRequired'])

            terminal = json.loads(run('OK\r\n+CUSD: 2, "message\nline"').stdout)
            self.assertFalse(terminal['actionRequired'])
            self.assertIn('message\nline', terminal['reply'])
            for code in (2,3,4,5):
                result = run(f'OK\n+CUSD: {code}')
                self.assertNotEqual(result.returncode,0)
                self.assertIn('error',json.loads(result.stdout))

    def test_firmware_gps(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            script = base/'gps.sh'
            init = base/'service'
            nmea = base/'nmea'
            script.write_text((SHARE/'gps.sh').read_text().replace('/dev/gpsdl0','/dev/null')
                              .replace('/dev/gps_emi',str(base/'emi'))
                              .replace('/etc/init.d/fg360-gnss',str(init))
                              .replace('/var/run/fg360-gnss/nmea',str(nmea)))
            (base/'lib.sh').write_text('secname() { echo m_ccci; }\n')
            (base/'uci').write_text('#!/bin/sh\nexit 1\n')
            (base/'uci').chmod(0o755)
            init.write_text('#!/bin/sh\ncase "$1" in start) touch "$GPS_TMP/on";; stop) rm -f "$GPS_TMP/on";; running) test -f "$GPS_TMP/on";; esac\n')
            init.chmod(0o755)
            env=dict(os.environ,GPS_RES=tmp,GPS_TMP=tmp,PATH=tmp+':'+os.environ['PATH'])
            def run(op):
                return json.loads(subprocess.check_output(['sh',script,op,'for=ccci'],env=env,text=True,timeout=4))
            self.assertTrue(run('caps')['pending'])
            waiting = run('status')
            self.assertEqual((waiting['family'], waiting['supported'], waiting['busy']), ('fg360', 0, 1))
            self.assertEqual(run('on')['ok'], 0)
            self.assertFalse((base/'on').exists())
            (base/'emi').symlink_to('/dev/null')
            self.assertEqual(run('caps')['family'],'fg360')
            (base/'sleep').write_text('#!/bin/sh\nexit 0\n')
            (base/'sleep').chmod(0o755)
            # Minimal OpenWrt images have BusyBox date -r but no stat applet.
            (base/'stat').write_text('#!/bin/sh\nexit 127\n')
            (base/'stat').chmod(0o755)
            nmea.write_text('stale')
            self.assertEqual(run('on')['ok'], 0)
            self.assertFalse((base/'on').exists())
            nmea.unlink()
            self.assertEqual(run('on')['ok'], 0)
            self.assertFalse((base/'on').exists())
            init.write_text(init.read_text().replace('touch ', 'echo "$GSV" >"$GPS_TMP/nmea"; touch '))
            env['GSV']='$GPGSV,1,1,03,01,00,000,10*00'
            self.assertEqual(run('on')['ok'], 1)
            self.assertEqual(run('status')['state'],'on')
            run('off')
            self.assertEqual(run('status')['state'],'off')
