# luci-app-5gmodem

*[Русский](README.ru.md) · [English](README.md) · [日本語](README.ja.md) · [Tiếng Việt](README.vi.md) · [Bahasa Indonesia](README.id.md) · [繁體中文](README.zh-TW.md)*

在 OpenWrt、Linux 和 Windows 上管理调制解调器。

<img width="1960" height="1474" alt="Screenshot From 2026-07-30 07-02-39" src="https://github.com/user-attachments/assets/1adb9ca6-8f38-445c-8cb8-2a0f6b8005c9" />

## 在 OpenWrt 上安装

通过 SSH 连接路由器。在标准 OpenWrt 25.12 (APK) 或 24.10 (OPKG) 上，根据所需版本运行一条命令。使用 PhotonicatWrt 时请参阅 [Photonicat 2 安装说明](#photonicat-2--photonicatwrt-26100-apk)。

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

启用签名软件源后，可从 5gmodem 设置或软件包管理器更新。

Full 包含 ModemManager 和 QMI/MBIM 软件包。Lite 适合存储空间较小的设备，通过 AT 端口读取指标、收发短信和选择频段。如果拨号需要 Full 中的软件包，请保留 Full。

[手动安装、卸载和重新安装](docs/installation.md)

> **要用自己的服务从本应用取数据？** 智能家居、外接显示屏、第三方仪表盘、自写脚本，
> 全部集中在一处说明：[遥测：如何获取指标](docs/telemetry.md)。
> 其中有字段格式、使用方须遵守的规则，以及四种取数方式——文件、SSH、MQTT、HTTP。

## 调制解调器不工作或不受支持？

请发送诊断报告：我们靠它添加新的调制解调器并修复错误。

1. 在 LuCI 中打开 **调制解调器 → 5G 调制解调器 → 调制解调器**，找到 **诊断报告**，点击 **收集日志**，文件会下载到电脑。如果页面打不开，请通过 SSH 执行以下命令，再从路由器取回文件：
   ```sh
   /usr/share/5gmodem/collect.sh run > /tmp/5gmodem-diag.txt
   ```
2. [创建 issue](../../issues/new)，写明调制解调器型号和问题现象，并附上该文件。

发布前请检查报告，删除 IMEI、IMSI、ICCID、电话号码等个人信息。

## 功能

- **一键创建调制解调器接口**（调制解调器设置）——自动配置 `network` 接口。
- **双调制解调器模式与上行切换**
- **双 SIM 与 eSIM 切换**——已在 Fibocom FM350-GL（AT）和 Foxconn T99W175 / Thales MV31-W（MBIM）上验证。请从 [lpac-build 发布页](https://github.com/fildunsky/lpac-build/releases/latest) 安装适合你平台的补丁版 `lpac`（见下方 [eSIM / lpac](#esim--lpac) 一节）！
- **网络页面**——详细信号强度、运营商、含载波聚合的网络制式（如 `4G+ | B1 + B40 / B7 / B3`）、接口 IPv4/IPv6、连接统计和调制解调器温度（若模块上报）。
- **频段与制式管理**——选择网络制式（自动 / 2G / 3G / 4G / 4G+5G / 5G），单独开关 LTE/NR 频段。
- **TTL 修正**——在调制解调器接口上强制设置进出方向的 IPv4 TTL 和 IPv6 hop-limit（通过 `fw4` 的 `nftables` include 实现）。
- **基站地图**——Cell ID 是一个按钮，点击在 [4cells.ru](https://4cells.ru) 上打开对应基站。
- **重启调制解调器**——一键软重启射频 `AT+CFUN=4,1` 与整机复位 `AT+CFUN=1,1`。
- **短信收件箱 / 发送**、**USSD** 和 **AT** 标签页，每页带可折叠的独立设置面板。支持来信邮件转发和 LED/通知。
- **Telegram 机器人**——所有调制解调器的来信短信都会推送到聊天，聊天中可用 `/sms`、`/status`、`/modem` 命令。
- **邻区列表**——载波聚合下方的表格：服务小区与邻区的 PCI、频点和电平（Fibocom FM350-GL、QMI 调制解调器）。
- **APN 数据库更新按钮**——无需重装应用即可刷新全球运营商数据库（GNOME MBPI + AOSP）。
- **端口自动检测**——自动识别 AT 端口和网络接口；也可手动指定。
- 支持**没有 AT 端口的 USB 上网卡**（华为 HiLink 及同类）——见下文。
- **智能家居遥测**——`/tmp/5gmodem/tele.json` 中的扁平 JSON（信号、运营商、制式、载波聚合、速率、未读短信数），可选 MQTT 发布并支持 Home Assistant 自动发现；见 [docs/telemetry.md](docs/telemetry.md)。
- **`5gtop`**——终端仪表盘，SSH 下无浏览器时使用，数据与网页一致。

## 部分支持的调制解调器

可用功能取决于固件和连接模式。也支持没有 AT 端口的 HiLink USB 调制解调器。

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

## 适用于 Debian 的 OpenStick API

[将 OpenWrt 路由器连接到 Debian 上网棒](desktop/linux/README.md#serve-an-openwrt-router-from-debian)。上网棒需运行 5gmodem Web，并由 ModemManager 管理一个调制解调器。Linux 预览版以源代码形式提供。

## 5gtop

终端仪表盘，适合 SSH 而非浏览器的场景。数据与网页相同、后端相同——不会额外轮询调制解调器。

```sh
5gtop        # 英文
5gtop ru     # 俄文
```

<img width="1656" height="1226" alt="截图" src="https://github.com/user-attachments/assets/9fa44f0c-7eb9-4ca3-a2a3-9de962e94ee7" />

<img width="1658" height="640" alt="截图" src="https://github.com/user-attachments/assets/f7cb2f47-384c-4767-accd-c87ad61e1dc1"/>

## eSIM / lpac

eSIM 标签页（下载 / 启用 / 停用 / 删除配置文件、通知）需要 [`lpac`](https://github.com/estkme-group/lpac)。OpenWrt 25.12 官方源的 `lpac`（2.3.0）stdio 后端有缺陷，所以我们提供**补丁版构建** —— [`fildunsky/lpac-build`](https://github.com/fildunsky/lpac-build)：包含原生 AT 驱动健壮性补丁、bare-CCHO 支持和针对 OpenWrt 的加载器修复。它是通用构建，携带全部 APDU 后端（AT、QMI、uqmi、MBIM），应用会按调制解调器自动选择传输：**Fibocom FM350-GL** 走 AT，**Foxconn T99W175 / Thales MV31-W** 等高通 SDX55 模块走 MBIM/QMI。

从[最新 lpac-build 发布页](https://github.com/fildunsky/lpac-build/releases/latest)下载**你的平台**对应的 `.apk`：

| 文件 | 架构 | 典型设备 |
|------|------|----------|
| `lpac-25.12.5-mediatek-filogic.apk` | aarch64_cortex-a53 | WH3000 及带 USB 的新款 WiFi6 路由器 |
| `lpac-25.12.5-rockchip-armv8.apk` | aarch64 | NanoPi R2S/R4S/R5S |
| `lpac-25.12.5-bcm27xx-bcm2711.apk` | aarch64_cortex-a72 | Raspberry Pi 4 |
| `lpac-25.12.5-armsr-armv8.apk` | aarch64_generic | 虚拟机 / 容器 / 通用 ARM64 |
| `lpac-25.12.5-armsr-armv7.apk` | arm | 通用 ARM32 |
| `lpac-25.12.5-ramips-mt7621.apk` | mipsel_24kc | 小米 / GL.iNet / Netgear |
| `lpac-25.12.5-ath79-generic.apk` | mips_24kc | 带 USB 的老款 MIPS 路由器 |
| `lpac-25.12.5-x86-64.apk` | x86_64 | 迷你主机 / 虚拟机路由器 |

安装独立的 lpac 软件包前，请按发布者的说明验证该软件包。

## 权限

应用以 **root** 身份运行，能力通过 ACL 组 `luci-app-5gmodem`（`/usr/share/rpcd/acl.d/`）暴露。该组**等同于 root 权限**，在授予完整管理员以外的任何人之前请注意：

- 它允许向调制解调器发送**任意 AT 命令**（经 `atcmd.sh` —— AT 控制台的设计需要）。`sms_tool` 二进制本身已不在 ACL 中：否则浏览器还能执行 `send`、`delete all` 并访问任意 `/dev/*`，且无法校验参数；
- 读取 `5gmodem` 配置会暴露短信转发的 SMTP 密码（若已设置）——OpenWrt 将密码以明文保存在 `/etc/config`，与 Wi-Fi 密钥的处理方式相同。

## 致谢

基于 [Rafał Wabik (IceG)](https://github.com/4IceG) 和 [Cezary Jackiewicz](https://github.com/obsy) 的工作。信号强度算法改编自 [koshev-msk](https://github.com/koshev-msk)。许可证：**GPL-3.0**。
