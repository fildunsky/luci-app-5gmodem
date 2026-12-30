"""Small bounded network measurements for Linux, including systems without curl."""
from functools import lru_cache
from http.client import HTTPConnection, HTTPSConnection, HTTPException
from ipaddress import ip_address
import json
import os
from pathlib import Path
import re
import socket
import ssl
from subprocess import run, SubprocessError
from time import monotonic
from urllib.parse import urlsplit

from radio_common import RES

PROBES = "https://yandex.ru/internet/api/v0/get-probes"
YANDEX = "https://ipv4-internet.yandex.net/api/v0/ip"
COUNTRY = "https://api.country.is/"
CLOUD = "https://speed.cloudflare.com/__down?bytes=1000000000"
DATABASE = next((base for base in (Path(__file__).parent, Path("/usr/share/tor"))
                 if (base / 'geoip').is_file()), None)
CHOICES = {
    "speedtest_mode": {"full": "Полный", "quick": "Быстрый"},
    "speedtest_url": {
        "internetometer": "Интернетометр · Яндекс CDN",
        "https://speedtest.selectel.ru/1GB": "Selectel",
        "http://mirror.yandex.ru/archlinux/iso/latest/archlinux-x86_64.iso": "Яндекс · зеркало",
        "http://speedtest.tele2.net/1GB.zip": "Tele2",
        CLOUD: "Cloudflare",
        "https://speed.hetzner.de/1GB.bin": "Hetzner",
        "http://mirror.yandex.ru/debian/ls-lR.gz": "Яндекс · экономичный",
    },
    "speedtest_up_url": {
        "internetometer": "Интернетометр · Яндекс CDN",
        "https://speed.cloudflare.com/__up": "Cloudflare",
        "https://speedtest.rt.ru/backend/empty.php": "Ростелеком · LibreSpeed",
        "https://yandex.ru/internet/api/v1/upload": "Яндекс",
        "https://librespeed.org/backend/empty.php": "LibreSpeed",
        "https://www.librespeed.fi/backend/empty.php": "LibreSpeed · Helsinki",
    },
    "extip_url": {COUNTRY: "country.is · IP и страна", YANDEX: "Яндекс · IPv4",
                  "https://api.ipify.org": "ipify", "https://ip.beget.ru": "Beget"},
    "extip_cc_url": {"https://api.country.is/{ip}": "country.is", "https://ipapi.co/{ip}/country/": "ipapi.co",
                     "": "Без дополнительного запроса"},
    "extip_ttl": {"60": "1 минута", "300": "5 минут", "900": "15 минут", "1800": "30 минут"},
}
ERRORS = (OSError, ValueError, HTTPException, SubprocessError)
if DATABASE:
    CHOICES["extip_cc_url"] = {"local": "Локальная база IPFire", **CHOICES["extip_cc_url"]}
LIMIT = 25_000_000
UPLOAD = 4_000_000
TRANSFER_SECONDS = 12
FULL_SECONDS = 15


@lru_cache(maxsize=1)
def tls():
    bundle = Path('/etc/ssl/certs/ca-certificates.crt')
    return ssl.create_default_context(cafile=str(bundle) if bundle.is_file() else None)


def public(address):
    ip = ip_address(address)
    if not ip.is_global or ip.is_multicast:
        raise ValueError("Non-public address")
    return str(ip)


def resolve(host, port, family=socket.AF_INET):
    for af, _, _, _, addr in socket.getaddrinfo(host, port, family, socket.SOCK_STREAM):
        try:
            return af, public(addr[0])
        except ValueError:
            continue
    raise OSError("No public address")


def connection(url, family=socket.AF_INET, target=None, bind=None, *, deadline=None):
    """Connect to the verified address, keeping the hostname for SNI. Never follow redirects."""
    parts = urlsplit(url)
    secure = parts.scheme == 'https'
    port = 443 if secure else 80
    host = parts.hostname
    if not host or parts.scheme not in ('http', 'https') or parts.port or parts.username is not None:
        raise ValueError('Invalid endpoint')
    af, address = target or resolve(host, port, family)
    sock = socket.socket(af, socket.SOCK_STREAM)
    client = HTTPSConnection(host, context=tls(), timeout=4) if secure else HTTPConnection(host, timeout=4)
    try:
        sock.settimeout(_timeout(deadline) if deadline is not None else 4)
        if bind:
            from uplink_health import bind_device
            bind_device(sock, bind)
        sock.connect((address, port))
        if secure and deadline is not None:
            sock.settimeout(_timeout(deadline))
        client.sock = tls().wrap_socket(sock, server_hostname=host) if secure else sock
        client.auto_open = False
        return client, (parts.path or '/') + ('?' + parts.query if parts.query else '')
    except Exception:
        sock.close()
        raise


