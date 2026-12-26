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


def bind_device(sock, device):
    if os.name == 'nt':
        from windows_backend import bind_uplink
        bind_uplink(sock, device)
    else:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BINDTODEVICE, device.encode() + b'\0')


def probe(device, families):
    if not re.fullmatch(r'[A-Za-z0-9._:-]{1,15}', device):
        return 'unknown', 0
    attempted = False
    for family in families:
        for host in TARGETS[family]:
            if os.name != 'nt':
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
                    bind_device(conn, device)
                    start = monotonic()
                    attempted = True
                    conn.connect((host, 443))
                    return 'up', max(1, round((monotonic() - start) * 1000))
            except OSError:
                pass
    if attempted and 4 in families:
        return limited_probe(device)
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
                row.update(health='up' if status == 'limited' else status, hms=ms, limited=status == 'limited')
                self.rows[key] = status, ms, expiry, job
            for key in self.rows.keys() - seen:
                job = self.rows.pop(key)[3]
                if job:
                    job.cancel()
        return rows


# All tabs of one server share the in-flight requests and last successful poll.
uplinks = UplinkHealth()

# Same conservative targets as health.sh. A reply is enough to veto recovery,
# never evidence that a different uplink should be preferred.
LOCAL_TARGETS = ('77.88.55.242', '5.255.255.242', '87.240.132.72', '155.212.204.5')


def limited_probe(device):
    uncertain = False
    for target in LOCAL_TARGETS:
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as conn:
                conn.settimeout(1)
                bind_device(conn, device)
                start = monotonic()
                conn.connect((target, 443))
                return 'limited', max(1, round((monotonic() - start) * 1000))
        except TimeoutError:
            pass
        except OSError:
            uncertain = True
    return ('unknown' if uncertain else 'down'), 0


def _counter(device, name):
    if not re.fullmatch(r'[A-Za-z0-9._:-]{1,15}', device):
        return None
    try:
        with open('/sys/class/net/' + device + '/statistics/' + name) as stream:
            return int(stream.read())
    except (OSError, ValueError):
        return None


def rx_packets(device):
    return _counter(device, 'rx_packets')


def other_route(device):
    # Direct owners have no NetworkManager samples. A second default route
    # only lengthens the cooldown. It never authorizes switching routes.
    try:
        with open('/proc/net/route') as routes:
            for line in routes:
                cols = line.split()
                if len(cols) >= 8 and cols[0] != device and cols[1] == cols[7] == '00000000' and int(cols[3], 16) & 1:
                    return True
    except (OSError, ValueError):
        pass
    return False


class SilentRecovery:
    """Only the existing connection owner may consume a recovery request."""
    def __init__(self):
        self.key = self.future = self.rx = self.overruns = None
        self.since = self.due = self.next_probe = self.attempts = self.failures = 0
        self.reason = ''
        self.good_since = None

    def snapshot(self):
        if not self.reason or not self.key:
            return ''
        remaining = max(0, round(max(self.due, self.next_probe) - monotonic()))
        if self.reason in ('exhausted', 'limited', 'unknown', 'traffic'):
            remaining = 0
        return f'recovery {self.key[0]} {self.reason} {remaining}\n'

    def suspend(self):
        if self.future:
            self.future.cancel()
        self.rx = self.future = self.good_since = self.overruns = None
        if not self.attempts or self.due <= monotonic():
            self.reason = ''
        elif self.reason != 'overflow':
            self.reason = 'silent'
        self.failures = 0

    def check(self, device, families, backup=False):
        now = monotonic()
        key = (device, families)
        if key != self.key:
            self.suspend()
            self.key = key
            self.attempts = self.due = self.next_probe = 0
            self.reason = ''
        rx = rx_packets(device)
        if rx is None or not families:
            self.suspend()
            return False
        if self.future and self.future.done():
            try:
                status, _, stamp = self.future.result()
            except (OSError, SubprocessError, ValueError):
                status, stamp = 'unknown', now
            self.future = None
            if now - stamp > 30:
                status = 'unknown'
            if status in ('up', 'limited'):
                self.failures = 0
                self.reason = 'limited' if status == 'limited' else ''
                self.good_since = self.good_since or now
                self.since, self.rx = now, rx
                self.overruns = _counter(device, 'rx_over_errors')
            elif status == 'down' and self.rx == rx:
                self.failures += 1
                self.reason = 'silent' if self.attempts else 'wait'
                self.good_since = None
                if self.failures >= 3 and now >= self.due and now - self.since >= 90:
                    if self.attempts >= 4:
                        self.reason = 'exhausted'
                        return False
                    delay = (300, 900, 1800, 1800)[self.attempts]
                    self.attempts += 1
                    if backup is None:
                        backup = other_route(device)
                    self.due = now + delay * (2 if backup else 1)
                    current = _counter(device, 'rx_over_errors')
                    overflow = current is not None and self.overruns is not None and current > self.overruns
                    self.reason = 'overflow' if overflow else 'silent'
                    self.overruns = current
                    self.failures = 0
                    self.since = now
                    return True
            else:
                self.failures = 0
                self.reason = 'unknown'
                self.good_since = None
        if self.rx != rx:
            if self.rx is not None:
                self.good_since = self.good_since or now
                self.reason = 'traffic' if self.attempts else ''
            self.rx, self.since, self.failures = rx, now, 0
            self.overruns = _counter(device, 'rx_over_errors')
            if self.future:
                self.future.cancel()
                self.future = None
        if self.good_since is not None and now - self.good_since >= 150 and now - self.since < 45:
            self.attempts = self.due = 0
            self.reason = ''
        if now - self.since >= 90 and not self.future and now >= self.next_probe:
            self.next_probe = now + 30
            self.future = uplinks.pool.submit(_sample, device, families)
        return False
