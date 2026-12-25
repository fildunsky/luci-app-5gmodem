#!/bin/sh
set -eu

cd "$(dirname "$0")/../.."
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

if [ -z "${ZIG:-}" ]; then
	curl -fsSL --retry 3 -o "$work/zig.tar.xz" \
		https://ziglang.org/download/0.15.2/zig-x86_64-linux-0.15.2.tar.xz
	printf '%s  %s\n' 02aa270f183da276e5b5920b1dac44a63f1a49e55050ebde3aecc9eb82f93239 \
		"$work/zig.tar.xz" | sha256sum -c -
	tar -xJf "$work/zig.tar.xz" -C "$work" --strip-components=1
	ZIG="$work/zig"
fi

src=luci-app-5gmodem/src
selector=luci-app-5gmodem/root/usr/share/5gmodem/hp-qmi-connect.sh
mkdir -p "$src/qmi-connectors"
for target in x86_64 x86 arm aarch64 mips mipsel mips64 mips64el powerpc powerpc64 powerpc64le riscv64 loongarch64; do
	set -- -target "$target-linux-musl"
	case "$target" in
		arm) set -- -target arm-linux-musleabi -mcpu=arm926ej_s ;;
		mips|mipsel) set -- -target "$target-linux-musleabi" -march=mips32 -msoft-float ;;
		mips64|mips64el) set -- -target "$target-linux-muslabi64" ;;
		powerpc) set -- -target powerpc-linux-musleabi ;;
	esac
	"$ZIG" cc "$@" -Os -static -s -o "$work/qmi-connect" "$src/qmi-connect.c"
	id=$(sh "$selector" --elf-id "$work/qmi-connect")
	install -m 755 "$work/qmi-connect" "$src/qmi-connectors/$id"
done

# The Telstra firmware supplies the MIPC shared library on arm64 musl.
"$ZIG" cc -target aarch64-linux-musl -dynamic -Os -s -o "$src/fg360-mipc.prebuilt" "$src/fg360-mipc.c" -ldl
