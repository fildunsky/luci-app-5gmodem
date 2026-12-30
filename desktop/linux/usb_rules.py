"""Generate optional udev rules from literal, per-device USB layouts."""
from __future__ import annotations

from argparse import ArgumentParser
from dataclasses import dataclass
from pathlib import Path
import re


@dataclass(frozen=True)
class Layout:
    count: int
    boot: int
    mbim: int | None = None
    qmi: int | None = None
    data: int | None = None
    at: int | None = None
    serial: str = 'native'
    ecm: int | None = None


def _layouts(profiles):
    catalog = profiles.parent / 'catalog.tsv'
    result = {}
    if catalog.is_file():
        for line in catalog.read_text().splitlines():
            if not line.startswith('usb/'):
                continue
            key, when, *values = line.split()
            if when == '-' and any(v.startswith('PROFILE_USB_CONFIG_COUNT=') for v in values):
                result[key[4:]] = [v for v in values if v.startswith('PROFILE_')]
    return result


def read_layout(profile, layouts=None):
    """Layout declarations must match this exact USB ID, never a parser alias."""
    if layouts is None:
        layouts = _layouts(profile.parent)
    lines = layouts.get(profile.name)
    if lines is None:
        lines = profile.read_text().splitlines()
    fields = {}
    for line in lines:
        if line.startswith('#') or not line.strip():
            continue
        if not line.startswith('PROFILE_'):
            break
        key, _, value = line.partition('=')
        if key == 'PROFILE_USB_CONTEXT' or not (key.startswith('PROFILE_USB_') or key == 'PROFILE_QMI_AT_CONFIG'):
            continue
        if key in fields:
            raise ValueError(f'{profile.name}: duplicate {key}')
        fields[key] = value
    if not fields:
        return None

    def number(key, low=0, high=255):
        value = fields.pop(key, '')
        if not re.fullmatch(r'0|[1-9][0-9]{0,2}', value) or not low <= int(value) <= high:
            raise ValueError(f'{profile.name}: missing or invalid {key}')
        return int(value)

    count = number('PROFILE_USB_CONFIG_COUNT', 1)
    boot = number('PROFILE_USB_BOOT_CONFIG', 1, count)
    mbim = number('PROFILE_USB_MBIM_CONFIG', 1, count) if 'PROFILE_USB_MBIM_CONFIG' in fields else None
    if not fields and mbim is not None and mbim != boot:
        return Layout(count, boot, mbim)
    qmi = number('PROFILE_QMI_AT_CONFIG', 1, count)
    data = number('PROFILE_USB_QMI_IFACE')
    at = number('PROFILE_USB_AT_IFACE')
    serial = fields.pop('PROFILE_USB_SERIAL', '')
    ecm = number('PROFILE_USB_ECM_IFACE') if 'PROFILE_USB_ECM_IFACE' in fields else None
    if (fields or serial not in ('option1', 'native') or data == at or mbim in (qmi, boot)
            or (ecm is not None and boot in (qmi, mbim))):
        raise ValueError(f'{profile.name}: conflicting or unsupported USB layout')
    return Layout(count, boot, mbim, qmi, data, at, serial, ecm)


