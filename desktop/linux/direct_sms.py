"""Read SMS-DELIVER through the same WDM proxy as the direct link owner."""
import ctypes as c
from ctypes.util import find_library
import json
import re
from struct import pack, unpack_from
import sys

from usb_sms import deliver


class Record(c.Structure):
    _fields_ = [('index', c.c_uint32), ('status', c.c_uint32), ('size', c.c_uint32), ('data', c.c_void_p)]


def mbim_parse(lib, reply):
    from qmi_thermal import PTR, U, ERR, binding, check_error
    array = c.POINTER(c.POINTER(Record))
    result = binding(lib, 'mbim_message_response_get_result', c.c_int, PTR, U, ERR)
    parse = binding(lib, 'mbim_message_sms_read_response_parse', c.c_int,
                    PTR, c.POINTER(U), c.POINTER(U), c.POINTER(array), PTR, ERR)
    free = binding(lib, 'mbim_sms_pdu_read_record_array_free', None, array)
    kind, count, messages, error = U(), U(), array(), PTR()
    if not result(reply, 0x80000003, c.byref(error)):
        check_error(error)
        raise ValueError('SMS service unavailable')
    if not parse(reply, c.byref(kind), c.byref(count), c.byref(messages), None, c.byref(error)):
        check_error(error)
        raise ValueError('Invalid SMS response')
    try:
        if kind.value or count.value > 4096 or (count.value and not messages):
            raise ValueError('Invalid PDU list')
        records = []
        for i in range(count.value):
            record = messages[i].contents
            if record.status in (0, 1) and record.data and 0 < record.size <= 256:
                records.append((record.index, record.status == 0, c.string_at(record.data, record.size)))
        return records
    finally:
        if messages:
            free(messages)


def mbim_read(port):
    def request(lib, error):
        from qmi_thermal import PTR, U, ERR, binding
        query = binding(lib, 'mbim_message_sms_read_query_new', PTR, U, U, U, ERR)
        return query(0, 0, 0, error)  # PDU, all records
    return mbim_exchange(port, request, mbim_parse, 6)


def mbim_exchange(port, build, parse, timeout, observe=None):
    from qmi_thermal import PTR, U, ERR, ASYNC, binding, check_error, file_new, invoke, unref
    lib = c.CDLL(find_library('mbim-glib') or 'libmbim-glib.so.4')
    new = binding(lib, 'mbim_device_new', None, PTR, PTR, ASYNC, PTR)
    finish = binding(lib, 'mbim_device_new_finish', PTR, PTR, ERR)
    start = binding(lib, 'mbim_device_open_full', None, PTR, U, U, PTR, ASYNC, PTR)
    opened = binding(lib, 'mbim_device_open_full_finish', c.c_int, PTR, PTR, ERR)
    close = binding(lib, 'mbim_device_close', None, PTR, U, PTR, ASYNC, PTR)
    closed = binding(lib, 'mbim_device_close_finish', c.c_int, PTR, PTR, ERR)
    send = binding(lib, 'mbim_device_command', None, PTR, PTR, U, PTR, ASYNC, PTR)
    received = binding(lib, 'mbim_device_command_finish', PTR, PTR, PTR, ERR)
    release = binding(lib, 'mbim_message_unref', None, PTR)
    file = file_new(port.encode())
    try:
        dev = invoke(new, (file,), finish, True)
    finally:
        unref(file)
    try:
        invoke(start, (dev, 1, 3), opened)  # MBIM_DEVICE_OPEN_FLAGS_PROXY
        disconnect = None
        try:
            if observe:
                disconnect = observe(lib, dev)
            error = PTR()
            request = build(lib, c.byref(error))
            check_error(error)
            if not request:
                raise ValueError('Invalid MBIM request')
            try:
                reply = invoke(send, (dev, request, timeout), received)
            finally:
                release(request)
            try:
                return parse(lib, reply)
            finally:
                release(reply)
        finally:
            if disconnect:
                disconnect()
            invoke(close, (dev, 2), closed)
    finally:
        unref(dev)


def wms_store(call, store):
    listing = call(0x31, [(1, bytes([store])), (0x12, b'\x01')])
    if len(listing) < 4:
        raise ValueError('Incomplete WMS list')
    count, = unpack_from('<I', listing)
    if count > 4096 or len(listing) != 4 + 5 * count:
        raise ValueError('Invalid WMS list')
    records = []
    for pos in range(4, len(listing), 5):
        index, tag = unpack_from('<IB', listing, pos)
        if tag not in (0, 1):
            continue
        data = call(0x22, [(1, pack('<BI', store, index)), (0x10, b'\x01')])
        if len(data) < 4 or len(data) != 4 + int.from_bytes(data[2:4], 'little'):
            raise ValueError('Incomplete WMS record')
        if data[0] in (0, 1) and data[1] == 6:
            # NV and UIM have independent slot numbers.
            records.append((index * 2 + store, tag == 1, data[4:]))
    return records


def qmi_read(port, mbim):
    from qmi_thermal import ask, proxy_device, qmi_client
    with proxy_device(port, mbim) as dev, qmi_client(dev, 5) as cid:
        sequence = 0

        def call(message, fields):
            nonlocal sequence
            sequence += 1
            return ask(dev, 5, cid, sequence, message, fields, [1])[0]

        records = []
        supported = False
        for store in (0, 1):
            try:
                records.extend(wms_store(call, store))
                supported = True
            except RuntimeError as error:
                if not str(error).startswith('QMI 0x31 error'):
                    raise
        if not supported:
            raise ValueError('No WMS store')
        return records


def inbox(port, protocol):
    if not re.fullmatch(r'/dev/cdc-wdm[0-9]+', port) or protocol not in ('mbim', 'mbim-qmi', 'qmi'):
        raise ValueError('Unsupported port')
    if protocol == 'qmi':
        records = qmi_read(port, False)
    else:
        try:
            records = mbim_read(port)
        except (RuntimeError, ValueError):
            if protocol != 'mbim-qmi':
                raise
            records = None
        if not records and protocol == 'mbim-qmi':
            try:
                records = qmi_read(port, True)
            except (RuntimeError, ValueError):
                if records is None:
                    raise
    rows = []
    for index, unread, pdu in records:
        try:
            row = deliver(pdu)
        except ValueError:
            continue  # Non-text PDU or unsupported coding.
        rows.append(dict(row, id=f'direct/{index}', outgoing=False, unread=unread))
    return rows


if __name__ == '__main__':
    try:
        print(json.dumps(inbox(*sys.argv[1:]), ensure_ascii=False))
    except (OSError, RuntimeError, ValueError):
        sys.exit(1)
