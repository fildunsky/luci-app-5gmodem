"""Stable bootstrap. Updates only replace the selected application directory."""
import os
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parent


def selected():
    try:
        name = (ROOT / 'current').read_text('ascii').strip()
    except FileNotFoundError:
        return ROOT / 'app'
    if not re.fullmatch(r'v\d+\.\d+\.\d+-[a-f0-9]{12}', name):
        raise SystemExit('Invalid 5gmodem Web version selector')
    return ROOT / 'versions' / name


def main():
    args = sys.argv[1:] or ['--open']
    if os.name == 'nt':
        args = ['--tray', *args]
    while True:
        app = selected()
        python = app / 'runtime/pythonw.exe' if os.name == 'nt' else sys.executable
        server = app / 'desktop/linux/web.py'
        result = subprocess.call([str(python), '-EsB', '-X', 'utf8', str(server), *args],
                                 env=dict(os.environ, MODEM_WEB_PORTABLE=str(ROOT)))
        if result != 75 or selected() == app:
            return result
        args = [arg for arg in args if arg != '--open']


if __name__ == '__main__':
    try:
        try:
            code = main()
        except (OSError, ValueError, SystemExit):
            if os.name != 'nt':
                raise
            code = 1
        if code and os.name == 'nt':
            from ctypes import windll
            windll.user32.MessageBoxW(None, 'Не удалось запустить 5gmodem Web. Проверьте, что архив '
                                      'распакован целиком, а порт 8088 свободен.', '5gmodem Web', 0x10)
        sys.exit(code)
    except KeyboardInterrupt:
        pass
