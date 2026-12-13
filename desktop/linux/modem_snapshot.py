"""Private, read-only handoff from the Linux modem owner to local UI clients."""
import json
import os
from pathlib import Path
import socket
from threading import Thread
from time import monotonic

ENDPOINT = Path('/run/5gmodem-lcd/modems.sock')
MAX_BYTES = 512 * 1024
MAX_AGE = 25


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
