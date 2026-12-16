#!/usr/bin/python3
"""Create offline enrollment files for one USB API. Never print passwords."""
from argparse import ArgumentParser
from hashlib import sha256
from ipaddress import IPv4Address
import json
import os
from pathlib import Path
import re
from secrets import token_urlsafe
from subprocess import run


def prepare(dest, ip, usb):
    if (not ip.is_private or ip.is_unspecified or ip.is_loopback or ip.is_multicast or
            not re.fullmatch(r'(usb|rndis|ncm|ecm)[0-9]+', usb)):
        raise ValueError('Specify the private USB IPv4 address and physical gadget port')
    dest.mkdir(mode=0o700)
    server = dest / 'usb-api'
    server.mkdir(mode=0o700)
    pin = dest / (str(ip) + '.pem')
    key = server / 'key.der'
    run(['openssl', 'req', '-new', '-x509', '-newkey', 'rsa:2048', '-nodes',
         '-days', '825', '-subj', '/CN=5gmodem USB', '-addext', f'subjectAltName=IP:{ip}',
         '-addext', 'basicConstraints=critical,CA:FALSE', '-out', pin, '-keyout', key],
        check=True, capture_output=True)
    run(['openssl', 'rsa', '-in', key, '-traditional', '-outform', 'DER', '-out', key.with_suffix('.tmp')],
        check=True, capture_output=True)
    key.with_suffix('.tmp').replace(key)
    run(['openssl', 'x509', '-in', pin, '-outform', 'DER', '-out', server / 'cert.der'], check=True)
    secret = token_urlsafe(24)
    (server / 'peer.json').write_text(json.dumps(dict(address=str(ip), usb=usb,
        digest=sha256(secret.encode()).hexdigest())) + '\n')
    (dest / 'password.txt').write_text(secret + '\n')


if __name__ == '__main__':
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('directory', type=Path)
    parser.add_argument('address', type=IPv4Address)
    parser.add_argument('usb')
    args = parser.parse_args()
    os.umask(0o077)
    prepare(args.directory, args.address, args.usb)
