# OpenStick Debian Bridge (`openstick-bridge`)

Open-source HTTP/JSON API, Web UI, and IPv4/IPv6 IP Passthrough (Bridge) daemon for Qualcomm MSM8916 USB sticks running Debian (`ModemManager` + `NetworkManager` + `qmicli`).

## Purpose and Source

Standard Debian OpenStick builds ([OpenStick/OpenStick](https://github.com/OpenStick/OpenStick) with `ModemManager` + `NetworkManager`) have no built-in HTTP server matching `luci-app-5gmodem`, while the stock AI OpenStick firmware ([ai-openstick-firmware](https://github.com/rodyukov89/ai-openstick-firmware/releases), [aistick.ru](https://aistick.ru/), [`OpenStickSetup.exe`](https://firmware.aistick.ru/OpenStickSetup.exe)) targets Debian 11 / kernel 5.15 on `UFI001C_MB_V01` boards and replaces `ModemManager` with its own Go services.

`openstick-bridge` bridges that gap for sticks running standard Debian (e.g. Debian 13, kernel 6.6, `UFI003` and similar MSM8916 boards): it keeps `ModemManager` + `NetworkManager` intact, emulates the AI OpenStick HTTP/JSON API expected by `luci-app-5gmodem` (`openstick.sh`, `openstick-api.uc`, `gps.sh`) over USB RNDIS (`192.168.5.1`), and adds features missing from both upstream distributions:
- **IPv4 + IPv6 IP Passthrough (Bridge) mode** (`net_mode.py`) while keeping stick management reachable at `192.168.5.1` and preserving internet access on the stick itself, plus automatic route re-apply after `usb0` link bounces;
- **Extended QMI/SIM radio telemetry & band control** (`modem_ctrl.py`, `/api/bands`) for LTE/3G band selection, neighbor cells, TA distance, `IMSI`/`ICCID`, and SoC thermal zones;
- **QMI Voice USSD fallback** alongside GSM `AT+CUSD` over `/dev/wwan0at0`;
- **GNSS control API** (`/api/gps`) enabling `gps-nmea`/`gps-raw`, `refresh-rate=2`, and `GSV` NMEA sentences;
- **SIM hot-insert / hot-swap detection** (`sim_hotplug_loop` + `POST /api/sim/refresh`).

## Included files
- `modem_ctrl.py` — ModemManager + QMI telemetry (RSRP/RSRQ/SINR/RSSI, EARFCN, PCI, CID, eNB ID, TAC, neighbors, TA distance), SIM info (`IMSI`, `ICCID`), LTE/3G band selection, radio mode switch, SMS, QMI Voice / GSM AT+CUSD USSD, GNSS control (`get_gps`/`set_gps` with refresh-rate=2 and GSV NMEA types), and SIM hot-insert/hot-swap detection (`sim_hotplug_loop` / `refresh_sim`).
- `net_mode.py` — IPv4 + IPv6 IP Passthrough (Bridge) on `usb0` via `dnsmasq` (DHCP + Option 121) + `proxy_arp` + `nftables` DNAT/SNAT, re-applying bridge routes after `usb0` link bounces (stick stays reachable at `192.168.5.1` and retains internet access).
- `server.py` — Local HTTP server (`:80`) implementing `/api/login`, `/api/status`, `/api/radio`, `/api/bands`, `/api/sms*`, `/api/ussd`, `/api/gps`, `/api/sim/refresh`, `/api/network-mode`, `/api/usb-mode`.
- `openstick-bridge.service` — systemd unit for `/opt/openstick-bridge/server.py`.
- `95-openstick-bridge` — NetworkManager dispatcher hook to re-apply bridge rules on `wwan0` / `usb0` changes.
