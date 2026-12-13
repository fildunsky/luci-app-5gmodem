"""DMS/NAS via libqmi's proxy. Run in a child with its own GLib main loop."""
import json
from struct import pack
import sys
from time import sleep

from qmi_bands import decode, manage, masks, tlv


def network_modes(view, raw):
    current = int.from_bytes(raw, 'little')
    tech = [(4, '2G', '2g'), (8, '3G', '3g'), (16, '4G', '')]
    supported = sum(bit for bit, _, suffix in tech if view.get('supported' + suffix))
    # Do not silently drop CDMA, NR or an unknown technology from Auto.
    if len(raw) != 2 or not current or current & ~supported:
        return {}
    values = {supported, current, 4, 8, 16, 12, 24}
    return {str(mode): '+'.join(label for bit, label, _ in tech if mode & bit)
            for mode in sorted(values, reverse=True) if not mode & ~supported}


def selection(dm, nas, action, args):
    caps = masks(dm(0x45), dms=True)
    changes = {}
    if action == 'setall' and args:
        for arg in args:
            kind, sep, value = arg.partition('=')
            if not sep or kind in changes:
                raise ValueError('Invalid band change')
            changes[kind] = value
    elif not ((action == 'setmode' and len(args) == 1) or (action == 'read' and not args)):
        raise ValueError('Invalid action')
    current = b''

    def observe(message, payload=b''):
        nonlocal current
        reply = nas(message, payload)
        if message == 0x34:
            current = reply.get(0x11, b'')
        return reply

    view = manage(observe, caps, changes)
    choices = network_modes(view, current)
    if action == 'setmode':
        if args[0] not in choices:
            raise ValueError('Unsupported network mode')
        wanted = pack('<H', int(args[0]))
        if wanted != current:
            # Write only the radio access technology, never a band mask or PLMN.
            nas(0x33, tlv(0x11, wanted) + tlv(0x17, bytes([1])))
            for delay in (.12, .28, .5, 1):
                sleep(delay)
                view = manage(observe, caps, {})
                if current == wanted:
                    break
            else:
                raise ValueError('Mode was not confirmed')
    view['modes'] = [dict(id=k, label=v) for k, v in choices.items()]
    view['currentmode'] = str(int.from_bytes(current, 'little')) if choices else ''
    return view


def session(port, protocol, action, args):
    from qmi_thermal import ask, proxy_device, qmi_client
    if protocol not in ('mbim', 'qmi'):
        raise ValueError('Unsupported transport')
    with proxy_device(port, protocol == 'mbim') as dev:
        def channel(service, cid):
            seq = 0

            def request(message, payload=b''):
                nonlocal seq
                seq += 1
                keys = {0x45: (1, 0x10, 0x12), 0x34: (0x11, 0x12, 0x15, 0x23), 0x33: ()}[message]
                values = ask(dev, service, cid, seq, message, decode(payload, False).items(), keys)
                return dict(zip(keys, values))
            return request

        with qmi_client(dev, 2) as dms, qmi_client(dev, 3) as nas:
            return selection(channel(2, dms), channel(3, nas), action, args)


if __name__ == '__main__':
    try:
        print(json.dumps(session(*sys.argv[1:4], sys.argv[4:])))
    except (OSError, ValueError, RuntimeError) as error:
        sys.exit(str(error))