def render(usb_id, layout, mode):
    if not re.fullmatch('[0-9a-f]{8}', usb_id) or mode not in ('mbim', 'qmi'):
        raise ValueError('Invalid USB ID or transport')
    vid, pid = usb_id[:4], usb_id[4:]
    target = getattr(layout, mode)
    if target is None:
        raise ValueError(f'{usb_id}: no {mode} configuration')
    parent = (f'ATTRS{{idVendor}}=="{vid}", ATTRS{{idProduct}}=="{pid}", '
              f'ATTRS{{bNumConfigurations}}=="{layout.count}", ATTRS{{bConfigurationValue}}=="{target}"')
    lines = [f'# Generated from modem/usb/{usb_id} for {mode.upper()} by usb_rules.py']
    if mode == 'qmi' and layout.ecm is not None:
        # Replace 80-drivers.rules' autoload only for the superseded ECM event.
        # Loading cdc_ether here can steal the next boot. MODALIAS is read-only.
        lines.append(f'ACTION=="add", SUBSYSTEM=="usb", KERNEL=="*:{layout.boot}.{layout.ecm}", '
                     f'ENV{{MODALIAS}}=="usb:v{vid.upper()}p{pid.upper()}*ic02isc06ip00in{layout.ecm:02X}", '
                     'RUN{builtin}="kmod load qmi_wwan"')
    if target != layout.boot:
        lines.append(f'ACTION=="add", SUBSYSTEM=="usb", ENV{{DEVTYPE}}=="usb_device", '
                     f'ATTR{{idVendor}}=="{vid}", ATTR{{idProduct}}=="{pid}", '
                     f'ATTR{{bNumConfigurations}}=="{layout.count}", ATTR{{bConfigurationValue}}=="{layout.boot}", '
                     f'ATTR{{bConfigurationValue}}="{target}"')
    if mode == 'qmi':
        if layout.serial == 'option1':
            # new_id probes unclaimed functions. Let qmi_wwan take the data port first.
            lines.append(f'ACTION=="bind", SUBSYSTEM=="usb", DRIVER=="qmi_wwan", '
                         f'ATTR{{bInterfaceNumber}}=="{layout.data:02x}", {parent}, '
                         'RUN+="/sbin/modprobe option", '
                         f'RUN+="/bin/sh -c \'test -L /sys%p/../*:{target}.{layout.at}/driver || '
                         f'echo {vid} {pid} ff > /sys/bus/usb-serial/drivers/option1/new_id\'"')
        lines.append(f'ACTION=="add|change", SUBSYSTEM=="tty", KERNEL=="ttyUSB*", {parent}, '
                     f'ENV{{ID_USB_INTERFACE_NUM}}=="{layout.at:02x}", ENV{{ID_MM_PORT_IGNORE}}="1", '
                     'SYMLINK+="5gmodem/at-%k"')
    return '\n'.join(lines) + '\n'


def at_hints(catalog, helper):
    """Leave distribution/user assignments and reserved ports untouched."""
    ids = []
    for line in catalog.read_text().splitlines():
        if line.startswith('usb/') and re.search(r'\sat_layout=', line):
            key, when, *_ = line.split()
            if when == '-' and re.fullmatch('usb/[0-9a-f]{8}', key):
                ids.append(key[4:])
    lines = []
    for vendor in sorted({key[:4] for key in ids}):
        products = '|'.join(key[4:] for key in ids if key.startswith(vendor))
        lines.append('ACTION=="add|change", SUBSYSTEM=="tty", KERNEL=="ttyUSB*", '
                     f'ATTRS{{idVendor}}=="{vendor}", ATTRS{{idProduct}}=="{products}", '
                     'ENV{ID_MM_PORT_IGNORE}!="1", ENV{ID_MM_PORT_TYPE_AT_PRIMARY}!="1", '
                     'ENV{ID_MM_PORT_TYPE_AT_SECONDARY}!="1", ENV{ID_MM_PORT_TYPE_QCDM}!="1", '
                     'ENV{ID_MM_PORT_TYPE_GPS}!="1", ENV{ID_MM_PORT_TYPE_AT_PPP}!="1", '
                     f'IMPORT{{program}}="/bin/sh {helper} %k"')
    return '\n'.join(lines) + '\n'


def generate(profiles, output):
    rules = {}
    layouts = _layouts(profiles)
    for profile in sorted(set(profiles.iterdir()) | {profiles / code for code in layouts}):
        if not re.fullmatch('[0-9a-f]{8}', profile.name) or profile.is_symlink() or (
                profile.name not in layouts and not profile.is_file()):
            continue
        layout = read_layout(profile, layouts)
        if not layout:
            continue
        for mode in ('qmi', 'mbim'):
            if getattr(layout, mode) is not None:
                dest = output / mode / f'89-5gmodem-{profile.name}.rules'
                rules[dest] = render(profile.name, layout, mode)
    for dest, content in rules.items():
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(content)
    return sorted(rules)


if __name__ == '__main__':
    from radio_common import RES
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path, help='Directory for generated rules, outside /etc/udev')
    for path in generate(RES / 'modem/usb', parser.parse_args().output):
        print(path)
