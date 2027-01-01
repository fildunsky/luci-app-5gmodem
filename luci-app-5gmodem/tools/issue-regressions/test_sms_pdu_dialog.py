"""Replay a serial SMS submission against a PTY. No real modem or network."""
import os
from pathlib import Path
import pty
import select
import shutil
import subprocess
import tempfile
import time
import unittest

from test_runtime_audit import SHARE, function


class SmsDialog(unittest.TestCase):
    def exchange(self, prompt=b'\r\n> ', result=b'\r\n+CMGS: 0\r\nOK\r\n', mode=b'\r\nOK\r\n',
                 delay=0, command='CMGS', message='Проверка отправки на имитатор 1'):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        directory = Path(tmp.name)
        (directory/'awk').symlink_to(shutil.which('busybox'))
        functions = ['_send_one', '_send_pdu', '_sms_pdu_wait', '_sms_pdu_cause']
        script = '\n'.join(function(name, 'smsbridge.sh') for name in functions)
        script = script.replace('_sms_pdu_wait submit 25', '_sms_pdu_wait submit 1')
        script = script.replace('_sms_pdu_wait prompt 8', '_sms_pdu_wait prompt 4')
        script += r'''
_port_is_mm() { return 1; }
_port_proxy_mm() { return 1; }
_sms_tdtech() { return 1; }
at_lock() { return 0; }
_smstool() { echo sms_tool; }
_smstool_at() { echo sms_tool; }
_sms_run() {
 case "$*" in
   *CEER*) printf 'AT+CEER\r\n+CEER: 42\r\nOK\r\n' ;;
   *) echo fallback; return 1 ;;
 esac
}
logger() { echo "$*"; }
_send_one "$PORT" +00000000000 "$TEXT" slow
'''
        master, slave = pty.openpty()
        self.addCleanup(os.close, master)
        self.addCleanup(os.close, slave)
        env = dict(os.environ, SMS_PDU_CMD=command, PORT=os.ttyname(slave), RES=str(SHARE), TEXT=message,
                   PATH=str(directory)+':'+os.environ['PATH'])
        self.wire = b''
        with subprocess.Popen(['busybox','ash','-c',script], env=env, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, text=True) as proc:
            try:
                deadline = time.monotonic() + 8
                responded = requested = submitted = False
                target = None
                while time.monotonic() < deadline:
                    if target is not None and time.monotonic() >= target:
                        os.write(master, prompt)
                        target = None
                    if not select.select([master], [], [], .025)[0]:
                        if proc.poll() is not None:
                            break
                        continue
                    self.wire += os.read(master, 4096)
                    if not responded and b'AT+CMGF=0\r' in self.wire:
                        responded = True
                        os.write(master, mode)
                    if not requested and ('AT+'+command+'=').encode() in self.wire:
                        requested = True
                        os.write(master, self.wire.split(b'\r')[-2]+b'\r\r\n+CMTI: "ME",1\r\n')
                        target = time.monotonic() + delay
                    if not submitted and b'\x1a' in self.wire:
                        self.assertIsNone(target, 'payload sent before input prompt')
                        submitted = True
                        os.write(master, result)
                out, err = proc.communicate(timeout=1)
                self.assertEqual(err, '')
                return proc.returncode, out
            finally:
                if proc.poll() is None:
                    proc.kill()

    def test_submit_error_keeps_phase_and_cause_without_number(self):
        rc, log = self.exchange(result=b'\r\n+CMS ERROR: 500\r\n')
        self.assertEqual(rc, 1)
        self.assertIn(b'AT+CMGS=76\r', self.wire)
        self.assertEqual(self.wire.count(b'\x1a'), 1)
        self.assertIn('submit', log)
        self.assertIn('+CMS ERROR: 500', log)
        self.assertIn('+CEER: 42', log)
        self.assertNotIn('AT+CEER', log)
        self.assertNotIn('+00000000000', log)

    def test_rejected_prompt_never_writes_body(self):
        rc, log = self.exchange(prompt=b'\r\n+CMS ERROR: 500\r\n', message='Test')
        self.assertEqual(rc, 1)
        self.assertIn('prompt', log)
        self.assertNotIn(b'\x1a', self.wire)
        self.assertNotIn('fallback', log)

    def test_mode_failure_stops_before_cmgs(self):
        rc, log = self.exchange(mode=b'\r\nERROR\r\n')
        self.assertEqual(rc, 1)
        self.assertIn('mode', log)
        self.assertNotIn(b'AT+CMGS', self.wire)

    def test_delayed_prompt_without_newline(self):
        self.assertEqual(self.exchange(delay=2.2), (0,''))
        self.assertEqual(self.wire.count(b'\x1a'), 1)

    def test_echo_and_urc_do_not_replace_missing_prompt(self):
        rc, log = self.exchange(prompt=b'\r\n+CMTI: "ME",2\r\n', message='Test')
        self.assertEqual(rc, 1)
        self.assertIn('prompt', log)
        self.assertNotIn(b'\x1a', self.wire)
        self.assertIn(b'\x1b', self.wire)
        self.assertNotIn('fallback', log)

    def test_storage_command_cannot_fall_back_to_sending(self):
        rc, log = self.exchange(result=b'\r\n+CMS ERROR: 500\r\n', command='CMGW', message='Test')
        self.assertEqual(rc, 1)
        self.assertIn(b'AT+CMGW=', self.wire)
        self.assertNotIn('fallback', log)
        self.assertNotIn(b'AT+CMGS=', self.wire)

    def test_gsm7_fallback_still_available_after_confirmed_rejection(self):
        rc, log = self.exchange(result=b'\r\n+CMS ERROR: 500\r\n', message='Test')
        self.assertEqual(rc, 1)
        self.assertIn('fallback', log)

    def test_missing_reference_is_uncertain_even_with_echo_and_ok(self):
        rc, log = self.exchange(result=b'\r\n001100DEADBEEF\r\nOK\r\n', message='Test')
        self.assertEqual(rc, 4)
        self.assertNotIn('fallback', log)
        self.assertNotIn('DEADBEEF', log)
        self.assertNotIn('AT+CEER', log)
        self.assertEqual(self.wire.count(b'\x1a'), 1)
