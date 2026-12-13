"""Non-blocking per-interface reachability for the LuCI Internet priority cards."""
from concurrent.futures import ThreadPoolExecutor
import os
import re
import socket
from subprocess import run, SubprocessError
from threading import Lock
from time import monotonic

# Match the IPv4 defaults in health.sh. IPv6-only links need their own targets.
TARGETS = {4: ('77.88.8.8', '1.1.1.1'), 6: ('2a02:6b8::feed:0ff', '2606:4700:4700::1111')}


def probe(device, families):
    if not re.fullmatch(r'[A-Za-z0-9._:-]{1,15}', device):
        return 'unknown', 0
    attempted = False
    for family in families:
        for host in TARGETS[family]:
            try:
                reply = run(['ping', '-' + str(family), '-n', '-c', '1', '-W', '1', '-I', device, host],
                            capture_output=True, text=True, timeout=2, env={**os.environ, 'LC_ALL': 'C'})
                attempted |= reply.returncode == 1
                match = re.search(r'time[=<]\s*([0-9.]+)\s*ms', reply.stdout)
                if not reply.returncode and match:
                    return 'up', max(1, round(float(match[1])))
            except (OSError, SubprocessError, ValueError):
                pass
            # ICMP can be filtered. Never retry via the system's preferred WAN.
            try:
                with socket.socket(socket.AF_INET if family == 4 else socket.AF_INET6, socket.SOCK_STREAM) as conn:
                    conn.settimeout(1)
                    conn.setsockopt(socket.SOL_SOCKET, socket.SO_BINDTODEVICE, device.encode() + b'\0')
                    start = monotonic()
                    attempted = True
                    conn.connect((host, 443))
                    return 'up', max(1, round((monotonic() - start) * 1000))
            except OSError:
                pass
    return ('down' if attempted else 'unknown'), 0


def _sample(device, families):
    status, ms = probe(device, families)
    return status, ms, monotonic()


class UplinkHealth:
    def __init__(self):
        self.lock = Lock()
        self.pool = ThreadPoolExecutor(max_workers=3, thread_name_prefix='uplink')
        self.rows = {}

    def decorate(self, rows):
        now = monotonic()
        with self.lock:
            seen = set()
            for row in rows:
                if not row.get('visible') or not row.get('iface'):
                    continue
                families = tuple(f for f in (4, 6) if str(f) in row.get('metrics', {}))
                if not row.get('has_route') or not families:
                    row.update(health='down', hms=0)
                    continue
                key = (row['iface'], row.get('ip'), families)
                seen.add(key)
                status, ms, expiry, job = self.rows.get(key, ('unknown', 0, 0, None))
                if job and job.done():
                    status, ms, sampled = job.result()
                    expiry, job = sampled + 15, None
                if not job and now >= expiry:
                    job = self.pool.submit(_sample, row['iface'], families)
                if now > expiry + 15:
                    status, ms = 'unknown', 0
                row.update(health=status, hms=ms)
                self.rows[key] = status, ms, expiry, job
            for key in self.rows.keys() - seen:
                job = self.rows.pop(key)[3]
                if job:
                    job.cancel()
        return rows


# All tabs of one server share the in-flight requests and last successful poll.
uplinks = UplinkHealth()
