#!/bin/sh
# Build the standalone desktop drivers from a local checkout of the patched lpac.
set -eu
[ "$#" = 2 ] || { echo "usage: $0 LPAC_SOURCE OUTPUT_DIRECTORY" >&2; exit 2; }
source_dir=$(realpath "$1")
[ -f "$source_dir/CMakeLists.txt" ] && [ -f "$source_dir/driver/apdu/mbim.c" ] || exit 2
[ ! -e "$2" ] || { echo "Output already exists" >&2; exit 1; }
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
cmake -S "$source_dir" -B "$work/build" -DCMAKE_BUILD_TYPE=Release \
    -DLPAC_WITH_APDU_PCSC=OFF -DLPAC_WITH_APDU_QMI=ON -DLPAC_WITH_APDU_MBIM=ON \
    -DLPAC_WITH_APDU_AT=ON -DLPAC_WITH_HTTP_CURL=ON -DSTANDALONE_MODE=ON \
    -DUSE_SYSTEM_DEPS=ON -DCMAKE_INTERPROCEDURAL_OPTIMIZATION=OFF
cmake --build "$work/build" -j "${JOBS:-2}"
DESTDIR="$work/output" cmake --install "$work/build"
dir=$work/output/executables
for driver in apdu_mbim apdu_qmi apdu_at http_curl; do
    test -s "$dir/driver/driver_$driver.so"
done
LD_LIBRARY_PATH="$dir/lib" "$dir/lpac" version
mkdir -p "$(dirname "$2")"
mkdir "$2"
cp -a "$dir/." "$2/"
