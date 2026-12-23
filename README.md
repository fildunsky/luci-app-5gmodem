# luci-app-5gmodem

*[Русский](README.ru.md) · [简体中文](README.zh-CN.md) · [日本語](README.ja.md) · [Tiếng Việt](README.vi.md) · [Bahasa Indonesia](README.id.md) · [繁體中文](README.zh-TW.md)*

Manage modems on OpenWrt, Linux and Windows.

<img width="1960" height="1474" alt="Screenshot From 2026-07-30 07-02-39" src="https://github.com/user-attachments/assets/1adb9ca6-8f38-445c-8cb8-2a0f6b8005c9" />

## Installation

Connect to the router over SSH. On standard OpenWrt 25.12 (APK) or 24.10 (OPKG), run one command for your edition. For PhotonicatWrt, use the [Photonicat 2 instructions](#photonicat-2--photonicatwrt-26100-apk).

**Full**

```sh
(f=$(mktemp) || exit 1; trap 'rm -f "$f"' EXIT; wget -O "$f" https://fildunsky.github.io/luci-app-5gmodem/install.sh && echo "2726f841b697b071c320f6c8b3ec5a32f05dfb4a922b99994ef539cb7679e2e3  $f" | sha256sum -c - && sh "$f" full)
```

**Lite**

```sh
(f=$(mktemp) || exit 1; trap 'rm -f "$f"' EXIT; wget -O "$f" https://fildunsky.github.io/luci-app-5gmodem/install.sh && echo "2726f841b697b071c320f6c8b3ec5a32f05dfb4a922b99994ef539cb7679e2e3  $f" | sha256sum -c - && sh "$f" lite)
```

### Photonicat 2 · PhotonicatWrt 26.10.0 (APK)

```sh
(f=$(mktemp) || exit 1; trap 'rm -f "$f"' EXIT; wget -O "$f" https://raw.githubusercontent.com/fildunsky/luci-app-5gmodem/master/install-photonicat2.sh && echo "c11ae8232d41cc3fd21db0f2e6d3f1f203d5c433a42ced9094be4aca6eca757c  $f" | sha256sum -c - && sh "$f" luci-app-5gmodem)
```

Once the signed feed is enabled, update from 5gmodem settings or your package manager.

Full includes ModemManager and the QMI/MBIM packages. Lite uses less storage and relies on the AT port for metrics, SMS and band selection. Keep Full if your connection depends on its packages.

[Manual installation, removal and reinstallation](docs/installation.md)

> **Pulling data out of the app from your own service?** Smart home, an
> external display, someone else's dashboard, a hand-written script - it is all
> in one place: [Telemetry: how to consume the metrics](docs/telemetry.md).
> Field format, the consumer contract, and four delivery options - file, SSH,
> MQTT, HTTP.

## Modem not working or not supported?

Send a diagnostic report: that is how new modems get added and bugs get fixed.

1. In LuCI open **Modem → 5G Modem → Modem**, find **Diagnostic report** and press **Collect logs** - the file downloads to your computer. If the page does not open, run this over SSH and copy the file from the router:
   ```sh
   /usr/share/5gmodem/collect.sh run > /tmp/5gmodem-diag.txt
   ```
2. [Open an issue](../../issues/new) with the modem model and what goes wrong, and attach the file.

Before posting, review the report and remove personal data, including IMEI, IMSI, ICCID and phone numbers.

## Features

- **Easy create modem interface** button (Modem Settings) — sets up a `network` interface for the modem automatically.
- **Dual modem mode and uplink switcher**
- **Dual sim and eSIM switch** tested and working with the Fibocom FM350-GL (AT) and Foxconn T99W175 / Thales MV31-W (MBIM) — install our patched `lpac` for your platform from the [lpac-build releases](https://github.com/fildunsky/lpac-build/releases/latest) (see the [eSIM / lpac](#esim--lpac) section below)!
- **Network** — advanced signal level, operator, technology with carrier aggregation (e.g. `4G+ | B1 + B40 / B7 / B3`), interface IPv4/IPv6, connection statistics and modem temperature (if the modem reports it).
- **Band & mode management** — pick the network mode (Auto / 2G / 3G / 4G / 4G+5G / 5G) and toggle individual LTE/NR bands.
- **TTL fixing** — force incoming/outgoing IPv4 TTL and IPv6 hop-limit on the modem interface (via an `nftables` include in `fw4`).
- **Cell tower map** — the Cell ID is a button that opens the tower on [4cells.ru](https://4cells.ru).
- **Modem restart** — one-click soft radio restart `AT+CFUN=4,1` and modem reset `AT+CFUN=1,1`.
- **SMS Inbox / Send**, **USSD** and **AT** tabs, each with a collapsible per-tab settings panel. Optional e-mail forwarding of incoming SMS and LED/notification support.
- **Telegram bot** — incoming SMS reach the chat from every modem, and `/sms`, `/status` and `/modem` work from the chat.
- **Neighbour cells** — a table under carrier aggregation: the serving cell and its neighbours with PCI, channel and levels (Fibocom FM350-GL, QMI modems).
- **APN database update button** — refresh the world operator database (GNOME MBPI + AOSP) without reinstalling the app.
- **Port auto-detect** — the AT port and network interface are detected automatically; can be set manually.
- **USB sticks that have no AT ports** (Huawei HiLink and relatives) are supported too — see below.
- **Telemetry for smart homes** — a flat JSON at `/tmp/5gmodem/tele.json` (signal, operator, mode, aggregation, rates, SMS count) plus optional MQTT publishing with Home Assistant auto-discovery; see [docs/telemetry.md](docs/telemetry.md).
- **`5gtop`** — a terminal dashboard with the same data, for when you are on SSH and not in a browser.

## Examples of supported modems

Features depend on firmware and connection mode. HiLink USB modems without AT ports are also supported.

- Altair ALT3100 / ALT3800
- Compal RXM-G1
- Dell DW5821e / Foxconn T77W968
- Dell DW5829e
- Dell DW5930e
- Fibocom FG360
- Fibocom FM350-GL
- Fibocom L850 / L860
- Fibocom NL668-EAU
- Foxconn T99W175 / Thales MV31-W
- Foxconn T99W368
- Foxconn T99W373 / Thales MV32-W
- Gemtek WLTUBA-107/115 / WLTUBQ-108
- HP lt4120 / Foxconn T77W595
- Huawei E3372 / E3372h / E3372h-320
- MeigLink SLM770A-R
- NTmore JMR814
- NTmore NTLM-500 (Altair ALT3800)
- Olax F90
- Qualcomm MDM9600 / MDM9610 (Android)
- Quectel EC21-E
- Quectel EP06-E
- Quectel RG500Q-EA
- Quectel RM520N-GL
- Sierra EM9190
- SIMCom SIM7100E
- SIMCom SIM7600E-H
- SIMCom SIM7906 / SIM7912
- Telit FN990A28
- Telit LM960A18
- Tenda MF6
- Tri Cascade VOS 5G / SG500M2-X
- UFI003 (Qualcomm MSM8916)
- Yota 4G LTE (Swift WLTUBA-107)
- Yota LU150
- ZTE GW510-U
- ZTE MF286 / MF286A / MF289F

<img width="1960" height="1474" alt="Screenshot From 2026-07-30 07-02-52" src="https://github.com/user-attachments/assets/0bd100f7-780f-47e3-98a4-9729bf29ee8b" />

## OpenStick API for Debian

[Connect an OpenWrt router to a Debian stick](desktop/linux/README.md#serve-an-openwrt-router-from-debian) running 5gmodem Web with one ModemManager modem. The Linux preview is available from source.

## 5gtop

A terminal dashboard, for when you are on SSH rather than in a browser. Same
data as the web pages, same backend — no extra polling of the modem.

```sh
5gtop        # English
5gtop ru     # Russian
```

<img width="1656" height="1226" alt="Screenshot From 2026-07-19 23-36-52" src="https://github.com/user-attachments/assets/9fa44f0c-7eb9-4ca3-a2a3-9de962e94ee7" />

<img width="1658" height="640" alt="Screenshot From 2026-07-19 23-37-41" src="https://github.com/user-attachments/assets/f7cb2f47-384c-4767-accd-c87ad61e1dc1"/>

## eSIM / lpac

The eSIM tab (download / enable / disable / delete profiles, notifications) needs [`lpac`](https://github.com/estkme-group/lpac). The official OpenWrt 25.12 `lpac` (2.3.0) has a broken stdio backend, so we ship a **patched build** — [`fildunsky/lpac-build`](https://github.com/fildunsky/lpac-build) — with the native AT-driver robustness PRs, bare-CCHO support, and a loader fix for OpenWrt. It is a general-purpose build carrying every APDU backend (AT, QMI, uqmi, MBIM), so the app picks the right transport per modem: AT for **Fibocom FM350-GL**, MBIM/QMI for Qualcomm SDX55 modules such as **Foxconn T99W175 / Thales MV31-W**.

Download **your platform's** `.apk` from the [latest lpac-build release](https://github.com/fildunsky/lpac-build/releases/latest):

| File | Arch | Typical devices |
|------|------|-----------------|
| `lpac-25.12.5-mediatek-filogic.apk` | aarch64_cortex-a53 | WH3000 & new WiFi6 routers with USB |
| `lpac-25.12.5-rockchip-armv8.apk` | aarch64 | NanoPi R2S/R4S/R5S |
| `lpac-25.12.5-bcm27xx-bcm2711.apk` | aarch64_cortex-a72 | Raspberry Pi 4 |
| `lpac-25.12.5-armsr-armv8.apk` | aarch64_generic | VMs / containers / generic ARM64 |
| `lpac-25.12.5-armsr-armv7.apk` | arm | generic ARM32 |
| `lpac-25.12.5-ramips-mt7621.apk` | mipsel_24kc | Xiaomi / GL.iNet / Netgear |
| `lpac-25.12.5-ath79-generic.apk` | mips_24kc | older MIPS routers with USB |
| `lpac-25.12.5-x86-64.apk` | x86_64 | mini-PC / VM routers |

Use the publisher’s verification instructions before installing a standalone lpac build.

## Permissions

The app runs as **root** and exposes its capabilities through the ACL group
`luci-app-5gmodem` (`/usr/share/rpcd/acl.d/`). That group is **root-equivalent**,
which matters before granting it to anyone but a full administrator:

- it allows sending **any AT command** to the modem (via `atcmd.sh` - the AT
  console needs that by design). The `sms_tool` binary itself is no longer in the
  ACL: through it the browser could also run `send`, `delete all` and reach
  foreign `/dev/*`, with nothing able to check the arguments;
- reading the `5gmodem` config exposes the SMTP password for SMS forwarding if
  one is set (OpenWrt keeps passwords in `/etc/config` in clear text, the same
  way it keeps the Wi-Fi key).

## Credits

Based on the work of [Rafał Wabik (IceG)](https://github.com/4IceG) and [Cezary Jackiewicz](https://github.com/obsy). Signal-bar math adapted from [koshev-msk](https://github.com/koshev-msk). Licensed under **GPL-3.0**.
