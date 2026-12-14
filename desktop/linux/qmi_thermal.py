"""Read Qualcomm TS sensors through a shared QMI or MBIM connection."""

from contextlib import contextmanager
import ctypes as c
from ctypes.util import find_library
from math import isfinite
import re
import struct
import sys
from gi.repository import GLib


# TS requests and indications use the QMI TLVs defined by thermal_sensor_service_v01.

PTR = c.c_void_p
U = c.c_uint
B = c.c_uint8
H = c.c_uint16
ERR = c.POINTER(PTR)
ASYNC = c.CFUNCTYPE(None, PTR, PTR, PTR)
TS = 0x17
FLAGS = (1 << 6) | (1 << 7) | (1 << 9)  # Proxy, MBIM, receive indications.


def binding(library, name, result, *args):
    function = getattr(library, name)
    function.restype = result
    function.argtypes = args
    return function


qmi = c.CDLL(find_library("qmi-glib") or "libqmi-glib.so.5")
gio = c.CDLL(find_library("gio-2.0"))
go = c.CDLL(find_library("gobject-2.0"))
g = c.CDLL(find_library("glib-2.0"))
file_new = binding(gio, "g_file_new_for_path", PTR, c.c_char_p)
unref = binding(go, "g_object_unref", None, PTR)
error_free = binding(g, "g_error_free", None, PTR)
signal_connect = binding(go, "g_signal_connect_data", c.c_ulong, PTR, c.c_char_p, ASYNC, PTR, PTR, U)
signal_disconnect = binding(go, "g_signal_handler_disconnect", None, PTR, c.c_ulong)
new = binding(qmi, "qmi_device_new", None, PTR, PTR, ASYNC, PTR)
new_finish = binding(qmi, "qmi_device_new_finish", PTR, PTR, ERR)
open_device = binding(qmi, "qmi_device_open", None, PTR, U, U, PTR, ASYNC, PTR)
open_finish = binding(qmi, "qmi_device_open_finish", c.c_int, PTR, PTR, ERR)
close = binding(qmi, "qmi_device_close_async", None, PTR, U, PTR, ASYNC, PTR)
close_finish = binding(qmi, "qmi_device_close_finish", c.c_int, PTR, PTR, ERR)
command = binding(qmi, "qmi_device_command_full", None, PTR, PTR, PTR, U, PTR, ASYNC, PTR)
command_finish = binding(qmi, "qmi_device_command_full_finish", PTR, PTR, PTR, ERR)
message_new = binding(qmi, "qmi_message_new", PTR, c.c_int, B, H, H)
message_unref = binding(qmi, "qmi_message_unref", None, PTR)
tlv_get = binding(qmi, "qmi_message_get_raw_tlv", PTR, PTR, B, c.POINTER(H))
tlv_add = binding(qmi, "qmi_message_add_raw_tlv", c.c_int, PTR, B, c.c_char_p, c.c_size_t, ERR)
service = binding(qmi, "qmi_message_get_service", c.c_int, PTR)
client = binding(qmi, "qmi_message_get_client_id", B, PTR)
message_id = binding(qmi, "qmi_message_get_message_id", H, PTR)


class GError(c.Structure):
    _fields_ = [("domain", c.c_uint32), ("code", c.c_int), ("message", c.c_char_p)]


def check_error(error):
    if error.value:
        text = c.cast(error, c.POINTER(GError)).contents.message.decode(errors="replace")
        error_free(error)
        raise RuntimeError(text)


def invoke(start, args, finish, fresh=False):
    loop = GLib.MainLoop()
    data = []

    @ASYNC
    def callback(source, result, user_data):
        error = PTR()
        value = finish(result, c.byref(error)) if fresh else finish(source, result, c.byref(error))
        data.append((value, error))
        loop.quit()

    start(*args, None, callback, None)
    if not data:
        loop.run()
    value, error = data[0]
    check_error(error)
    if not value:
        raise RuntimeError("empty response")
    return value


def get_tlv(message, kind):
    length = H()
    value = tlv_get(message, kind, c.byref(length))
    return c.string_at(value, length.value) if value else b""