def fetch(url, family=socket.AF_INET, bind=None, size=8192):
    client, path = connection(url, family, bind=bind)
    try:
        headers = {'User-Agent': '5gmodem'}
        if url == YANDEX:
            headers['Origin'] = 'https://yandex.ru'
        client.request('GET', path, headers=headers)
        with client.getresponse() as reply:
            if reply.status != 200:
                raise ValueError('No result')
            data = reply.read(size + 1)
            if len(data) > size:
                raise ValueError('Oversized response')
            return data
    finally:
        client.close()


def parse_location(raw, country_only=False):
    text = raw.decode().strip()
    try:
        data = json.loads(text)
    except ValueError:
        data = text
    if isinstance(data, dict):
        code = data.get('country') or data.get('country_code') or data.get('countryCode')
        value = data.get('ip') or data.get('address')
    else:
        code, value = (data, None) if country_only else ('', data)
    cc = code.upper() if isinstance(code, str) and re.fullmatch('[a-zA-Z]{2}', code) else ''
    if country_only:
        return cc
    return public(value) if isinstance(value, str) else '', cc


def local_country(address, base):
    """Binary search the sorted range file. Keep memory usage independent of its size."""
    ip = ip_address(address)
    parse = int if ip.version == 4 else lambda s: int(ip_address(s.decode()))
    with (base / ('geoip' if ip.version == 4 else 'geoip6')).open('rb') as f:
        hi = f.seek(0, 2)
        lo = 0
        while lo < hi:
            mid = (lo + hi) // 2
            start = max(lo, mid - 256)
            f.seek(start)
            line = start + f.read(mid - start).rfind(b'\n') + 1
            f.seek(line)
            entry = f.readline(257)
            if not entry or len(entry) > 256:
                return ''
            if entry.startswith(b'#'):
                lo = f.tell()
                continue
            first, last, code = entry.strip().split(b',')
            if int(ip) < parse(first):
                hi = line
            elif int(ip) > parse(last):
                lo = f.tell()
            else:
                return code.decode() if re.fullmatch(b'[A-Z]{2}', code) else ''
    return ''


def country(cfg, ip, bind):
    service = cfg['extip_cc_url']
    if not service:
        return ''
    if service == 'local':
        return local_country(ip, DATABASE) if DATABASE else ''
    return parse_location(fetch(service.replace('{ip}', ip), bind=bind), True)


def ipv6_routes(bind=None):
    """Stable default-route identity, excluding kernel reference/use counters."""
    if os.name == 'nt':
        from windows_backend import route_key
        return route_key(bind, '6')
    try:
        rows = Path('/proc/net/ipv6_route').read_text().splitlines()
    except OSError:
        return ()
    return tuple((fields[4], fields[5], fields[9]) for line in rows
                 if len(fields := line.split()) == 10 and fields[0] == '0' * 32 and fields[1] == '00'
                 and fields[9] != 'lo' and (not bind or fields[9] == bind))


def external(config, bind=None):
    url = config['extip_url']
    result = {}
    try:
        ip, cc = parse_location(fetch(url, bind=bind))
        if ip and ip_address(ip).version == 4:
            result.update(ip=ip, src=urlsplit(url).hostname, cc=cc)
            if not cc:
                result['cc'] = country(config, ip, bind)
    except ERRORS:
        pass
    try:
        if ipv6_routes(bind):
            ip, _ = parse_location(fetch('https://api6.ipify.org', socket.AF_INET6, bind))
            if ip and ip_address(ip).version == 6:
                result.update(ip6=ip, src6='api6.ipify.org', cc6='')
                result['cc6'] = country(config, ip, bind)
    except ERRORS:
        pass
    return result


def windows_echo(addr):
    # .NET reports numeric latency regardless of the console language and code page.
    ip = public(addr)
    if '%' in ip:
        raise ValueError('Scoped address')
    ps = os.path.join(os.environ['SystemRoot'], 'System32', 'WindowsPowerShell', 'v1.0', 'powershell.exe')
    script = ("$p = [Net.NetworkInformation.Ping]::new(); "
              "try { $r = $p.Send([ipaddress]'" + ip + "', 2000); "
              "if ($r.Status -eq 'Success') { $r.RoundtripTime } } finally { $p.Dispose() }")
    reply = run([ps, '-NoProfile', '-NonInteractive', '-Command', script],
                timeout=5, capture_output=True, creationflags=0x08000000)
    if not reply.returncode and reply.stdout.strip().isdigit():
        return int(reply.stdout.strip())


def proxy_ping(host):
    # Only the built-in public widgets can use the configured HTTP CONNECT proxy.
    # Never send LAN requests, credentials or user-entered targets through it.
    from urllib.request import getproxies, proxy_bypass
    if host not in ('github.com', 'google.com', 'yandex.ru'):
        return
    proxy = urlsplit(getproxies().get('https', ''))
    if proxy.scheme != 'http' or not proxy.hostname or proxy.username or proxy_bypass(host):
        return
    client = HTTPSConnection(proxy.hostname, proxy.port or 80, context=tls(), timeout=4)
    client.set_tunnel(host, 443)
    start = monotonic()
    try:
        client.request('HEAD', '/')
        with client.getresponse():
            return dict(ok=1, ms=round((monotonic() - start)*1000), via='https')
    finally:
        client.close()


