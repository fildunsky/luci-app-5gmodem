# luci-app-5gmodem

*[Русский](README.ru.md) · [English](README.md) · [简体中文](README.zh-CN.md) · [日本語](README.ja.md) · [Tiếng Việt](README.vi.md) · [Bahasa Indonesia](README.id.md)*

在 OpenWrt、Linux 和 Windows 上管理數據機。

<img width="1960" height="1474" alt="Screenshot From 2026-07-30 07-02-39" src="https://github.com/user-attachments/assets/1adb9ca6-8f38-445c-8cb8-2a0f6b8005c9" />

## 在 OpenWrt 上安裝

透過 SSH 連線路由器。在標準 OpenWrt 25.12 (APK) 或 24.10 (OPKG) 上，根據所需版本執行一條命令。使用 PhotonicatWrt 時請參閱 [Photonicat 2 安裝說明](#photonicat-2--photonicatwrt-26100-apk)。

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

啟用簽名軟體源後，可從 5gmodem 設定或軟體包管理器更新。

Full 包含 ModemManager 和 QMI/MBIM 軟體包。Lite 適合儲存空間較小的裝置，透過 AT 埠讀取指標、收發簡訊和選擇頻段。如果撥號需要 Full 中的軟體包，請保留 Full。

[手動安裝、解除安裝和重新安裝](docs/installation.md)

> **要用自己的服務從本應用取資料？** 智慧家居、外接顯示屏、第三方儀表盤、自寫指令碼，
> 全部集中在一處說明：[遙測：如何獲取指標](docs/telemetry.md)。
> 其中有欄位格式、使用方須遵守的規則，以及四種取數方式——檔案、SSH、MQTT、HTTP。

## 數據機不工作或不受支援？

請傳送診斷報告：我們靠它新增新的數據機並修復錯誤。

1. 在 LuCI 中開啟 **數據機 → 5G 數據機 → 數據機**，找到 **診斷報告**，點選 **收集日誌**，檔案會下載到電腦。如果頁面打不開，請透過 SSH 執行以下命令，再從路由器取回檔案：
   ```sh
   /usr/share/5gmodem/collect.sh run > /tmp/5gmodem-diag.txt
   ```
2. [建立 issue](../../issues/new)，寫明數據機型號和問題現象，並附上該檔案。

釋出前請檢查報告，刪除 IMEI、IMSI、ICCID、電話號碼等個人資訊。

## 功能

- **一鍵建立數據機介面**（數據機設定）——自動配置 `network` 介面。
- **雙數據機模式與上行切換**
- **雙 SIM 與 eSIM 切換**——已在 Fibocom FM350-GL（AT）和 Foxconn T99W175 / Thales MV31-W（MBIM）上驗證。請從 [lpac-build 釋出頁](https://github.com/fildunsky/lpac-build/releases/latest) 安裝適合你平臺的補丁版 `lpac`（見下方 [eSIM / lpac](#esim--lpac) 一節）！
- **網路頁面**——詳細訊號強度、運營商、含載波聚合的網路制式（如 `4G+ | B1 + B40 / B7 / B3`）、介面 IPv4/IPv6、連線統計和數據機溫度（若模組上報）。
- **頻段與制式管理**——選擇網路制式（自動 / 2G / 3G / 4G / 4G+5G / 5G），單獨開關 LTE/NR 頻段。
- **TTL 修正**——在數據機介面上強制設定進出方向的 IPv4 TTL 和 IPv6 hop-limit（透過 `fw4` 的 `nftables` include 實現）。
- **基站地圖**——Cell ID 是一個按鈕，點選在 [4cells.ru](https://4cells.ru) 上開啟對應基站。
- **重啟數據機**——一鍵軟重啟射頻 `AT+CFUN=4,1` 與整機復位 `AT+CFUN=1,1`。
- **簡訊收件箱 / 傳送**、**USSD** 和 **AT** 標籤頁，每頁帶可摺疊的獨立設定面板。支援來信郵件轉發和 LED/通知。
- **Telegram 機器人**——所有數據機的來信簡訊都會推送到聊天，聊天中可用 `/sms`、`/status`、`/modem` 命令。
- **鄰區列表**——載波聚合下方的表格：服務小區與鄰區的 PCI、頻點和電平（Fibocom FM350-GL、QMI 數據機）。
- **APN 資料庫更新按鈕**——無需重灌應用即可重新整理全球運營商資料庫（GNOME MBPI + AOSP）。
- **埠自動檢測**——自動識別 AT 埠和網路介面；也可手動指定。
- 支援**沒有 AT 埠的 USB 上網絡卡**（華為 HiLink 及同類）——見下文。
- **智慧家居遙測**——`/tmp/5gmodem/tele.json` 中的扁平 JSON（訊號、運營商、制式、載波聚合、速率、未讀簡訊數），可選 MQTT 釋出並支援 Home Assistant 自動發現；見 [docs/telemetry.md](docs/telemetry.md)。
- **`5gtop`**——終端儀表盤，SSH 下無瀏覽器時使用，資料與網頁一致。

## 部分支援的數據機

可用功能取決於韌體和連線模式。也支援沒有 AT 埠的 HiLink USB 數據機。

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

## 適用於 Debian 的 OpenStick API

[將 OpenWrt 路由器連線到 Debian 上網棒](desktop/linux/README.md#serve-an-openwrt-router-from-debian)。上網棒需執行 5gmodem Web，並由 ModemManager 管理一個數據機。Linux 預覽版以原始碼形式提供。

## 5gtop

終端儀表盤，適合 SSH 而非瀏覽器的場景。資料與網頁相同、後端相同——不會額外輪詢數據機。

```sh
5gtop        # 英文
5gtop ru     # 俄文
```

<img width="1656" height="1226" alt="截圖" src="https://github.com/user-attachments/assets/9fa44f0c-7eb9-4ca3-a2a3-9de962e94ee7" />

<img width="1658" height="640" alt="截圖" src="https://github.com/user-attachments/assets/f7cb2f47-384c-4767-accd-c87ad61e1dc1"/>

## eSIM / lpac

eSIM 標籤頁（下載 / 啟用 / 停用 / 刪除配置檔案、通知）需要 [`lpac`](https://github.com/estkme-group/lpac)。OpenWrt 25.12 官方源的 `lpac`（2.3.0）stdio 後端有缺陷，所以我們提供**補丁版構建** —— [`fildunsky/lpac-build`](https://github.com/fildunsky/lpac-build)：包含原生 AT 驅動健壯性補丁、bare-CCHO 支援和針對 OpenWrt 的載入器修復。它是通用構建，攜帶全部 APDU 後端（AT、QMI、uqmi、MBIM），應用會按數據機自動選擇傳輸：**Fibocom FM350-GL** 走 AT，**Foxconn T99W175 / Thales MV31-W** 等高通 SDX55 模組走 MBIM/QMI。

從[最新 lpac-build 釋出頁](https://github.com/fildunsky/lpac-build/releases/latest)下載**你的平臺**對應的 `.apk`：

| 檔案 | 架構 | 典型裝置 |
|------|------|----------|
| `lpac-25.12.5-mediatek-filogic.apk` | aarch64_cortex-a53 | WH3000 及帶 USB 的新款 WiFi6 路由器 |
| `lpac-25.12.5-rockchip-armv8.apk` | aarch64 | NanoPi R2S/R4S/R5S |
| `lpac-25.12.5-bcm27xx-bcm2711.apk` | aarch64_cortex-a72 | Raspberry Pi 4 |
| `lpac-25.12.5-armsr-armv8.apk` | aarch64_generic | 虛擬機器 / 容器 / 通用 ARM64 |
| `lpac-25.12.5-armsr-armv7.apk` | arm | 通用 ARM32 |
| `lpac-25.12.5-ramips-mt7621.apk` | mipsel_24kc | 小米 / GL.iNet / Netgear |
| `lpac-25.12.5-ath79-generic.apk` | mips_24kc | 帶 USB 的老款 MIPS 路由器 |
| `lpac-25.12.5-x86-64.apk` | x86_64 | 迷你主機 / 虛擬機器路由器 |

安裝獨立的 lpac 軟體包前，請按釋出者的說明驗證該軟體包。

## 許可權

應用以 **root** 身份執行，能力透過 ACL 組 `luci-app-5gmodem`（`/usr/share/rpcd/acl.d/`）暴露。該組**等同於 root 許可權**，在授予完整管理員以外的任何人之前請注意：

- 它允許向數據機傳送**任意 AT 命令**（經 `atcmd.sh` —— AT 控制檯的設計需要）。`sms_tool` 二進位制本身已不在 ACL 中：否則瀏覽器還能執行 `send`、`delete all` 並訪問任意 `/dev/*`，且無法校驗引數；
- 讀取 `5gmodem` 配置會暴露簡訊轉發的 SMTP 密碼（若已設定）——OpenWrt 將密碼以明文儲存在 `/etc/config`，與 Wi-Fi 金鑰的處理方式相同。

## 致謝

基於 [Rafał Wabik (IceG)](https://github.com/4IceG) 和 [Cezary Jackiewicz](https://github.com/obsy) 的工作。訊號強度演算法改編自 [koshev-msk](https://github.com/koshev-msk)。許可證：**GPL-3.0**。
