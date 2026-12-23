# Manual installation and removal

[← README](../README.md)

Choose the block for your OpenWrt version. For Lite, change the package name in the last command to `luci-app-5gmodem-lite`.

### APK · OpenWrt 25.12

```sh
(
  set -eu
  feed=https://fildunsky.github.io/luci-app-5gmodem
  work=$(mktemp -d)
  trap 'rm -rf "$work"' EXIT
  key_sha256=f9df764078e9b7a12e522591d502f7f1ccb66d3ef84803e92c18f756ad44c045
  wget -O "$work/5gmodem.pem" "$feed/keys/5gmodem.pem"
  printf '%s  %s\n' "$key_sha256" "$work/5gmodem.pem" | sha256sum -c -
  mkdir -p /etc/apk/keys /etc/apk/repositories.d /etc/5gmodem/feed-apk
  cp "$work/5gmodem.pem" /etc/5gmodem/feed-apk/5gmodem.pem
  cp "$work/5gmodem.pem" /etc/apk/keys/5gmodem.pem
  config=/etc/apk/repositories.d/customfeeds.list
  grep -Fxqs "$feed/apk/packages.adb" "$config" ||
    printf '\n%s\n' "$feed/apk/packages.adb" >> "$config"
  apk update
  apk add --upgrade luci-app-5gmodem
)
```

### OPKG · OpenWrt 24.10

If opkg signature verification is disabled, the installer verifies signatures using a temporary configuration. The 5gmodem feed is saved for future opkg updates when signature verification is already enabled.

```sh
(
  set -eu
  feed=https://fildunsky.github.io/luci-app-5gmodem
  work=$(mktemp -d)
  trap 'rm -rf "$work"' EXIT
  key_sha256=fa14a4a77e6da0a81bc4a8ac21add85269222b342b9bcea9c7b41619cdfdda11
  wget -O "$work/5gmodem.pub" "$feed/keys/5gmodem.pub"
  printf '%s  %s\n' "$key_sha256" "$work/5gmodem.pub" | sha256sum -c -
  for tool in opkg-key usign; do
    command -v "$tool" >/dev/null 2>&1 || {
      printf 'Required for signed opkg feeds: %s\n' "$tool" >&2
      exit 1
    }
  done
  mkdir -p /etc/5gmodem
  cp "$work/5gmodem.pub" /etc/5gmodem/feed-usign.pub
  opkg-key add /etc/5gmodem/feed-usign.pub
  config=/etc/opkg.conf
  entry="src/gz 5gmodem $feed/opkg"
  if grep -qsE '^[[:space:]]*option[[:space:]]+check_signature([[:space:]]|$)' /etc/opkg.conf /etc/opkg/*.conf; then
    grep -Fxqs "$entry" /etc/opkg.conf /etc/opkg/*.conf ||
      printf '%s\n' "$entry" > /etc/opkg/5gmodem.conf
  else
    config="$work/opkg.conf"
    cp /etc/opkg.conf "$config"
    printf '\noption check_signature\n' >> "$config"
    grep -Fxqs "$entry" /etc/opkg.conf /etc/opkg/*.conf ||
      printf '%s\n' "$entry" >> "$config"
  fi
  opkg -f "$config" update
  opkg -f "$config" install luci-app-5gmodem
)
```

Once the feed is connected, use the in-app updater or your package manager. The feed also supplies the available `luci-i18n-5gmodem-*` translation packages. For offline installation, use a local copy of the signed feed and import the same verified public key. The release also includes a signed `ipk-sha256sums` manifest for verifying individual IPK files before installation.

Full includes ModemManager and the QMI/MBIM packages. Lite is for devices with limited storage and uses the modem’s AT port for metrics, SMS and band control. Keep Full on routers that depend on its connection packages.

### Removal and reinstallation

For a routine update, run the installation command for the same edition. **Before removal, test an independent way back in**, such as a wired LAN connection. Both editions supply the `fibocom`, `qmiraw` and `mbimp` netifd handlers. A modem using one of these may fail to reconnect after removal, even with its network configuration intact.

1. Back up `/etc/config/5gmodem`, `/etc/config/network`, `/etc/config/dhcp`, `/etc/config/firewall` and the existing directories `/etc/5gmodem/` and `/etc/5gmodem-private/` off the router. Include any custom data paths. Keep the backup private and check that you can read it.
2. Preview the transaction with `apk del --simulate luci-app-5gmodem` or `opkg --noaction remove luci-app-5gmodem`. For Lite, use `luci-app-5gmodem-lite`. Stop if the plan includes packages required for connectivity. Avoid forced removal or dependency cleanup.
3. Run only the matching command below.

| OpenWrt | Full | Lite |
|---|---|---|
| 25.12 | `apk del luci-app-5gmodem` | `apk del luci-app-5gmodem-lite` |
| 24.10 | `opkg remove luci-app-5gmodem` | `opkg remove luci-app-5gmodem-lite` |

Removal can leave DNS rebind exceptions in `/etc/config/dhcp`. Compare the `rebind_domain` entries with your backup before changing them. Some may predate 5gmodem.

The package manager can leave network interfaces, firewall zone memberships, keys and feed entries in place. These read-only commands show what remains.

```sh
uci -q show network | grep -E '\.(proto|modem_path)='
uci -q get 'dhcp.@dnsmasq[0].rebind_domain'
uci -q show firewall | grep -E '\.(name|network)='
if command -v apk >/dev/null; then
  grep -hF 'fildunsky.github.io/luci-app-5gmodem/apk' /etc/apk/repositories /etc/apk/repositories.d/*.list 2>/dev/null
  sha256sum /etc/apk/keys/5gmodem.pem
else
  grep -hF 'fildunsky.github.io/luci-app-5gmodem/opkg' /etc/opkg.conf /etc/opkg/*.conf 2>/dev/null
  sha256sum "/etc/opkg/keys/$(usign -F -p /etc/5gmodem/feed-usign.pub)"
fi
```

Match interface names to the firewall zones and compare the key digest with `key_sha256` in the matching manual instructions. A temporary OPKG feed leaves no new entry.

To reinstall, run the installation command for the same edition. Check the saved settings and restore only missing changes from your backup. Check modem connectivity before disconnecting LAN.
