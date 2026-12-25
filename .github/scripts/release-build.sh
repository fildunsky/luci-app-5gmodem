#!/usr/bin/env bash
set -euo pipefail

bash /feed/.github/scripts/fast-build.sh
cd /builder/staging_dir/host
PATH="$PWD/bin:$PATH" bash /feed/.github/scripts/check-fg360.sh /artifacts

# An SDK may ship a dynamically linked host tool with a wrapper and local libraries.
for tool in apk usign; do
	[ -x "bin/$tool" ] || continue
	files=("bin/$tool" lib)
	if [ -f "bin/.$tool.bin" ]; then files+=("bin/.$tool.bin"); fi
	tar -czf "/artifacts/$tool-host.tar.gz" "${files[@]}"
done
