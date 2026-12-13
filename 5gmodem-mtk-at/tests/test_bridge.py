"""Run the actual bridge against a local simulated modem and a real PTY."""
import os
from pathlib import Path
import select
import socket
import subprocess
import tempfile
import threading
import time
import unittest


class BridgeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.binary = Path(temp.name) / 'usock'
        source = Path(__file__).resolve().parents[1] / 'src/usock.c'
        subprocess.run(['cc', '-Wall', '-Wextra', '-Werror', '-O2',
                        str(source), '-o', str(cls.binary)], check=True)

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.mux = str(root / 'mux')
        self.tty = root / 'tty'
        self.server = self.sock()
        self.server.bind(str(root / 'modem'))
        self.server.listen()
        self.proc = subprocess.Popen([self.binary, '-b', root / 'modem', self.tty],
                                     env=dict(os.environ, USOCK_MUX=self.mux,
                                              USOCK_URC=str(root / 'events')))
        self.addCleanup(self.stop)
        for _ in range(200):
            if os.path.exists(self.mux):
                break
            self.assertIsNone(self.proc.poll())
            time.sleep(.01)
        else:
            self.fail('bridge did not start')

    def stop(self):
        self.proc.terminate()
        self.proc.wait(timeout=3)

    def sock(self):
        s = socket.socket(socket.AF_UNIX)
        self.addCleanup(s.close)
        s.settimeout(8)
        return s

    def request(self, data=b'AT\r'):
        s = self.sock()
        s.connect(self.mux)
        s.sendall(data)
        return s

    def modem(self, expected=b'AT\r'):
        s, _ = self.server.accept()
        self.addCleanup(s.close)
        s.settimeout(8)
        self.assertEqual(s.recv(128), expected)
        return s

    def response(self, s):
        chunks = []
        while chunk := s.recv(16384):
            chunks.append(chunk)
        return b''.join(chunks)

    def check_next(self, modem, client):
        self.assertEqual(modem.recv(128), b'AT+NEXT\r')
        reply = b'\r\n+NEXT: 1\r\nOK\r\n'
        modem.sendall(reply)
        self.assertEqual(self.response(client), reply)

    def test_slow_consumer_and_split_result(self):
        client = self.request()
        modem = self.modem()
        data = b'12345678' * 65536 + b'\r\nO'
        writer = threading.Thread(target=modem.sendall, args=(data,))
        writer.start()
        time.sleep(.1)
        received = client.makefile('rb')
        with received:
            self.assertEqual(received.read(len(data)), data)
            writer.join(3)
            self.assertFalse(writer.is_alive())
            modem.sendall(b'K\r\n')
            self.assertEqual(received.read(), b'K\r\n')

    def test_stalled_consumer_does_not_hold_or_mix_replies(self):
        first = self.request()
        modem = self.modem()
        second = self.request(b'AT+NEXT\r')
        modem.sendall(b'12345678' * 131072)
        self.assertFalse(select.select([modem], [], [], .1)[0])
        modem.sendall(b'\r\nERROR\r\n')
        self.check_next(modem, second)
        self.assertLess(len(self.response(first)), 1048576)

    def test_disconnect_before_final(self):
        client = self.request()
        modem = self.modem()
        client.close()
        second = self.request(b'AT+NEXT\r')
        modem.sendall(b'\r\n+FIRST: 42\r\n')
        self.assertFalse(select.select([modem], [], [], .1)[0])
        modem.sendall(b'\r\nOK\r\n')
        self.check_next(modem, second)

    def test_sms_prompt_and_disconnect(self):
        client = self.request(b'AT+CMGS=2\r')
        modem = self.modem(b'AT+CMGS=2\r')
        modem.sendall(b'\r\n> ')
        self.assertEqual(client.recv(64), b'\r\n> ')
        client.sendall(b'0000\x1a')
        self.assertEqual(modem.recv(64), b'0000\x1a')
        modem.sendall(b'\r\n+CMGS: 1\r\nOK\r\n')
        self.assertEqual(self.response(client), b'\r\n+CMGS: 1\r\nOK\r\n')
        client = self.request(b'AT+CMGS=2\r')
        self.assertEqual(modem.recv(64), b'AT+CMGS=2\r')
        modem.sendall(b'\r\n> ')
        self.assertEqual(client.recv(64), b'\r\n> ')
        client.close()
        self.assertEqual(modem.recv(64), b'\x1b')
        modem.sendall(b'\r\nOK\r\n')
        self.check_next(modem, self.request(b'AT+NEXT\r'))

    def test_terminal_then_socket(self):
        fd = os.open(self.tty, os.O_RDWR | os.O_NOCTTY)
        with os.fdopen(fd, 'r+b', buffering=0) as tty:
            tty.write(b'AT\r')
            modem = self.modem()
            modem.sendall(b'\r\nOK\r\n')
            self.assertTrue(select.select([tty], [], [], 3)[0])
            self.assertEqual(tty.read(64), b'\r\nOK\r\n')
            self.check_next(modem, self.request(b'AT+NEXT\r'))


if __name__ == '__main__':
    unittest.main()
