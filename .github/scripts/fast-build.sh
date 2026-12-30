#!/bin/bash
set -eo pipefail

[ "$#" -gt 0 ] || set -- luci-app-5gmodem
for pkg in "$@"; do
	case "$pkg" in luci-app-5gmodem|5gmodem-mtk-at) ;; *) echo "unsupported package: $pkg" >&2; exit 2 ;; esac
done

cd /builder
if [ -f /sdk/sdk.tar ]; then
	echo "::group::extract cached SDK"
	tar xf /sdk/sdk.tar --strip=1 --no-same-owner -C /builder
	echo "::endgroup::"
elif [ -f setup.sh ]; then
	bash setup.sh
fi

sed \
	-e 's,https://git.openwrt.org/feed/,https://github.com/openwrt/,' \
	-e 's,https://git.openwrt.org/openwrt/,https://github.com/openwrt/,' \
	-e 's,https://git.openwrt.org/project/,https://github.com/openwrt/,' \
	feeds.conf.default | grep -E '^src-git(-full)? (base|luci) ' > feeds.conf
echo "src-link modem /feed/" >> feeds.conf
echo "::group::feeds.conf"; cat feeds.conf; echo "::endgroup::"

echo "::group::feeds update"
./scripts/feeds update -a
echo "::endgroup::"

echo "::group::feeds install"
for pkg in "$@"; do
	./scripts/feeds install -p modem -f "$pkg" 2>&1 | tail -40
done
echo "::endgroup::"

echo "::group::defconfig"
make defconfig >/dev/null
grep -E "5gmodem|^CONFIG_ALL" .config || true
echo "::endgroup::"

for pkg in "$@"; do
	if [ "$pkg" = luci-app-5gmodem ]; then
		# Keep all runtime packages in the SDK metadata. Only the toolchain
		# and LuCI host tools are needed to package our prebuilt helpers.
		tools=(package/toolchain/compile package/luci-base/host/compile)
		if [ -L package/feeds/base/lua ]; then tools+=(package/lua/host/compile); fi
		make -j"$(nproc)" V=w "${tools[@]}"
		make -j"$(nproc)" V=w NO_DEPS=1 "package/$pkg/compile"
	else
		make -j"$(nproc)" V=w "package/$pkg/compile"
	fi
done

mkdir -p /artifacts
find bin/ -type f \( -name '*5gmodem*.ipk' -o -name '*5gmodem*.apk' \) -exec cp -v {} /artifacts/ \;
