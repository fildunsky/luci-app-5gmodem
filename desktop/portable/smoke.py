"""Start the extracted Web application and exercise the real local HTTP contract."""
from pathlib import Path
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
from urllib.request import build_opener, ProxyHandler, Request

root = Path(sys.argv[1]).resolve()
python = str(root / 'runtime/python.exe') if os.name == 'nt' else sys.executable
with socket.socket() as sock:
    sock.bind(('127.0.0.1', 0))
    port = sock.getsockname()[1]
url = f'http://127.0.0.1:{port}'
client = build_opener(ProxyHandler({}))


def post(path, **body):
    request = Request(url + path, json.dumps(body).encode(), {'Content-Type': 'application/json', 'Origin': url})
    with client.open(request, timeout=6) as result:
        return json.load(result)


with tempfile.TemporaryDirectory() as work:
    env = dict(os.environ, XDG_CONFIG_HOME=work, LOCALAPPDATA=work, XDG_RUNTIME_DIR=work,
               MODEM_WEB_PORTABLE=str(root.parent))
    subprocess.run([python, '-EsB', '-c',
                    'from cryptography.hazmat.primitives.asymmetric import ec; ec.generate_private_key(ec.SECP256R1())'],
                   check=True)
    server = subprocess.Popen([python, '-EsB', '-X', 'utf8', str(root / 'desktop/linux/web.py'),
                               '--port', str(port)], env=env)
    try:
        for i in range(80):
            if server.poll() is not None:
                raise RuntimeError('Web exited during startup')
            try:
                with client.open(url + '/settings', timeout=2) as page:
                    assert b'web.js' in page.read()
                break
            except OSError:
                time.sleep(.25)
        else:
            raise RuntimeError('Web startup timed out')
        for asset in ('/web.js', '/luci-static/resources/luci.js', '/luci-static/resources/view/modem5g/5gsettings.js'):
            with client.open(url + asset, timeout=5) as response:
                assert 'javascript' in response.headers['Content-Type']
                assert response.read()
        token = post('/login', password='')['token']
        assert 'config' in post('/widgets', token=token)
        status = post('/web-update', token=token)
        assert status['stage'] == 'idle' and status['target'] == (root / 'target').read_text()
        assert post('/logout', token=token)['ok']
        print('Web smoke test passed:', status['current'], status['target'])
    finally:
        server.terminate()
        server.wait(timeout=10)
