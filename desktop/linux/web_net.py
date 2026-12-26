"""Direct USB and LAN connections. Never expose the browser UI on a wildcard address."""

from dataclasses import dataclass
import sys
if sys.platform != "win32":
    from fcntl import ioctl
from http.client import HTTPConnection, HTTPException
from ipaddress import IPv4Address, IPv4Interface
from pathlib import Path
import socket

USB_ID = "18d1:d001"
PRODUCT = "HandsomeMod Device"


def ipv4(interface):
    if sys.platform == "win32":
        from windows_backend import link
        return link(interface)["local"]
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        def address(request):
            return str(IPv4Address(ioctl(sock, request, interface.encode().ljust(40, b"\0"))[20:24]))
        return IPv4Interface(address(0x8915) + "/" + address(0x891b))  # SIOCGIFADDR, SIOCGIFNETMASK


def lan_interface(address):
    """Only manually supplied on-link RFC1918 addresses, with one unambiguous interface."""
    if sys.platform not in ('linux', 'win32') or not isinstance(address, str):
        raise ValueError('Local LAN required')
    peer = IPv4Address(address)
    if not any(peer in IPv4Interface(net).network for net in ('10.0.0.0/8','172.16.0.0/12','192.168.0.0/16')):
        raise ValueError('Private LAN address required')
    if sys.platform == 'win32':
        from windows_backend import lan_link
        entry = lan_link(peer)
        return entry['iface'], entry['identity']
    matches = []
    for index, name in socket.if_nameindex():
        try:
            local = ipv4(name)
            if peer == local.ip:
                raise ValueError('Local address')
            if peer in local.network and peer not in (local.network.broadcast_address, local.network.network_address):
                matches.append((name, 'lan-' + str(index)))
        except OSError:
            continue
    if len(matches) != 1:
        raise ValueError('Ambiguous or missing LAN')
    return matches[0]


@dataclass(frozen=True)
class USBPanel:
    bus: str
    number: str
    vidpid: str
    interface: str
    address: str
    driver: str = ''

    @property
    def key(self):
        return 'web_' + self.bus if self.driver == 'lan' else 'web_' + self.bus + '_' + self.number


def lan_panel(address):
    name, number = lan_interface(address)
    return USBPanel('lan_' + address.replace('.', '_'), number, '', name, address, 'lan')


def lan_panels(directory):
    if not directory or sys.platform not in ('linux', 'win32'):
        return
    for path in (directory / 'usb-controllers' / 'lan').glob('*.json'):
        try:
            yield lan_panel(path.stem)
        except (ValueError, OSError):
            continue


def usb_sticks():
    """Only consider a local USB connection with the matching product descriptor."""

    for device in Path("/sys/bus/usb/devices").iterdir():
        try:
            def read(name):
                return (device / name).read_text().strip()
            if read("idVendor") + ":" + read("idProduct") != USB_ID or read("product") != PRODUCT:
                continue
            for net in device.glob("*/net/*"):
                yield net.name, ipv4(net.name)
        except OSError:
            continue


def stick_interface(peer):
    for name, local in usb_sticks():
        if peer in local.network and peer not in (local.ip, local.network.broadcast_address,
                                                  local.network.network_address):
            return name
    raise ValueError("По указанному адресу не найден USB-интерфейс AI OpenStick")


def auto_panel():
    # A directly attached OpenStick serves its panel on the first address of its USB subnet.
    # A nonstandard gateway can be supplied explicitly with --openstick.
    matches = list(usb_sticks())
    if len(matches) == 1:
        name, local = matches[0]
        if local.network.prefixlen == 24:
            peer = local.network.network_address + 1
            if peer == local.ip:
                return None
            client = HTTPConnection(str(peer), timeout=2)
            try:
                client.sock = usb_socket(name, str(peer), 2)
                client.request("GET", "/")
                reply = client.getresponse()
                if reply.status == 200 and (reply.getheader("X-5gmodem-API") == "openstick"
                                            or b"AI OpenStick" in reply.read(16384)):
                    return str(peer), name
            except (HTTPException, OSError):
                pass
            finally:
                client.close()
    return None


def usb_socket(name, peer, timeout, port=80):
    sock = socket.socket()
    try:
        sock.settimeout(timeout)
        if sys.platform == "win32":
            from windows_backend import bind
            bind(sock, name, peer)
        else:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_BINDTODEVICE, name.encode() + b"\0")
        sock.connect((peer, port))
        return sock
    except OSError:
        sock.close()
        raise
