#!/usr/bin/env python3
"""Build a self-contained BusyBox installer and check its README pins."""
import argparse
import hashlib
from pathlib import Path
import re
import sys


HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
SHARE = ROOT / 'luci-app-5gmodem/root/usr/share/5gmodem'
READMES = [ROOT / name for name in ('README.md', 'README.ru.md', 'README.id.md', 'README.ja.md',
                                   'README.vi.md', 'README.zh-CN.md', 'README.zh-TW.md')]


def build():
    helper = (SHARE / 'feed-key.sh').read_text()
    feed = re.search(r'^feed=(https://\S+)$', helper, re.M).group(1)
    path = 'keys=/usr/share/5gmodem/keys'
    if helper.count(path) != 1:
        raise ValueError('Unexpected feed-key.sh key directory')
    helper = helper.replace(path, 'keys="$work/keys"')
    keys = []
    for name in ('5gmodem.pem', '5gmodem.pub'):
        key = (SHARE / 'keys' / name).read_bytes()
        digest = hashlib.sha256(key).hexdigest()
        if not key.endswith(b'\n') or b'\nPUBLIC_KEY\n' in key:
            raise ValueError(f'Unexpected format of {name}')
        keys.append(f'''cat > "$work/keys/{name}" <<'PUBLIC_KEY'
{key.decode('ascii')}PUBLIC_KEY
printf '%s  %s\\n' {digest} "$work/keys/{name}" | sha256sum -c -''')
    source = (HERE / 'install.sh.in').read_text()
    return (source.replace('@FEED@', feed).replace('@KEYS@', '\n'.join(keys))
            .replace('@FEED_KEY@', helper.rstrip()).encode('utf-8'))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--update-readmes', action='store_true', help='refresh the two installer pins per README')
    args = parser.parse_args()
    installer = build()
    digest = hashlib.sha256(installer).hexdigest()
    for path in READMES:
        text = path.read_text()
        updated, count = re.subn(r'(?<=/install\.sh && echo ")[0-9a-f]{64}(?=  \$f")', digest, text)
        if count != 2:
            sys.exit(f'{path.name}: expected Full and Lite installer commands')
        if args.update_readmes:
            path.write_text(updated)
        elif updated != text:
            sys.exit(f'{path.name}: stale installer checksum. Run {parser.prog} --update-readmes')
    if not args.update_readmes:
        sys.stdout.buffer.write(installer)


if __name__ == '__main__':
    main()
