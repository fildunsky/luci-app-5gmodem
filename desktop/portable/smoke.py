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
        assert post('/lan-panel', token=token) == []
        if os.name == 'nt':
            # Exercise the actual PowerShell inventory on both hosted architectures.
            subprocess.run([python, '-EsB', '-c',
                            'from windows_backend import inventory, query; '
                            'assert any(a["metrics"] for a in inventory(query()).values())'],
                           check=True, timeout=30, env=env)
        status = post('/web-update', token=token)
        assert status['stage'] == 'idle' and status['target'] == (root / 'target').read_text()
        assert post('/logout', token=token)['ok']
        print('Web smoke test passed:', status['current'], status['target'])
    finally:
        server.terminate()
        server.wait(timeout=10)


def windows_smoke():
    """Exercise the shipped GUI executable and normal tray exit, without a console."""
    import ctypes as c
    from ctypes import wintypes as w
    from ctypes import windll
    user = windll.user32
    user.FindWindowW.restype = w.HWND

    def window():
        return user.FindWindowW('5gmodem.Web.Tray', '5gmodem Web')

    def wait_for(predicate):
        for _ in range(150):
            if predicate():
                return
            time.sleep(.1)
        raise TimeoutError('Tray window did not change state')

    exe = root.parent / '5gmodem.exe'
    # The GUI starts the default browser. It must keep its own LOCALAPPDATA
    # because the browser can remain open after the tray process has exited.
    if (Path(os.environ['LOCALAPPDATA']) / '5gmodem-web').exists():
        raise RuntimeError('Run the GUI smoke test on a clean Windows profile')
    assert not window()
    image = exe.read_bytes()
    pe = int.from_bytes(image[60:64], 'little')
    assert image[pe:pe+4] == b'PE\0\0'
    assert int.from_bytes(image[pe+92:pe+94], 'little') == 2  # Windows GUI subsystem
    assert (root / 'runtime/pythonw.exe').is_file()
    subprocess.run([exe], check=True, timeout=10)
    wait_for(window)
    hwnd = w.HWND(window())
    try:
        pid = w.DWORD()
        user.GetWindowThreadProcessId(hwnd, c.byref(pid))
        assert pid.value
        assert all(name not in ('5gmodem.cmd', '5gmodem.bat') for name in os.listdir(root.parent))
        with client.open('http://127.0.0.1:8088/access', timeout=5) as response:
            assert json.load(response)['windows']
        subprocess.run([exe], check=True, timeout=10)
        time.sleep(2)
        assert window() == hwnd.value
    finally:
        user.PostMessageW(hwnd, 0x10, 0, 0)
        wait_for(lambda: not window())
    print('Windows tray startup, repeat launch and exit passed')


if os.name == 'nt':
    windows_smoke()
