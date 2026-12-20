"""Private, read-only handoff from the Linux modem owner to local UI clients."""
import json
import os
from pathlib import Path
import re
import socket
from threading import Thread
from time import monotonic

ENDPOINT = Path('/run/5gmodem-lcd/modems.sock')
MAX_BYTES = 512 * 1024
MAX_AGE = 25
PANEL = ENDPOINT.with_name('web-panel.json')


def publish_panel(item, stamp, path=PANEL):
    """Send only display fields back to an LCD watchdog, never a second modem owner."""
    from telemetry import write_json
    try:
        if not path.parent.is_dir() or path.parent.stat().st_uid != os.geteuid():
            return
        if not item:
            path.unlink(missing_ok=True)
            return
        row = item['luci']
        link = item['connection']
        screen = {k: item.get(k) for k in ('id', 'name', 'operator', 'state', 'signal', 'sim_state')}
        # A HiLink mode can already contain the band shown by the widget.
        mode = item.get('mode') or ''
        screen['mode'] = re.sub(r'\s+[Bn]\d+(?:\+[Bn]\d+)*$', '', mode)
        code = str(row.get('operator_mcc', '')) + str(row.get('operator_mnc', ''))
        if re.fullmatch('[0-9]{5,6}', code):
            screen['operator_code'] = code
        sim_code = item.get('sim_operator_code') or row.get('sim_operator_code')
        if isinstance(sim_code, str) and re.fullmatch('[0-9]{5,6}', sim_code):
            screen['sim_operator_code'] = sim_code
        screen['connection_owner'] = 'web'
        screen['connection'] = {k: link[k] for k in ('interface', 'ipv4', 'ipv6', 'seconds', 'rx_bytes', 'tx_bytes')
                                if link.get(k) not in (None, '', '-')}
        screen['serving_cell'] = {k: row[field] for k, field in (
            ('pci', 'pci'), ('earfcn', 'earfcn'), ('tac', 'tac_dec'), ('id', 'cid_dec'))
            if str(row.get(field, '')).isdecimal()}
        metrics = item['metrics']['values']
        screen['metrics'] = {'values': {k: metrics[k] for k in ('csq', 'rssi', 'rsrp', 'rsrq', 'sinr') if k in metrics}}
        screen['luci'] = {k: row[k] for k in ('pband', 'mtemp', 's1band', 's2band', 's3band', 's4band',
                                               's1state', 's2state', 's3state', 's4state') if k in row}
        write_json(path, dict(at=stamp, panel=screen), mode=0o600)
    except OSError:
        pass  # An optional display must never interrupt Web polling.


def display_panel(path=PANEL, usb=Path('/sys/bus/usb/devices')):
    """Discard a stale snapshot even if Web stopped before an unplug."""
    try:
        if path.is_symlink() or path.stat().st_uid != os.geteuid():
            return None
        snapshot = json.loads(path.read_text())
        panel = snapshot['panel']
        key = re.fullmatch(r'web_([0-9]+-[0-9]+(?:\.[0-9]+)*)_([0-9]+)', panel['id'])
        if (key and 0 <= monotonic() - snapshot['at'] < MAX_AGE
                and (usb / key[1] / 'devnum').read_text().strip() == key[2]):
            return panel
    except (OSError, KeyError, TypeError, ValueError):
        pass
    return None


class SnapshotPublisher:
    """One bounded, in-memory response. There is no request or command protocol."""
    def __init__(self, path=ENDPOINT):
        self.path = path
        self.payload = b''
        self.server = socket.socket(socket.AF_UNIX)
        try:
            if path.parent.is_symlink() or path.parent.stat().st_uid != os.geteuid():
                raise OSError('Wrong runtime directory owner')
            if path.is_socket():
                path.unlink()  # The owner already holds watchdog.lock.
            self.server.bind(str(path))
            path.chmod(0o600)
            self.server.listen(4)
            self.server.settimeout(0.5)
            self.thread = Thread(target=self._serve, daemon=True, name='modem-snapshots')
            self.thread.start()
        except BaseException:
            self.server.close()
            raise

    def publish(self, items, seconds):
        # The local authenticated UI needs SIM details. Never persist them, and
        # never copy the inbox or SMS contents into a network-page response.
        rows = [{k: v for k, v in m.items() if k not in ('inbox', 'inbox_error')} for m in items]
        if rows and seconds is not None and rows[0].get('connection'):
            rows[0]['connection'] = dict(rows[0]['connection'], seconds=seconds)
        try:
            data = json.dumps(dict(at=monotonic(), modems=rows), allow_nan=False,
                              separators=(',', ':')).encode()
            self.payload = data if len(data) <= MAX_BYTES else b''
        except (ValueError, TypeError):
            self.payload = b''

    def _serve(self):
        while self.server.fileno() != -1:
            try:
                client, _ = self.server.accept()
                with client:
                    client.settimeout(0.5)
                    client.sendall(self.payload)
            except OSError:
                continue

    def close(self):
        self.server.close()
        self.thread.join(timeout=1.2)
        self.path.unlink(missing_ok=True)


def owner_snapshot(path=ENDPOINT):
    """None means standalone. A live owner with no fresh data still owns the modem."""
    try:
        if not path.is_socket() or path.is_symlink() or path.stat().st_uid != os.geteuid():
            return None
        with socket.socket(socket.AF_UNIX) as client:
            client.settimeout(1)
            client.connect(str(path))
            with client.makefile('rb') as stream:
                raw = stream.read(MAX_BYTES + 1)
    except socket.timeout:
        return []
    except OSError:
        return None
    if not raw or len(raw) > MAX_BYTES:
        return []
    try:
        sample = json.loads(raw)
        if (0 <= monotonic() - sample['at'] <= MAX_AGE and isinstance(sample['modems'], list)
                and all(isinstance(row, dict) and row.get('id') for row in sample['modems'])):
            return sample['modems']
    except (ValueError, KeyError, TypeError):
        pass
    return []
