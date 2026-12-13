"""Common QMI DMS/NAS masks for direct USB and integrated modems."""
import re
from struct import pack, unpack_from
from time import sleep


def tlv(tag, data):
    return pack('<BH', tag, len(data)) + data


def decode(data, result=True):
    fields = {}
    while data:
        tag, size = unpack_from('<BH', data)
        if len(data) < size + 3:
            raise ValueError('Short TLV')
        fields[tag] = data[3:size+3]
        data = data[size+3:]
    if result and fields.get(2) != bytes(4):
        raise ValueError('QMI request rejected')
    return fields


# QMI DMS band capability and NAS preference use the same bit positions.
# The additional 900 MHz GSM variants are selected as a group when supported.
BITS = {'2g': {850: 1 << 19, 900: (1 << 8) | (1 << 9) | (1 << 20), 1800: 1 << 7, 1900: 1 << 21},
        '3g': {1: 1 << 22, 2: 1 << 23, 3: 1 << 24, 4: 1 << 25, 5: 1 << 26,
               6: 1 << 27, 7: 1 << 48, 8: 1 << 49, 9: 1 << 50},
        'lte': {n: 1 << (n - 1) for n in range(1, 257)}}


def masks(data, dms=False):
    tags = {0x12: 1, 0x15: 0x10} if dms else {0x12: 0x12, 0x15: 0x15}
    out = {key: int.from_bytes(data[tag], 'little') for key, tag in tags.items()
           if len(data.get(tag, b'')) == 8}
    # DMS advertises an array of band numbers, NAS returns a 256-bit mask.
    ext = data.get(0x12 if dms else 0x23)
    if ext and dms:
        count = int.from_bytes(ext[:2], 'little')
        if len(ext) != 2 + count * 2:
            raise ValueError('Invalid LTE capability list')
        bands = {int.from_bytes(ext[i:i+2], 'little') for i in range(2, len(ext), 2)}
        if bands:
            if not all(1 <= n <= 256 for n in bands):
                raise ValueError('Invalid LTE capability')
            out[0x15] = sum(1 << (n-1) for n in bands)
    elif ext:
        if len(ext) != 32:
            raise ValueError('Invalid LTE preference')
        out[0x15] = int.from_bytes(ext, 'little')
    return out


def selection(capabilities, current, changes=None):
    """Only update requested, supported bits. Never send a mode or APN change."""
    changes = changes or {}
    if not isinstance(changes, dict) or set(changes) - BITS.keys():
        raise ValueError('Invalid band group')
    updated = current.copy()
    buttons = {}
    for kind, bits in BITS.items():
        key = 0x15 if kind == 'lte' else 0x12
        active = current.get(key, 0)
        allowed = {n: mask & capabilities.get(key, 0) for n, mask in bits.items()
                   if mask & capabilities.get(key, 0) and key in current}
        suffix = '' if kind == 'lte' else kind
        buttons['supported' + suffix] = [{'band': n} for n in allowed]
        buttons['enabled' + suffix] = [n for n, mask in allowed.items() if active & mask]
        if kind in changes:
            text = changes[kind]
            if text == 'default':
                selected = set(allowed)
            elif isinstance(text, str) and re.fullmatch(r'[0-9]{1,4}( [0-9]{1,4}){0,63}', text):
                selected = set(map(int, text.split()))
            else:
                raise ValueError('Invalid band selection')
            if not selected or not selected <= allowed.keys():
                raise ValueError('Unsupported band')
            updated[key] = (updated[key] & ~sum(allowed.values())) | sum(allowed[n] for n in selected)
    return buttons, updated


def manage(nas, caps, changes):
    prefs = nas(0x34)
    before = masks(prefs)
    extended = bool(prefs.get(0x23))
    if not extended and caps.get(0x15, 0).bit_length() > 64:
        # A legacy write cannot preserve the missing high bits.
        caps = {k: v for k, v in caps.items() if k != 0x15}
    buttons, wanted = selection(caps, before, changes)
    fields = b''.join(tlv(0x24, mask.to_bytes(32, 'little')) if extended and tag == 0x15
                      else tlv(tag, pack('<Q', mask)) for tag, mask in wanted.items() if mask != before[tag])
    if fields:
        nas(0x33, fields + tlv(0x17, bytes([1])))
        # NAS acknowledges before the new preference is visible. Retry only
        # the read, never re-send a write or restart the network owner.
        for delay in (.12, .28, .5, 1):
            sleep(delay)
            after = masks(nas(0x34))
            if all(key in after and not (after[key] ^ mask) & caps.get(key, 0)
                   for key, mask in wanted.items()):
                break
        else:
            raise ValueError('Modem did not confirm bands')
        buttons, _ = selection(caps, after)
    return buttons
