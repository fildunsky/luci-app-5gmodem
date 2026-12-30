#!/usr/bin/env bash
set -euo pipefail

bash /feed/.github/scripts/fast-build.sh
cd /builder/staging_dir/host
PATH="$PWD/bin:$PATH" bash /feed/.github/scripts/check-luci-packages.sh /artifacts

# Only transfer the signing tool for this package format. Both pinned SDKs
# supply a wrapper with their own loader and a small set of runtime libraries.
if [ -x bin/apk ]; then tool=apk; else tool=usign; fi
files=("bin/$tool" "bin/.$tool.bin" lib/runas.so lib/ld-linux-x86-64.so.2 lib/libc.so.6 lib/libpthread.so.0)
tar -czf "/artifacts/$tool-host.tar.gz" "${files[@]}"