def ask(dev, svc, cid, transaction, msgid, extras=(), output=()):
    req = message_new(svc, cid, transaction, msgid)
    try:
        for kind, value in extras:
            error = PTR()
            success = tlv_add(req, kind, value, len(value), c.byref(error))
            check_error(error)
            if not success:
                raise RuntimeError("could not encode TLV")
        response = invoke(command, (dev, req, None, 1), command_finish)
    finally:
        message_unref(req)
    try:
        status = get_tlv(response, 2)
        if len(status) != 4:
            raise RuntimeError("missing QMI status")
        result, error = struct.unpack("<HH", status)
        if result:
            raise RuntimeError(f"QMI {msgid:#x} error {error}")
        return [get_tlv(response, kind) for kind in output]
    finally:
        message_unref(response)


def sensor_names(data):
    names = []
    remaining = data[1:]
    for _ in range(data[0] if data else 0):
        if not remaining or not 1 <= remaining[0] <= min(32, len(remaining) - 1):
            raise RuntimeError("invalid sensor name")
        length = remaining[0]
        names.append(remaining[1:1 + length])
        remaining = remaining[1 + length:]
    if remaining:
        raise RuntimeError("invalid sensor list")
    return names


def temperature_value(raw):
    if len(raw) != 4:
        return None
    value, = struct.unpack("<f", raw)
    return value if isfinite(value) and -40 <= value <= 125 else None


@contextmanager
def proxy_device(port, mbim=True):
    """Use libqmi's local proxy for both QMI and QMI over MBIM."""
    if not re.fullmatch(r"/dev/cdc-wdm[0-9]+", port):
        raise ValueError("invalid WDM device path")
    file = file_new(port.encode())
    try:
        dev = invoke(new, (file,), new_finish, True)
    finally:
        unref(file)
    try:
        invoke(open_device, (dev, FLAGS if mbim else (1 << 6), 2), open_finish)
        yield dev
    finally:
        try:
            invoke(close, (dev, 1), close_finish)
        finally:
            unref(dev)


@contextmanager
def qmi_client(dev, svc):
    allocation, = ask(dev, 0, 0, 0, 0x22, [(1, bytes([svc]))], [1])
    if len(allocation) != 2 or allocation[0] != svc or allocation[1] in (0, 255):
        raise RuntimeError("invalid service client")
    try:
        yield allocation[1]
    finally:
        ask(dev, 0, 0, 0, 0x23, [(1, allocation)])


def read_temperatures(port, requested, *, mbim=True):
    requested = {name.encode("ascii") for name in requested}
    with proxy_device(port, mbim=mbim) as dev, qmi_client(dev, TS) as cid:
        raw, = ask(dev, TS, cid, 1, 0x20, output=[0x10])
        wanted = requested.intersection(sensor_names(raw))
        pending = {struct.pack("<I", seq): name
                   for seq, name in enumerate(sorted(wanted), 2)}
        values = {}
        wait_loop = GLib.MainLoop()

        @ASYNC
        def report(_dev, msg, _data):
            if service(msg) != TS or client(msg) != cid or message_id(msg) != 0x22:
                return
            seq = get_tlv(msg, 0x11)
            name = pending.get(seq)
            if name is None or get_tlv(msg, 1) != bytes([len(name)]) + name:
                return
            value = temperature_value(get_tlv(msg, 0x10))
            if value is not None:
                values[name] = value
            pending.pop(seq)
            if not pending:
                wait_loop.quit()

        handler = signal_connect(dev, b"indication", report, None, None, 0)
        try:
            for seq, name in list(pending.items()):
                try:
                    ask(dev, TS, cid, int.from_bytes(seq, "little"), 0x21,
                        [(1, bytes([len(name)]) + name), (2, b"\x01"), (0x12, seq)])
                except RuntimeError:
                    pending.pop(seq, None)
            if pending:
                def deadline():
                    wait_loop.quit()
                    return GLib.SOURCE_REMOVE
                timer = GLib.timeout_add(1000, deadline)
                wait_loop.run()
                if not pending:
                    GLib.source_remove(timer)
        finally:
            signal_disconnect(dev, handler)
        return values


if __name__ == "__main__":
    try:
        args = sys.argv[1:]
        transport = args.pop(0) if args and args[0] in ("--qmi", "--mbim") else "--mbim"
        port, *requested = args
        values = read_temperatures(port, requested, mbim=transport == "--mbim")
        if values:
            print(max(values.values()))
    except (OSError, RuntimeError, ValueError) as error:
        sys.exit(str(error))
