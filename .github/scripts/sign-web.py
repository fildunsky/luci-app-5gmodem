"""Sign one cross-platform Web release with the pinned package signing key."""
from base64 import b64encode
from hashlib import sha256
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
from zipfile import ZipFile


def sign(version, folder, out, key):
    if not re.fullmatch(r'\d+\.\d+\.\d+', version):
        raise ValueError('Unexpected version')
    feed = out / 'feed/web'
    feed.mkdir(parents=True)
    metadata = {}
    for target in ('linux', 'windows-amd64', 'windows-arm64'):
        name = f'5gmodem-web-{version}-{target}.zip'
        file = folder / name
        with ZipFile(file) as package:
            if (package.read('app/target').decode() != target or
                    package.read('app/desktop/linux/build-version').decode().strip() != 'PKG_VERSION:=' + version or
                    package.read('app/update.pem') != (out / 'feed/keys/5gmodem.pem').read_bytes()):
                raise ValueError(f'Incorrect Web artifact {name}')
        metadata[target] = dict(size=file.stat().st_size, sha256=sha256(file.read_bytes()).hexdigest())
        shutil.copyfile(file, feed / name)
        shutil.copyfile(file, out / 'release' / name)
    data = json.dumps(dict(version=version, packages=metadata), sort_keys=True).encode()
    sig = subprocess.check_output(['openssl', 'dgst', '-sha256', '-sign', str(key)],
                                  input=b'5gmodem-web-v1\n' + data)
    index = feed / '5gmodem-web.json'
    index.write_text(json.dumps(dict(data=b64encode(data).decode(), signature=b64encode(sig).decode())))
    shutil.copyfile(index, out / 'release' / index.name)


if __name__ == '__main__':
    sign(sys.argv[1].removeprefix('v'), *map(Path, sys.argv[2:]))
