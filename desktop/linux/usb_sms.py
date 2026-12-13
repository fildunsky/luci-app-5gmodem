"""Read a PDU-mode SMS store on an explicitly enabled, unbound USB function."""
from datetime import datetime
import re
from time import monotonic

import usb_at

# 3GPP TS 23.038 default alphabet and extension table.
_GSM = ("@£$¥èéùìòÇ\nØø\rÅåΔ_ΦΓΛΩΠΨΣΘΞ\x1bÆæßÉ"
        " !\"#¤%&'()*+,-./0123456789:;<=>?¡ABCDEFGHIJKLMNOPQRSTUVWXYZÄÖÑÜ§"
        "¿abcdefghijklmnopqrstuvwxyzäöñüà")
_EXT = {10: '\f', 20: '^', 40: '{', 41: '}', 47: '\\', 60: '[', 61: '~', 62: ']', 64: '|', 101: '€'}


def septets(data, offset, count):
    if count < 0 or offset + 7 * count > len(data) * 8:
        raise ValueError('Truncated SMS')
    bits = int.from_bytes(data, 'little') >> offset
    result, escape = [], False
    for _ in range(count):
        code = bits & 127
        bits >>= 7
        if escape:
            result.append(_EXT.get(code, '�'))
            escape = False
        elif code == 27:
            escape = True
        else:
            result.append(_GSM[code])
    return ''.join(result)


def deliver(pdu):
    """SMS-DELIVER. Pass multipart indices to the same LuCI merge as sms_tool."""
    data = pdu[1 + pdu[0]:] if pdu else b''
    if len(data) < 13 or data[0] & 3:
        raise ValueError('Expected SMS-DELIVER')
    length, kind = data[1:3]
    pos = 3 + (length + 1) // 2
    if len(data) < pos + 10:
        raise ValueError('Truncated SMS header')
    address = data[3:pos]
    if kind & 0x70 == 0x50:
        sender = septets(address, 0, length * 4 // 7)
    else:
        digits = ''.join(f'{v & 15:x}{v >> 4:x}' for v in address)[:length]
        sender = ('+' if kind & 0x70 == 0x10 else '') + digits
    dcs = data[pos + 1]
    clock = [(v & 15) * 10 + (v >> 4) for v in data[pos + 2:pos + 8]]
    clock[0] += 2000
    stamp = datetime(*clock).strftime('%Y-%m-%d %H:%M:%S')
    size, body = data[pos + 9], data[pos + 10:]
    header, reference, total, part = 0, 0, 1, 1
    if data[0] & 64:
        if not body or body[0] >= len(body):
            raise ValueError('Truncated SMS header')
        header, i = 1 + body[0], 1
        while i < header:
            if i + 2 > header or i + 2 + body[i + 1] > header:
                raise ValueError('Invalid UDH element')
            key, n = body[i:i + 2]
            i += 2
            if (key, n) in ((0, 3), (8, 4)):
                reference = int.from_bytes(body[i:i + n - 2], 'big')
                total, part = body[i + n - 2:i + n]
                if not 1 <= part <= total:
                    raise ValueError('Invalid SMS part')
            i += n
    if dcs & 0xc0 == 0 and dcs & 0x20:
        raise ValueError('Compressed SMS')
    if dcs & 0xf0 == 0xe0 or (dcs < 0x80 and dcs & 12 == 8):
        if not header <= size <= len(body):
            raise ValueError('Invalid UCS2 length')
        text = body[header:size].decode('utf-16-be', 'replace')
    elif (dcs < 0x80 and not dcs & 12) or dcs & 0xf0 in (0xc0, 0xd0) or dcs & 0xfc == 0xf0:
        start = (header * 8 + 6) // 7
        text = septets(body, start * 7, size - start)
    else:
        raise ValueError('Not a text SMS')
    return dict(number=sender, time=stamp, text=text, reference=reference, total=total, part=part)


def listing(transfer, status):
    # 1/2/3 never request unread records. Only an explicit import requests 4.
    if status not in (1, 2, 3, 4):
        raise ValueError('Invalid SMS list')
    transfer(f'AT+CMGL={status}\r'.encode(), 350)
    result = bytearray()
    deadline = monotonic() + 4
    while monotonic() < deadline and len(result) < 131072:
        chunk = transfer(b'', max(1, int((deadline - monotonic()) * 1000)))
        if not chunk:
            break
        result.extend(chunk)
        if result.endswith(b'OK\r\n'):
            lines = [line.strip() for line in result.splitlines() if line.strip()]
            items = {}
            for i, line in enumerate(lines):
                if not line.startswith(b'+CMGL:'):
                    continue
                match = re.fullmatch(rb'\+CMGL: *(\d+), *([0-3]), *(?:"")?, *(\d+)', line)
                if not match or not re.fullmatch(rb'(?:[\da-fA-F]{2}){2,256}', lines[i + 1]):
                    raise ValueError('Invalid SMS record')
                index, flag, length = map(int, match.groups())
                pdu = bytes.fromhex(lines[i + 1].decode('ascii'))
                if length != len(pdu) - 1 - pdu[0] or index in items or status not in (4, flag):
                    raise ValueError('Inconsistent SMS list')
                items[index] = (flag, pdu)
            return items
        if re.search(rb'(?:^|[\r\n])(?:\+CM[ES] )?ERROR', result):
            break
    raise ValueError('SMS list unavailable')


class Inbox(list):
    """Separate occupied slots from displayed texts and outstanding unread slots."""
    def __init__(self, store, used, capacity, unread):
        super().__init__()
        self.store, self.used, self.capacity, self.unread = store, used, capacity, unread


def read(panel, include_new=False):
    if not usb_at.sms_enabled(panel.vidpid):
        raise ValueError('USB SMS unavailable')
    info = usb_at.channel(panel)
    if not info:
        raise ValueError('No USB SMS port')
    with usb_at.claim(panel, info) as transfer:
        usb_at.drain(transfer)
        if usb_at.read_reply(transfer, 'AT+CMGF?', 'CMGF').replace(' ', '') != '+CMGF:0':
            raise ValueError('Not in PDU mode')
        def storage():
            line = usb_at.read_reply(transfer, 'AT+CPMS?', 'CPMS').replace(' ', '')
            match = re.match(r'^\+CPMS:"(SM|ME|MT)",(\d{1,4}),(\d{1,4})(?:,|$)', line)
            if not match or int(match[2]) > int(match[3]):
                raise ValueError('SMS storage unavailable')
            return match[1], int(match[2]), int(match[3])
        store, used, capacity = before = storage()
        if not used:
            return Inbox(store, used, capacity, 0)
        if include_new:
            records = listing(transfer, 4)
            count = len(records)
        else:
            records = listing(transfer, 1)
            count = len(records)
            if count < used:
                count += len(listing(transfer, 2)) + len(listing(transfer, 3))
        if storage() != before or count > used or (include_new and count != used):
            raise ValueError('SMS storage changed')
        result = Inbox(store, used, capacity, used - count)
        for index, (flag, pdu) in records.items():
            if flag in (0, 1):
                try:
                    row = deliver(pdu)
                except ValueError:
                    continue  # Non-text SMS still occupy a slot.
                result.append(dict(row, id=f'usb/{index}', outgoing=False))
        return result
