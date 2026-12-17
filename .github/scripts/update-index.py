"""Publish an API-independent update index beside the signed packages."""
import hashlib
import json
from pathlib import Path
import re
import shutil
import sys


def build(tag, root, body):
    if not re.fullmatch(r'v[0-9]+(?:\.[0-9]+)+', tag) or not body.strip():
        raise ValueError('Invalid update tag or empty release notes')
    feed = root / 'feed'
    release = root / 'release'
    extra = feed / 'updates' / tag
    extra.mkdir(parents=True, exist_ok=True)
    for name in ('ipk-sha256sums', 'ipk-sha256sums.sig', *(
            f'notes-{lang}.txt' for lang in ('ru', 'id', 'ja', 'vi', 'zh_Hans', 'zh_Hant'))):
        shutil.copyfile(release / name, extra / name)
    assets = []
    for ext, folder in [('apk', 'apk'), ('ipk', 'opkg')]:
        for path in sorted((feed / folder).glob(f'*.{ext}')):
            if path.name.startswith(('luci-app-5gmodem', '5gmodem-mtk-at')):
                assets.append(dict(name=path.name, size=path.stat().st_size,
                                   digest='sha256:' + hashlib.sha256(path.read_bytes()).hexdigest()))
    data = dict(source='pages', tag_name=tag, body=body.strip(), assets=assets)
    (feed / 'latest.json').write_text(json.dumps(data, ensure_ascii=False), encoding='utf-8')


if __name__ == '__main__':
    build(sys.argv[1], Path(sys.argv[2]), sys.stdin.read())
