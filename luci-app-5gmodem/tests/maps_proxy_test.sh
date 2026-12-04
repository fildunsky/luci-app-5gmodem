#!/bin/sh
set -eu
here=$(cd "$(dirname "$0")" && pwd)
src=${1:-$here/../root/usr/libexec/rpcd/5gmodem_maps}
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
mkdir "$work/bin"
: > "$work/jshn.sh"
cat > "$work/bin/uci" <<'EOF'
#!/bin/sh
[ "$*" = '-q get 5gmodem.@5gmodem[0].maps_proxy' ] || exit 2
printf '%s' "$TEST_MAPS_PROXY"
EOF
chmod +x "$work/bin/uci"
sed '/^maps_json_file()/,$d' "$src" > "$work/startup.sh"
cat >> "$work/startup.sh" <<'EOF'
[ "$https_proxy" = "$EXPECTED_PROXY" ]
[ "$HTTPS_PROXY" = "$EXPECTED_PROXY" ]
[ "$no_proxy" = "$EXPECTED_NO_PROXY" ]
[ "$NO_PROXY" = "$EXPECTED_NO_PROXY" ]
EOF
export PATH="$work/bin:$PATH" MODEM5G_MAP_JSHN="$work/jshn.sh"
export https_proxy=http://inherited.invalid:8080 HTTPS_PROXY=http://inherited.invalid:8080
export no_proxy='*' NO_PROXY='*'
export TEST_MAPS_PROXY= EXPECTED_PROXY=$https_proxy EXPECTED_NO_PROXY='*'
sh -e "$work/startup.sh"
for proxy in http://127.0.0.1:7895 socks5h://127.0.0.1:1080; do
	export TEST_MAPS_PROXY="$proxy" EXPECTED_PROXY="$proxy" EXPECTED_NO_PROXY=
	sh -e "$work/startup.sh"
done
echo 'PASS maps proxy override and inherited environment'
