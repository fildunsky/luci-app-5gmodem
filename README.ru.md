# luci-app-5gmodem

*[English](README.md) · [简体中文](README.zh-CN.md) · [日本語](README.ja.md) · [Tiếng Việt](README.vi.md) · [Bahasa Indonesia](README.id.md) · [繁體中文](README.zh-TW.md)*

Приложение для работы с модемами в OpenWrt, Linux и Windows.

<img width="1960" height="1474" alt="Screenshot From 2026-07-30 07-02-39" src="https://github.com/user-attachments/assets/1adb9ca6-8f38-445c-8cb8-2a0f6b8005c9" />

## Установка на OpenWrt

Подключитесь к роутеру по SSH. На стандартной OpenWrt 25.12 (APK) или 24.10 (OPKG) выполните одну команду для нужной версии. Для PhotonicatWrt перейдите к [инструкции для Photonicat 2](#photonicat-2--photonicatwrt-26100-apk).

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

После подключения подписанного репозитория обновляйте приложение из настроек 5gmodem или через менеджер пакетов.

Full включает ModemManager и пакеты QMI/MBIM. Lite подходит для устройств с малым объёмом памяти и использует AT-порт для метрик, SMS и управления диапазонами. Если дозвон зависит от пакетов Full, сохраняйте эту редакцию.

[Ручная установка, удаление и повторная установка](docs/installation.ru.md)

> **Забираете данные из приложения своим сервисом?** Умный дом, внешний
> дисплей, чужой дашборд, самописный скрипт — всё это описано в одном месте:
> [Телеметрия: как забирать метрики](docs/telemetry.md).

## Модем не работает или его нет в программе?

Пришлите диагностический отчёт: по нему добавляются новые модемы и исправляются ошибки.

1. В LuCI откройте **Модем → 5G модем → Модем**, найдите **Диагностический отчёт** и нажмите **Собрать логи** — файл скачается на компьютер. Если страница не открывается, выполните по SSH и заберите файл с роутера:
   ```sh
   /usr/share/5gmodem/collect.sh run > /tmp/5gmodem-diag.txt
   ```
2. [Создайте issue](../../issues/new), укажите модель модема, опишите проблему и приложите проверенный файл.

Перед публикацией проверьте отчёт и удалите личные данные, включая IMEI, IMSI, ICCID и номера телефонов.

## Возможности

- **Кнопка «Создать интерфейс модема»** (Настройки модема) — интерфейс `network` для модема настраивается автоматически.
- **Режим двух модемов и переключение аплинка**
- **Две SIM и переключение eSIM** — проверено на Fibocom FM350-GL (AT) и Foxconn T99W175 / Thales MV31-W (MBIM). Поставьте мой патченый `lpac` для своей платформы из [релизов lpac-build](https://github.com/fildunsky/lpac-build/releases/latest) (см. раздел [eSIM / lpac](#esim--lpac) ниже).
- **Сеть** — подробный уровень сигнала, оператор, технология с агрегацией несущих (например `4G+ | B1 + B40 / B7 / B3`), IPv4/IPv6 интерфейса, статистика соединения и температура модема (если модем её отдаёт).
- **Управление диапазонами и режимом** — выбор режима сети (Авто / 2G / 3G / 4G / 4G+5G / 5G) и включение отдельных диапазонов LTE/NR.
- **Фиксация TTL** — принудительный TTL для входящего и исходящего IPv4 и hop-limit для IPv6 на интерфейсе модема (через включаемый файл `nftables` в `fw4`).
- **Карта сот** — Cell ID сделан кнопкой: открывает вышку на [4cells.ru](https://4cells.ru).
- **Перезапуск модема** — в одно нажатие: мягкий перезапуск радио `AT+CFUN=4,1` и сброс модема `AT+CFUN=1,1`.
- Вкладки **SMS (входящие и отправка)**, **USSD** и **AT**, у каждой — сворачиваемая панель своих настроек. По желанию — пересылка входящих SMS на e-mail и индикация светодиодами.
- **Telegram-бот** — входящие SMS приходят в чат со всех модемов сразу, из чата работают `/sms`, `/status` и `/modem`.
- **Соседние соты** — таблица под агрегацией несущих: обслуживающая и соседние с PCI, каналом и уровнями (Fibocom FM350-GL, модемы с QMI).
- **База APN обновляется кнопкой** — мировая база операторов (GNOME MBPI + AOSP) без переустановки приложения.
- **Автоопределение портов** — AT-порт и сетевой интерфейс определяются сами; можно задать вручную.
- **USB-свистки без AT-портов** (Huawei HiLink и родственники) тоже поддерживаются — см. ниже.
- **Телеметрия для умного дома** — плоский JSON в `/tmp/5gmodem/tele.json` (сигнал, оператор, режим, агрегация, скорости, SMS) плюс опциональная публикация в MQTT с автообнаружением Home Assistant; см. [docs/telemetry.md](docs/telemetry.md).
- **`5gtop`** — те же данные в терминале, когда вы в SSH, а не в браузере.

## Некоторые поддерживаемые модемы

Возможности зависят от прошивки и режима подключения. Поддерживаются также USB-модемы HiLink без AT-портов.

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

## API OpenStick для Debian

[Как подключить к роутеру с OpenWrt стик на Debian](desktop/linux/README.md#serve-an-openwrt-router-from-debian) с одним модемом под управлением ModemManager. Для этого понадобится 5gmodem Web из исходников Linux-версии.

## 5gtop

Панель в терминале — на случай, когда вы в SSH, а не в браузере. Те же данные,
что и на веб-страницах, и тот же бэкенд: модем не опрашивается лишний раз.

```sh
5gtop        # английский
5gtop ru     # русский
```

<img width="1656" height="1226" alt="Screenshot From 2026-07-19 23-36-52" src="https://github.com/user-attachments/assets/9fa44f0c-7eb9-4ca3-a2a3-9de962e94ee7" />

<img width="1658" height="640" alt="Screenshot From 2026-07-19 23-37-41" src="https://github.com/user-attachments/assets/f7cb2f47-384c-4767-accd-c87ad61e1dc1"/>

## eSIM / lpac

Вкладка eSIM (загрузка, включение, выключение и удаление профилей, уведомления)
требует [`lpac`](https://github.com/estkme-group/lpac). У официального `lpac`
(2.3.0) из OpenWrt 25.12 сломан бэкенд stdio, поэтому мы поставляем **патченую
сборку** — [`fildunsky/lpac-build`](https://github.com/fildunsky/lpac-build) — с
доработками устойчивости нативного AT-драйвера, поддержкой bare-CCHO и
исправлением загрузчика плагинов для OpenWrt. Это универсальная сборка со всеми
APDU-бэкендами (AT, QMI, uqmi, MBIM), поэтому приложение выбирает подходящий
транспорт для каждого модема: AT для **Fibocom FM350-GL**, MBIM/QMI для модулей
на Qualcomm SDX55 вроде **Foxconn T99W175 / Thales MV31-W**.

Скачайте `.apk` **для своей платформы** из
[последнего релиза lpac-build](https://github.com/fildunsky/lpac-build/releases/latest):

| Файл | Архитектура | Типичные устройства |
|------|-------------|---------------------|
| `lpac-25.12.5-mediatek-filogic.apk` | aarch64_cortex-a53 | WH3000 и новые роутеры WiFi6 с USB |
| `lpac-25.12.5-rockchip-armv8.apk` | aarch64 | NanoPi R2S/R4S/R5S |
| `lpac-25.12.5-bcm27xx-bcm2711.apk` | aarch64_cortex-a72 | Raspberry Pi 4 |
| `lpac-25.12.5-armsr-armv8.apk` | aarch64_generic | виртуалки, контейнеры, обычный ARM64 |
| `lpac-25.12.5-armsr-armv7.apk` | arm | обычный ARM32 |
| `lpac-25.12.5-ramips-mt7621.apk` | mipsel_24kc | Xiaomi / GL.iNet / Netgear |
| `lpac-25.12.5-ath79-generic.apk` | mips_24kc | старые MIPS-роутеры с USB |
| `lpac-25.12.5-x86-64.apk` | x86_64 | мини-ПК и роутеры-виртуалки |

Перед установкой отдельной сборки lpac проверьте её по инструкции поставщика пакета.

## Права доступа

Приложение работает от **root** и раздаёт свои возможности через ACL-группу
`luci-app-5gmodem` (`/usr/share/rpcd/acl.d/`). Эта группа **равносильна root**, и это стоит понимать до того, как выдать её кому-то, кроме полного администратора:

- в ней разрешено посылать модему **любую AT-команду** (через `atcmd.sh` —
  консоли AT это нужно по назначению), включая смену настроек модема и запись в
  его память. Сам бинарь `sms_tool` из ACL убран: через него уходили и `send`, и
  `delete all`, и обращения к чужим `/dev/*`, а проверить это было нечем;
- чтение конфига `5gmodem` открывает пароль SMTP для пересылки SMS, если он
  задан (в OpenWrt пароли в `/etc/config` лежат открытым текстом — так же живёт
  и ключ Wi-Fi).

## Благодарности

В основе — работы [Rafał Wabik (IceG)](https://github.com/4IceG) и
[Cezary Jackiewicz](https://github.com/obsy). Расчёт шкалы сигнала адаптирован из
[koshev-msk](https://github.com/koshev-msk). Лицензия — **GPL-3.0**.
