# luci-app-5gmodem

*[Русский](README.ru.md) · [English](README.md) · [简体中文](README.zh-CN.md) · [Tiếng Việt](README.vi.md) · [Bahasa Indonesia](README.id.md) · [繁體中文](README.zh-TW.md)*

OpenWrt、Linux、Windows でモデムを管理するアプリです。

<img width="1960" height="1474" alt="Screenshot From 2026-07-30 07-02-39" src="https://github.com/user-attachments/assets/1adb9ca6-8f38-445c-8cb8-2a0f6b8005c9" />

## OpenWrt へのインストール

SSH でルーターに接続します。標準の OpenWrt 25.12 (APK) または 24.10 (OPKG) では、使いたい版のコマンドを 1 つ実行します。PhotonicatWrt では [Photonicat 2 の手順](#photonicat-2--photonicatwrt-26100-apk)をご覧ください。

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

署名付きリポジトリを追加すると、5gmodem の設定またはパッケージマネージャーから更新できます。

Full には ModemManager と QMI/MBIM パッケージが含まれます。Lite はストレージの少ない機器向けで、測定値の取得、SMS、周波数帯の選択に AT ポートを使います。接続に Full のパッケージが必要な場合は Full をお使いください。

[手動インストール、削除、再インストール](docs/installation.md)

> **自作のサービスからアプリのデータを取り出したい場合は?** スマートホーム、外部ディスプレイ、他人のダッシュボード、手書きのスクリプト — すべて 1 か所にまとまっています: [テレメトリ: メトリクスの取得方法](docs/telemetry.md)。フィールド形式、利用側との取り決め、そして 4 つの配信方法（ファイル、SSH、MQTT、HTTP）を説明しています。

## モデムが動かない、または未対応の場合

診断レポートを送ってください。新しいモデムの追加や不具合の修正はこれをもとに行います。

1. LuCI で **モデム → 5G モデム → モデム** を開き、**診断レポート** の **ログを収集** を押します。ファイルがパソコンにダウンロードされます。ページが開かない場合は、SSH で次を実行し、ルーターからファイルを取り出してください:
   ```sh
   /usr/share/5gmodem/collect.sh run > /tmp/5gmodem-diag.txt
   ```
2. [issue を作成](../../issues/new)し、モデムの型番と症状を書いてファイルを添付してください。

公開前にレポートを確認し、IMEI、IMSI、ICCID、電話番号などの個人情報を削除してください。

## 機能

- **モデムインターフェースの簡単作成**ボタン（モデム設定）— モデム用の `network` インターフェースを自動で設定します。
- **デュアルモデム対応と上流回線の切り替え**
- **デュアル SIM と eSIM の切り替え** — Fibocom FM350-GL（AT）および Foxconn T99W175 / Thales MV31-W（MBIM）で動作を確認済みです。[lpac-build のリリース](https://github.com/fildunsky/lpac-build/releases/latest)から、お使いのプラットフォーム向けのパッチ済み `lpac` をインストールしてください（後述の [eSIM / lpac](#esim--lpac) を参照）。
- **ネットワーク** — 詳細な信号レベル、事業者、キャリアアグリゲーションを含む通信方式（例: `4G+ | B1 + B40 / B7 / B3`）、インターフェースの IPv4/IPv6、接続統計、モデム温度（モデムが報告する場合）。
- **バンドとモードの管理** — ネットワークモード（自動 / 2G / 3G / 4G / 4G+5G / 5G）の選択と、LTE/NR の個別バンドの切り替え。
- **TTL 修正** — モデムインターフェース上で、受信/送信の IPv4 TTL と IPv6 ホップリミットを強制します（`fw4` への `nftables` インクルード経由）。
- **基地局マップ** — Cell ID がボタンになっており、[4cells.ru](https://4cells.ru) で基地局を開きます。
- **モデムの再起動** — ワンクリックで無線のソフト再起動 `AT+CFUN=4,1` とモデムのリセット `AT+CFUN=1,1` を実行します。
- **SMS 受信箱 / 送信**、**USSD**、**AT** の各タブ。それぞれにタブ単位の折りたたみ設定パネルがあります。受信 SMS のメール転送や LED・通知にも任意で対応します。
- **Telegram ボット** — すべてのモデムの受信 SMS がチャットに届き、チャットから `/sms`、`/status`、`/modem` が使えます。
- **隣接セル** — キャリアアグリゲーションの下に表示される表で、在圏セルとその隣接セルを PCI、チャネル、レベルとともに示します（Fibocom FM350-GL、QMI モデム）。
- **APN データベース更新ボタン** — アプリを再インストールせずに、世界の事業者データベース（GNOME MBPI + AOSP）を更新します。
- **ポートの自動検出** — AT ポートとネットワークインターフェースを自動で検出します。手動設定も可能です。
- **AT ポートを持たない USB スティック**（Huawei HiLink とその仲間）にも対応しています。詳しくは後述します。
- **スマートホーム向けテレメトリ** — `/tmp/5gmodem/tele.json` にフラットな JSON（信号、事業者、モード、アグリゲーション、速度、SMS 件数）を出力し、Home Assistant の自動検出に対応した MQTT 配信も任意で行えます。[docs/telemetry.md](docs/telemetry.md) を参照してください。
- **`5gtop`** — ブラウザではなく SSH で作業しているとき向けの、同じデータを表示するターミナルダッシュボード。

## 対応モデムの例

利用できる機能はファームウェアと接続方式によって異なります。AT ポートのない HiLink USB モデムにも対応しています。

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

## Debian 向け OpenStick API

[OpenWrt ルーターを Debian スティックに接続する方法](desktop/linux/README.md#serve-an-openwrt-router-from-debian)を紹介します。スティックでは 5gmodem Web を実行し、ModemManager でモデムを 1 台管理します。Linux プレビュー版はソースコードで提供しています。

## 5gtop

ブラウザではなく SSH で作業しているとき向けのターミナルダッシュボードです。Web ページと同じデータ、同じバックエンドを使うので、モデムへのポーリングが増えることはありません。

```sh
5gtop        # 英語
5gtop ru     # ロシア語
```

<img width="1656" height="1226" alt="Screenshot From 2026-07-19 23-36-52" src="https://github.com/user-attachments/assets/9fa44f0c-7eb9-4ca3-a2a3-9de962e94ee7" />

<img width="1658" height="640" alt="Screenshot From 2026-07-19 23-37-41" src="https://github.com/user-attachments/assets/f7cb2f47-384c-4767-accd-c87ad61e1dc1"/>

## eSIM / lpac

eSIM タブ（プロファイルのダウンロード / 有効化 / 無効化 / 削除、通知）には [`lpac`](https://github.com/estkme-group/lpac) が必要です。OpenWrt 25.12 公式の `lpac`（2.3.0）は stdio バックエンドが壊れているため、**パッチ済みのビルド** — [`fildunsky/lpac-build`](https://github.com/fildunsky/lpac-build) — を提供しています。ネイティブ AT ドライバーの堅牢化 PR、素の CCHO 対応、OpenWrt 向けのローダー修正が入っています。これはすべての APDU バックエンド（AT、QMI、uqmi、MBIM）を含む汎用ビルドなので、アプリがモデムごとに適切な転送方式を選びます。**Fibocom FM350-GL** には AT を、**Foxconn T99W175 / Thales MV31-W** のような Qualcomm SDX55 モジュールには MBIM/QMI を使います。

[lpac-build の最新リリース](https://github.com/fildunsky/lpac-build/releases/latest)から、**お使いのプラットフォーム**の `.apk` をダウンロードしてください。

| ファイル | アーキテクチャ | 代表的な機器 |
|------|------|-----------------|
| `lpac-25.12.5-mediatek-filogic.apk` | aarch64_cortex-a53 | WH3000 や USB 付きの新しい WiFi6 ルーター |
| `lpac-25.12.5-rockchip-armv8.apk` | aarch64 | NanoPi R2S/R4S/R5S |
| `lpac-25.12.5-bcm27xx-bcm2711.apk` | aarch64_cortex-a72 | Raspberry Pi 4 |
| `lpac-25.12.5-armsr-armv8.apk` | aarch64_generic | 仮想マシン / コンテナ / 一般的な ARM64 |
| `lpac-25.12.5-armsr-armv7.apk` | arm | 一般的な ARM32 |
| `lpac-25.12.5-ramips-mt7621.apk` | mipsel_24kc | Xiaomi / GL.iNet / Netgear |
| `lpac-25.12.5-ath79-generic.apk` | mips_24kc | USB 付きの古い MIPS ルーター |
| `lpac-25.12.5-x86-64.apk` | x86_64 | ミニ PC / 仮想マシンのルーター |

lpac の単体パッケージをインストールする前に、配布元の手順で検証してください。

## 権限

このアプリは **root** として動作し、その機能を ACL グループ `luci-app-5gmodem`（`/usr/share/rpcd/acl.d/`）を通じて公開します。このグループは **root 相当**であり、完全な管理者以外の誰かに与える前に、その点を理解しておく必要があります。

- モデムに**任意の AT コマンド**を送れます（`atcmd.sh` 経由 — AT コンソールには設計上それが必要です）。`sms_tool` のバイナリ自体はもう ACL に含まれていません。これを通すと、ブラウザから `send` や `delete all` を実行したり、他の `/dev/*` に触れたりできてしまい、引数を検査する術がなかったためです。
- `5gmodem` の設定を読み取ると、SMS 転送用の SMTP パスワードが設定されている場合はそれが見えてしまいます（OpenWrt は Wi-Fi のキーと同様に、パスワードを `/etc/config` に平文で保存します）。

## クレジット

[Rafał Wabik (IceG)](https://github.com/4IceG) と [Cezary Jackiewicz](https://github.com/obsy) の成果をもとにしています。信号バーの計算は [koshev-msk](https://github.com/koshev-msk) を参考にしました。ライセンスは **GPL-3.0** です。