def ping(host):
    windows = os.name == 'nt'
    if windows:
        try:
            result = proxy_ping(host)
            if result:
                return result
        except ERRORS:
            pass
    family = socket.AF_UNSPEC
    for _ in range(2 if windows else 1):
        try:
            af, addr = resolve(host, 443, family)
        except ERRORS:
            break
        family = socket.AF_INET if af == socket.AF_INET6 else socket.AF_INET6
        try:
            if windows:
                ms = windows_echo(addr)
            else:
                reply = run(['ping', '-n', '-c', '1', '-W', '2', addr], timeout=3,
                            capture_output=True, env={'LC_ALL': 'C', 'PATH': '/usr/bin:/bin'})
                match = re.search(rb'time[=<]([0-9.]+)\s*ms', reply.stdout)
                ms = round(float(match[1])) if not reply.returncode and match else None
            if ms is not None:
                return dict(ok=1, ms=ms, via='icmp', ip=addr)
        except ERRORS:
            pass
        try:
            start = monotonic()
            client, path = connection('https://' + host, target=(af, addr))
            try:
                client.request('HEAD', path)
                with client.getresponse():
                    return dict(ok=1, ms=round((monotonic() - start)*1000), via='https', ip=addr)
            finally:
                client.close()
        except ERRORS:
            continue
    return {'ok': 0, 'ms': None}


def probes():
    raw = fetch(PROBES, size=250000)
    out = run(['awk', '-f', str(RES / 'speedtest-probes.awk')], input=raw,
              creationflags=0x08000000 if os.name == 'nt' else 0,
              timeout=2, check=True, capture_output=True)
    down, up = out.stdout.decode().splitlines()
    return down, up


def _timeout(deadline):
    remaining = deadline - monotonic()
    if remaining <= 0:
        raise TimeoutError
    return min(4, remaining)


def transfer(url, upload, stop, update, *, full=False):
    """Measure one direction. Only a successful POST commits its bytes."""
    if not url or stop.is_set():
        return None
    limit = (262144 if full else UPLOAD) if upload else (1_000_000_000 if full else LIMIT)
    if url == CLOUD:
        url = url.split('?')[0] + '?bytes=' + str(limit)
    start = monotonic()
    deadline = start + (FULL_SECONDS if full else TRANSFER_SECONDS)
    total = elapsed = reported = 0
    block = bytes(65536)
    while not stop.is_set() and monotonic() < deadline:
        sent = 0
        client = None
        try:
            client, path = connection(url, deadline=deadline)
            sock = client.sock
            sock.settimeout(_timeout(deadline))
            if stop.is_set():
                break
            if upload:
                client.putrequest('POST', path)
                client.putheader('Content-Length', str(limit))
                client.putheader('Content-Type', 'application/octet-stream')
                client.endheaders()
            else:
                client.request('GET', path)
            t0 = monotonic()
            if upload:
                while sent < limit and not stop.is_set():
                    if deadline - monotonic() < 4:
                        sock.settimeout(_timeout(deadline))
                    data = block[:limit-sent]
                    client.send(data)
                    sent += len(data)
                    now = monotonic() - start
                    if now - reported >= .1 or sent == limit:
                        update(total + sent, now)
                        reported = now
            if stop.is_set():
                break
            sock.settimeout(_timeout(deadline))
            with client.getresponse() as reply:
                if not 200 <= reply.status < 300:
                    break
                if not upload:
                    # HTTP/1.0 may detach the socket from the client after headers.
                    while reply.length != 0 and sent < limit and not stop.is_set() and monotonic() < deadline:
                        if deadline - monotonic() < 4:
                            sock.settimeout(_timeout(deadline))
                        data = reply.read1(min(len(block), limit-sent))
                        if not data:
                            break
                        sent += len(data)
                        now = monotonic() - start
                        if now - reported >= .1 or sent == limit:
                            update(total + sent, now)
                            reported = now
        except ERRORS:
            if upload or not sent:
                break
            # A download cut off by the phase deadline still has a useful sample.
            total += sent
            elapsed = monotonic() - start
            break
        finally:
            if client is not None:
                client.close()
        if not sent:
            break
        total += sent
        elapsed = monotonic() - start
        if not full:
            break
        if upload:
            # Aim for two-second samples, bounded like the OpenWrt uploader.
            duration = max(.001, monotonic() - t0)
            limit = max(262144, min(8388608, int(2 * sent / duration)))
    if total and elapsed > 0 and not stop.is_set():
        return round(total * 8 / elapsed / 1e6, 1)
    return None
