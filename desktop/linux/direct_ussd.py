"""One MBIM USSD transaction on the direct owner's shared proxy."""
import ctypes as c
import json
from pathlib import Path
import re
import subprocess
import sys

from connection import NetworkError

ACTIONS = {'ussd.start': 0, 'ussd.reply': 1, 'ussd.cancel': 2}


def encode(action, code):
    if action == 'ussd.cancel' and code == '':
        return 0, b''
    if action not in ('ussd.start', 'ussd.reply') or not isinstance(code, str) or not re.fullmatch(r'[0-9*+#]{1,160}', code):
        raise ValueError('Invalid USSD code')
    # Digits and the three dial symbols have identical ASCII and GSM codes.
    # Pad the seven spare bits with CR so the network doesn't see a trailing @.
    if len(code) % 8 == 7:
        code += '\r'
    bits = sum(ord(char) << (7 * pos) for pos, char in enumerate(code))
    return 0x0f, bits.to_bytes((7 * len(code) + 7) // 8, 'little')


def decode(kind, dcs, data):
    from usb_sms import septets
    if kind not in (0, 1):
        errors = {2: 'Сеть завершила сеанс USSD.', 3: 'USSD занят другим приложением.',
                  4: 'Операция USSD не поддерживается.', 5: 'Сеть не ответила на USSD.'}
        return {'error': errors.get(kind, 'Ошибка ответа USSD.')}
    if dcs in (0x48, 0x08, 0x11):
        text = data.decode('utf-16-be')
    elif dcs in (0, 0x0f, 0x40):
        text = septets(data, 0, len(data) * 8 // 7).rstrip('\r')
    else:
        raise ValueError('Unknown USSD encoding')
    return {'text': text, 'reply': kind == 1}


def build(lib, action, code, error):
    from qmi_thermal import PTR, U, ERR, binding
    new = binding(lib, 'mbim_message_ussd_set_new', PTR, U, U, U, PTR, ERR)
    dcs, payload = encode(action, code)
    return new(ACTIONS[action], dcs, len(payload), payload or None, error)


def parse(lib, reply, cancel=False, notification=False):
    from qmi_thermal import PTR, U, ERR, binding, error_free
    if not notification:
        status = binding(lib, 'mbim_message_command_done_get_status_code', U, PTR)(reply)
        if status:
            name = binding(lib, 'mbim_status_error_get_string', c.c_char_p, U)(status)
            reason = name.decode('ascii', 'replace') if name else 'unknown'
            return {'error': f'Модем отклонил запрос USSD через MBIM ({reason}, {status}).'}
        if cancel:
            return {'text': '', 'reply': False}
    function = 'mbim_message_ussd_' + ('notification' if notification else 'response') + '_parse'
    read = binding(lib, function, c.c_int, PTR, c.POINTER(U), c.POINTER(U), c.POINTER(U),
                   c.POINTER(U), c.POINTER(PTR), ERR)
    kind, session, dcs, size, data, error = U(), U(), U(), U(), PTR(), PTR()
    if not read(reply, c.byref(kind), c.byref(session), c.byref(dcs),
                c.byref(size), c.byref(data), c.byref(error)):
        if error.value:
            error_free(error)
        return {'error': 'Модем подтвердил USSD без корректного ответа MBIM.', 'empty': True}
    if size.value > 4096 or (size.value and not data):
        return {'error': 'Некорректная длина ответа USSD.'}
    try:
        return decode(kind.value, dcs.value, c.string_at(data, size.value) if size.value else b'')
    except ValueError:
        return {'error': f'Не удалось прочитать ответ USSD (DCS {dcs.value}, {size.value} байт).'}


class Transaction:
    """Some MBIM implementations indicate the reply separately from COMMAND_DONE."""
    def __init__(self, action):
        self.action = action
        self.indication = None
        self.stage = 'open'

    def observe(self, lib, dev):
        from qmi_thermal import ASYNC, PTR, U, binding, go, signal_connect
        service = binding(lib, 'mbim_message_indicate_status_get_service', U, PTR)
        detach = binding(go, 'g_signal_handler_disconnect', None, PTR, c.c_ulong)

        @ASYNC
        def received(_dev, message, _data):
            if self.indication is None and service(message) == 3:  # MBIM_SERVICE_USSD
                self.indication = parse(lib, message, notification=True)

        handler = signal_connect(dev, b'device-indicate-status', received, None, None, 0)
        self.stage = 'send'

        def disconnect(keep_alive=received):
            if handler:
                detach(dev, handler)
        return disconnect

    def complete(self, lib, reply):
        from gi.repository import GLib
        self.stage = 'parse'
        result = parse(lib, reply, self.action == 'ussd.cancel')
        if self.action == 'ussd.cancel' or result.get('text') or result.get('reply'):
            return result
        if not self.indication and ('error' not in result or result.get('empty')):
            loop = GLib.MainLoop()
            remaining = 30

            def check():
                nonlocal remaining
                remaining -= 1
                if self.indication or not remaining:
                    loop.quit()
                    return False
                return True

            GLib.timeout_add(100, check)
            loop.run()
        return self.indication or result

    def run(self, port, code):
        from direct_sms import mbim_exchange
        try:
            return mbim_exchange(port, lambda lib, err: build(lib, self.action, code, err),
                                 self.complete, 22, self.observe if self.action != 'ussd.cancel' else None)
        except (AttributeError, OSError, RuntimeError, ValueError) as exc:
            if self.indication:
                return self.indication
            if 'timeout' in str(exc).lower() or 'timed out' in str(exc).lower():
                return {'error': 'Истекло время ожидания USSD через MBIM.'}
            return {'error': {'open': 'Не удалось открыть MBIM через прокси.',
                              'send': 'Сбой передачи запроса USSD через MBIM.',
                              'parse': 'Ошибка чтения ответа USSD через MBIM.'}[self.stage]}


def exchange(port, action, code):
    # Keep GLib's main loop separate from polling. Do not put codes into argv
    # or retry a timed-out request, which may have changed a subscription.
    encode(action, code)
    try:
        job = subprocess.run([sys.executable, '-EsB', str(Path(__file__)), port, action],
                             input=code, text=True, capture_output=True, timeout=30, check=True)
        result = json.loads(job.stdout)
    except subprocess.TimeoutExpired as exc:
        raise NetworkError('Служба USSD не ответила за 30 секунд.') from exc
    except subprocess.CalledProcessError as exc:
        raise NetworkError(f'Обработчик USSD завершился с кодом {exc.returncode}.') from exc
    except (OSError, ValueError) as exc:
        raise NetworkError('Сбой запуска или чтения результата службы USSD.') from exc
    if 'error' in result:
        raise NetworkError(result['error'])
    return result


if __name__ == '__main__':
    port, action = sys.argv[1:]
    print(json.dumps(Transaction(action).run(port, sys.stdin.read(161))))
