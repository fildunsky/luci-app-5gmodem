# ZTE and Tenda: goform web API and AT profiles

ZTE sticks and Mi-Fi devices (MF79 family, MF8xx, Tenda MF6) without AT ports are handled by `hilink.sh` through the ZTE goform API or the Tenda `getModules` API (shared code: [web-api-sticks.md](web-api-sticks.md)). ZTE routers and modules with AT ports (MF286 family, MF28D/MF290, MF821, P685M) use AT profiles with the ZTE `+ZRSSI`/`+ZCELLINFO`/`+ZCAINFO` set. MediaTek Mi-Fi devices that speak goform are described in [mediatek-mifi.md](mediatek-mifi.md). The ASR-based Notion/C300 with ZTE-like firmware is in [others-b.md](others-b.md#asr-pxa1826-notion-r281--c300-1-12864e28).

## Supported USB IDs

| USB ID | Model | Profile / backend | Metric sources |
|---|---|---|---|
| 19d2:* without AT (MF79U/MF79N, ...) | ZTE goform stick | `hilink.sh` `zte_metrics_json` | `goform_get_cmd_process?multi_data=1&cmd=...` |
| 19d2:0558, 19d2:0536 (debug) | Olax MT80 (ZXIC ZX297520), CD-ROM 19d2:0548 | `hilink.sh` `zte_metrics_json`, bands `modemband/19d20581` | `reqproc/proc_get` with `nv_*` fields; AT on the first two vendor ports in debug |
| 19d2:0581 (debug) | ZTE GW510-U (ZX297520V3, OEM clone of MF79U; hardware `GW510U-MB_B`) | `hilink.sh` `zte_metrics_json` plus AT (`+ZEMSCIQ`, `+ZSINR`, `+ZRSSI`, `+CGACT?`), bands `modemband/19d20581` | `reqproc/proc_get` (login needed for versions and levels); radio data over AT, WAN address over ADB |
| 19d2:* with the Tenda API (Tenda MF6) | Tenda Mi-Fi | `hilink.sh` `tenda_metrics_json` | `goform/getModules?modules=deviceInfo,connectStatus,batteryInfo,networkConfig` |
| 19d2:1485 | MF286D, MF289F | `modem/usb/19d21485` | `at+zrssi;+zcellinfo?;+zcainfo?`, `ati`, `AT+GMR` |
| 19d2:1489 | MF286R (ASR) | `modem/usb/19d21489` | `at+zrssi;+zcellinfo?;+zcainfo?`, `AT*MRD_IMEI?`, `AT*ICCID?` |
| 19d2:1432 | MF286, MF286A, MF287+ | `modem/usb/19d21432` | `at+zrssi;+zcellinfo?;+zcainfo?`; in QMI mode the carriers come from `uqmi --get-lte-cphy-ca-info` (`+ZCAINFO` shows one secondary at most) |
| 19d2:1275 | P685M, ZM8630A | `modem/usb/19d21275` | `at+zrssi;+zcellinfo?;+zcainfo?` |
| 19d2:0189 | MF28D, MF290 | `modem/usb/19d20189` | `at+zrssi?;+zcellinfo?` |
| 19d2:0167 | MF821 | `modem/usb/19d20167` (sources `15081001`) | `at+zcellinfo?` |

## ZTE goform API

- Read: `GET /goform/goform_get_cmd_process?isTest=false&multi_data=1&cmd=a,b,c`. Write: `POST /goform/goform_set_cmd_process` with `isTest=false&goformId=...`. Two headers are required, `Referer: http://<addr>/index.html` and `X-Requested-With: XMLHttpRequest`. Without them the firmware answers `{"result":"failure"}` (as seen on MF79U).
- Some firmwares use `reqproc/proc_get` / `reqproc/proc_post` instead. `_zte_paths` probes both for `modem_main_state` and caches the working pair for 30 minutes.
- **Login matters for reads**: without a session the firmware fills only public fields (modem state, network type, operator, signal bars). RSRP/RSRQ/SNR, cell, IMSI, ICCID and the WAN address come back as **empty strings**, not missing (seen on MF79N, firmware `BD_XBKZMF79N`). So "empty levels with a live connection" means "not logged in". `zte_metrics_json` then logs in once and asks again.
- Login: `goformId=LOGIN&password=<base64(pass)>`, and the session is the `stok` cookie (cached 5 min). The password is `web_pass` from the modem section, default `admin`. A failed login backs off for 15 minutes, so the stick does not lock the web login.
- Writes (connect, reboot, network mode) go through `_zte_post_auth`. It tries without a session, and on refusal logs in with a cookie jar and retries. An **empty** answer selects the "login\npassword" login format used by MediaTek Mi-Fi (see [mediatek-mifi.md](mediatek-mifi.md)). Write failures are harmless: connect/disconnect are best effort.
- Every request goes out of the **polled** modem's network card: the ZTE and Tenda helpers take the modem path as an optional last argument and bind curl to that modem's address (see [web-API sticks](web-api-sticks.md#modem-address-and-source-address)). The `stok` token, cookie jar, API-path cache and Tenda `password=` cookie are keyed by modem address plus modem path (`_sk`), so two sticks on the same default address (192.168.0.1) behind different interfaces keep separate logins. An empty path means the active modem, so calls with and without a path share one file.
- The first "API did not answer" is logged once per boot (`/tmp/5gmodem/zteapi_<addr>`). Before this, an API refusal looked like "no metrics", with no trace in the log.
- **Model from the firmware string**: vendor builds do not start with `MF`, for example `BD_XBKZMF79NV1.0.0B02`. The code extracts `MF<digits><letters>` from anywhere in the string and strips a trailing `V` (the version follows right after it), so the result is `MF79N` and not `MF79NV`. `hardware_version` is the fallback.
- Bars (`signalbar`) are a coarse 20% scale, so `sig_percent` over RSRP/RSRQ/SINR wins when those are present. A `lte_rssi` equal to RSRP is a fake RSSI and is dropped (on MediaTek it is `"<RSRP> dBm NN asu"`).
- Registration: `ppp_status=ppp_connected`. Roaming (5) when `rmcc` differs from `hmcc`.
- Network mode: `net_select` is read, `SET_BEARER_PREFERENCE&BearerPreference=<mode>%0A<priority>` is written (`NETWORK_auto`, `Only_GSM`, `Only_WCDMA`, `Only_LTE`; priority from `net_priority`, default `LTE_preferred`).
- APN (`hilink.sh zteapn get|set`, the APN tab of the Modem page for 19d2 web sticks). The stick keeps the APN in its own profiles `APN_configtmp0..19` (`name($)apn($)user($)*99#($)auth($)..($)..($)pdp($)...`); the router interface is plain DHCP, so `network.<iface>.apn` means nothing for it and the regular APN options are hidden. Write = `APN_PROC_EX` `apn_action=save` into the profile named `5gmodem` (reused, else the first empty slot), then `apn_action=set_default`, then `DISCONNECT_NETWORK`/`CONNECT_NETWORK`. Empty APN = `apn_mode=auto` (the stick's own preset table, `apn_auto_config`). The tab shows the operator's APN from `modemswitch.sh apnfor` as a hint; nothing is written automatically (a working link is not changed blindly, as for AT modems). The current APN (`wan_apn`) also goes to the snapshot as `iface_apn`.
- Debug mode: `SET_DEVICE_MODE&debug_enable=1|0`, then a reboot.
- **`nv_*` fallback (ZXIC, Olax MT80)**: `lte_rsrq`, `lte_snr`, `lte_pci` and `lac_code` stay empty or 0. The device's own web UI reads `nv_rsrp` (RSRP = v - 141), `nv_rsrq` ((v - 40) / 2), `nv_sinr` (dB), `nv_pci` and `nv_arfcn`, all readable without login; they are used only when the standard fields are empty. TAC comes from `tac_code` (decimal), MCC/MNC from `mcc`/`mnc` when `rmcc`/`hmcc` are empty. Firmware `MT80SX1.0_..._OLAX_...` gives the model "Olax MT80".
- **Battery over ADB (`zx_battery`)**: when `battery_vol_percent` is empty and the device has an ADB interface (`ff/42`), read `/sys/class/power_supply/battery/voltage_now` (mV) and `nv get mmi_battery_voltage_line` over ADB by the USB serial, and interpolate the same way the screen app `zte_mifi` does (points at 0, 5, ... 100 %). Cached for a minute. While charging the voltage reads high, so the percent is optimistic.
- **GW510-U (19d2:0581) and Demo-Webs clones (19d2:0536)**. Their web API sets **no `stok` cookie**: login answers `{"result":"0"}` and the session is kept per client IP. `_zte_login` stores the marker `-` and re-checks it every minute. Without a login GW510-U hides `wa_inner_version`, `hardware_version` and the levels, while `Demo-Webs` clones still answer unauthenticated `proc_get` reads (`net_select`) and refuse unauthenticated `proc_post` writes with `{"result":"failure"}`. For `-` sessions, `_zte_post_auth` re-authenticates once on `"result":"failure"` only for an explicitly rejected USSD initiation. If the modem reports `ussd_write_flag=99` after accepting the request, we poll again after 3 seconds without resending the code. Without a login on GW510-U `cr_version` stays public and is the firmware fallback. The model comes from the head of `hardware_version` (`GW510U` shown as `GW510-U`).
- On this firmware the web API leaves `network_type`, operator, cell, RSRQ and SINR empty, reports `ppp_disconnected` on a working link, and `wan_ipaddr` is `0.0.0.0` even in `nv`. In debug mode (0581/0536) `zte_metrics_json` fills the gaps from the AT port: `AT+ZEMSCIQ=1` = `1,<act>,<cellid>,<rac>,<tac>,"<plmn>",<pci>,<earfcn>,<band>,<rsrp+141>,<(rsrq+20)*2>,...`; `AT+ZSINR` and `AT+ZRSSI` print integer,tenth pairs (`+ZSINR: 28,5,...` = 28.5 dB; the first pair is used); `AT+CGACT?` with an active context means connected. The WAN address is read over ADB from the `default_wan_name` interface (`wan1`), cached for a minute. The firmware runs only the first command of a `;` chain, so the commands go one per request.
- `sms_capacity_info` answers `{"sms_capacity_info":""}` with `multi_data=1` on GW510-U; `zte_sms_count` repeats the request without the flag.
- `AT+ZLTEBAND=` writes to flash for longer than `sms_tool` waits and the stick answers `+CME ERROR: 8012/8013` while busy, also for a few seconds after `cfun` changes; a command sent then is dropped (a lost `cfun=1` once left the radio off). `setbands` repeats the write until the mask reads back and `cfun=1` until it is accepted.
- No SIM: the web API reports `modem_main_state=modem_sim_undetected` (registration "SIM not inserted"); `sim_absent` in `health.sh` checks that field for web-API modems, so healing waits instead of reconnecting the stick and calling it a carrier restriction. The stick notices a SIM only at power-up.
- Not available on MT80: per-antenna levels (`AT+ZEMSCIQ` carries serving and neighbour cells only), temperatures (`AT+GETPATEMP` and battery temp are raw ADC values without a known scale).

### ZTE SMS (goform)

ZTE has no `/api/sms/*`. The messages are behind goform (`sms_data_total&page=0&data_per_page=100&mem_store=<1 modem|0 SIM>&tags=10`). The differences from Huawei:

1. **Text and number are UCS2 hex** (UTF-16BE). For example `041F04400438043204350442` is the Russian word for "hello". The router has no iconv. `_zte_sms_parse` emits JSON `\uXXXX` escapes directly, because a UCS2 code unit is exactly what follows `\u`. This avoids byte tables and any dependence on the awk locale (busybox awk is C/bytes, desktop awk is not; this tripped before). Emoji surrogate pairs pass as two `\u` escapes, and `JSON.parse`/`jsonfilter` join them. Short Latin text may come as plain text and is passed through.
2. **Numbers are decoded more carefully**: `9000` is both valid hex and a real short number. A number is treated as UCS2 only if every code unit starts with `00`.
3. **Box by `tag`**: 0/1 inbox (read/unread), 2/3 outbox (sent/unsent), 4 draft. The whole list is requested and then split.
4. **Date** is `yy,mm,dd,hh,mm,ss,+tz` in the modem's local time. Send uses `yy;mm;dd;hh;mm;ss;+<quarter hours>` (`_zte_smstime`).

- If the modem memory is empty, the SIM store is read. Firmwares disagree on which store is primary.
- SMS list requests omit `multi_data=1` on both API paths. Olax F90 (USB `19d2:0536`, firmware `F90_P42U17_16`, `reqproc/proc_get`) returns `{"sms_data_total":""}` with that flag, but returns the `messages` array without it, matching its own web UI ([issue #70](https://github.com/fildunsky/luci-app-5gmodem/issues/70)). Other reads, including SMS capacity and batched metrics, retain the flag. Authentication, store selection and SMS writes are unchanged.
- **Messages are not marked read** on display. goform has `SET_MSG_READ`, but marking ahead of time would suppress the Telegram bridge, which only forwards new messages (the same rule as the AT path). Only the user marks a message read.
- `zte_sms_count` returns the Huawei XML shape (`<LocalInbox>`), so `smsbridge.sh` parses one format.
- Send: `SEND_SMS&Number=...&MessageBody=<UCS2 hex>&encode_type=UNICODE` with URL-encoded `sms_time`. `_zte_ucs2hex` uses the same UTF-8 parser as `smspdu.sh`. After posting `SEND_SMS`, `zte_sms_send` polls `sms_cmd=4` (`sms_cmd_status_result`) so asynchronous goform send failures propagate back to callers.
- Web SMS disable / AT fallback (`19d2:0536`, `OLAX_F90_*`): WebUI builds such as Olax F90 (`OLAX_F90_*`) accept `goform` `SEND_SMS` requests over HTTP without transmitting over GSM and default `AT+CNMI?` to `mt=2` (dropping incoming SMS before `SM` storage). When an AT port is present, `hl_web_sms_disabled` probes `sms_cmd_status_info&sms_cmd=1` once for `sms_cmd_status_result` and, when absent, caches web-SMS bypass so `hl_sms_web` falls back to the AT serial port (`cnmi=1` in `catalog.tsv` + `_cnmi_fix` setting `AT+CNMI=3,1,0,1,0` keeps incoming SMS in `SM`).

## Tenda Mi-Fi API

Tenda Mi-Fi devices (for example MF6, ZTE VID) use another API on the same `19d2:*` IDs. `tenda_metrics_json` goes first. If the device is not Tenda (`_tenda_on` caches the detection for 10 min), the ZTE path runs.

- Read: `GET /goform/getModules?modules=<list>`. Write: `POST /goform/setModules?modules=<name>` with a JSON body. `errCode` 0 means OK, 1000 means login required.
- Login: `POST /login/Auth {"userName":"admin","password":"<md5(pass)>"}`, and the session is the `password=` cookie. Without a stored `web_pass` the card shows `web_auth: fail` and asks for the password (key button on the Network page).
- Metrics from `deviceInfo` (mobileNetwork, RSRP, SINR, RSSI, signalStrength, networkFrequencyBand, IMEI/IMSI/ICCID, softwareVersion, profileName, wanIp, productName), `connectStatus.status`, `batteryInfo` (battery, isCharge), and `networkConfig.networkInfo.connectTime`.
- SMS: `smsList` is converted to the ZTE message shape (`_tenda_sms_conv`) and parsed by `_zte_sms_parse`. Send is `sendSms` (UCS2 hex, `UNICODE` or `GSM7_default`), mark read is `viewSms`, delete is `delSmsList`. Reboot is `deviceAction {"action":"0"}`.

## ZTE AT profiles

- `case` instead of `[[ == *...* ]]` (busybox ash expands `[[ ]]` patterns against files in the current directory, see [huawei-hilink.md](huawei-hilink.md#at-profiles-12d11506--155e--156c)).
- MF286R (19d2:1489, ASR chipset) needs the vendor identification commands `AT*MRD_IMEI?` and `AT*ICCID?`. The `MF286RA` firmware variant is detected from `AT+GMR`.
