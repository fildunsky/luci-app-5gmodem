# luci-app-5gmodem

*[Русский](README.ru.md) · [English](README.md) · [简体中文](README.zh-CN.md) · [日本語](README.ja.md) · [Tiếng Việt](README.vi.md) · [繁體中文](README.zh-TW.md)*

Aplikasi untuk mengelola modem di OpenWrt, Linux dan Windows.

<img width="1960" height="1474" alt="Screenshot From 2026-07-30 07-02-39" src="https://github.com/user-attachments/assets/1adb9ca6-8f38-445c-8cb8-2a0f6b8005c9" />

## Instalasi di OpenWrt

Hubungkan ke router melalui SSH. Pada OpenWrt standar 25.12 (APK) atau 24.10 (OPKG), jalankan satu perintah sesuai edisi yang dipilih. Untuk PhotonicatWrt, ikuti [petunjuk Photonicat 2](#photonicat-2--photonicatwrt-26100-apk).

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

Setelah repositori bertanda tangan ditambahkan, perbarui aplikasi melalui pengaturan 5gmodem atau pengelola paket.

Full menyertakan ModemManager dan paket QMI/MBIM. Lite cocok untuk perangkat dengan ruang penyimpanan terbatas dan menggunakan port AT untuk membaca metrik, mengelola SMS dan memilih pita frekuensi. Pertahankan Full jika koneksi memerlukan paket tersebut.

[Instalasi manual, penghapusan dan instalasi ulang](docs/installation.md)

> **Ingin menarik data dari aplikasi ini ke layanan Anda sendiri?** Rumah pintar,
> layar eksternal, dasbor milik orang lain, skrip buatan sendiri - semuanya ada
> di satu tempat: [Telemetri: cara mengambil metrik](docs/telemetry.md).
> Format field, kontrak untuk konsumen, dan empat opsi pengiriman - file, SSH,
> MQTT, HTTP.

## Modem tidak berfungsi atau tidak didukung?

Kirimkan laporan diagnostik: dengan cara itulah modem baru ditambahkan dan bug diperbaiki.

1. Di LuCI buka **Modem → 5G Modem → Modem**, cari **Diagnostic report** lalu tekan **Collect logs** - file akan terunduh ke komputer Anda. Jika halaman tidak terbuka, jalankan ini melalui SSH lalu salin file dari router:
   ```sh
   /usr/share/5gmodem/collect.sh run > /tmp/5gmodem-diag.txt
   ```
2. [Buka issue](../../issues/new) dengan model modem dan penjelasan apa yang salah, lalu lampirkan file tersebut.

Sebelum mengunggah laporan, periksa dan hapus data pribadi seperti IMEI, IMSI, ICCID dan nomor telepon.

## Fitur

- Tombol **Easy create modem interface** (Modem Settings) — menyiapkan antarmuka `network` untuk modem secara otomatis.
- **Mode modem ganda dan pengalih uplink**
- **Peralihan dual SIM dan eSIM** sudah diuji dan berfungsi dengan Fibocom FM350-GL (AT) dan Foxconn T99W175 / Thales MV31-W (MBIM) — pasang `lpac` versi tambalan kami untuk platform Anda dari [rilis lpac-build](https://github.com/fildunsky/lpac-build/releases/latest) (lihat bagian [eSIM / lpac](#esim--lpac) di bawah)!
- **Jaringan** — level sinyal lanjutan, operator, teknologi dengan carrier aggregation (misalnya `4G+ | B1 + B40 / B7 / B3`), IPv4/IPv6 antarmuka, statistik koneksi, dan suhu modem (jika modem melaporkannya).
- **Manajemen band & mode** — pilih mode jaringan (Auto / 2G / 3G / 4G / 4G+5G / 5G) dan aktifkan/nonaktifkan band LTE/NR satu per satu.
- **Perbaikan TTL** — paksa TTL IPv4 dan hop-limit IPv6 masuk/keluar pada antarmuka modem (melalui include `nftables` di `fw4`).
- **Peta menara seluler** — Cell ID adalah tombol yang membuka menara tersebut di [4cells.ru](https://4cells.ru).
- **Restart modem** — restart radio lunak sekali klik `AT+CFUN=4,1` dan reset modem `AT+CFUN=1,1`.
- Tab **SMS Inbox / Send**, **USSD** dan **AT**, masing-masing dengan panel pengaturan per tab yang bisa dilipat. Penerusan SMS masuk ke e-mail (opsional) serta dukungan LED/notifikasi.
- **Bot Telegram** — SMS masuk dari setiap modem sampai ke chat, dan `/sms`, `/status` serta `/modem` bisa digunakan dari chat.
- **Sel tetangga** — tabel di bawah carrier aggregation: sel yang melayani dan tetangganya dengan PCI, kanal, dan level (Fibocom FM350-GL, modem QMI).
- **Tombol pembaruan basis data APN** — perbarui basis data operator dunia (GNOME MBPI + AOSP) tanpa memasang ulang aplikasi.
- **Deteksi port otomatis** — port AT dan antarmuka jaringan terdeteksi otomatis; bisa juga diatur manual.
- **Stik USB tanpa port AT** (Huawei HiLink dan sejenisnya) juga didukung — lihat di bawah.
- **Telemetri untuk rumah pintar** — JSON datar di `/tmp/5gmodem/tele.json` (sinyal, operator, mode, aggregation, kecepatan, jumlah SMS) ditambah publikasi MQTT opsional dengan auto-discovery Home Assistant; lihat [docs/telemetry.md](docs/telemetry.md).
- **`5gtop`** — dasbor terminal dengan data yang sama, untuk saat Anda berada di SSH dan bukan di browser.

## Beberapa modem yang didukung

Fitur bergantung pada firmware dan mode koneksi. Modem USB HiLink tanpa port AT juga didukung.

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

## API OpenStick untuk Debian

[Hubungkan router OpenWrt ke stik Debian](desktop/linux/README.md#serve-an-openwrt-router-from-debian) yang menjalankan 5gmodem Web dengan satu modem yang dikelola ModemManager. Versi pratinjau Linux tersedia dalam bentuk kode sumber.

## 5gtop

Dasbor terminal, untuk saat Anda berada di SSH dan bukan di browser. Datanya
sama dengan halaman web, backend-nya sama — tanpa polling tambahan ke modem.

```sh
5gtop        # English
5gtop ru     # Russian
```

<img width="1656" height="1226" alt="Screenshot From 2026-07-19 23-36-52" src="https://github.com/user-attachments/assets/9fa44f0c-7eb9-4ca3-a2a3-9de962e94ee7" />

<img width="1658" height="640" alt="Screenshot From 2026-07-19 23-37-41" src="https://github.com/user-attachments/assets/f7cb2f47-384c-4767-accd-c87ad61e1dc1"/>

## eSIM / lpac

Tab eSIM (unduh / aktifkan / nonaktifkan / hapus profil, notifikasi) membutuhkan [`lpac`](https://github.com/estkme-group/lpac). `lpac` resmi OpenWrt 25.12 (2.3.0) memiliki backend stdio yang rusak, jadi kami menyertakan **build tambalan** — [`fildunsky/lpac-build`](https://github.com/fildunsky/lpac-build) — dengan PR ketahanan driver AT native, dukungan bare-CCHO, dan perbaikan loader untuk OpenWrt. Ini adalah build serbaguna yang membawa semua backend APDU (AT, QMI, uqmi, MBIM), sehingga aplikasi memilih transport yang tepat untuk setiap modem: AT untuk **Fibocom FM350-GL**, MBIM/QMI untuk modul Qualcomm SDX55 seperti **Foxconn T99W175 / Thales MV31-W**.

Unduh `.apk` **untuk platform Anda** dari [rilis lpac-build terbaru](https://github.com/fildunsky/lpac-build/releases/latest):

| File | Arsitektur | Perangkat umum |
|------|------|-----------------|
| `lpac-25.12.5-mediatek-filogic.apk` | aarch64_cortex-a53 | WH3000 & router WiFi6 baru dengan USB |
| `lpac-25.12.5-rockchip-armv8.apk` | aarch64 | NanoPi R2S/R4S/R5S |
| `lpac-25.12.5-bcm27xx-bcm2711.apk` | aarch64_cortex-a72 | Raspberry Pi 4 |
| `lpac-25.12.5-armsr-armv8.apk` | aarch64_generic | VM / kontainer / ARM64 generik |
| `lpac-25.12.5-armsr-armv7.apk` | arm | ARM32 generik |
| `lpac-25.12.5-ramips-mt7621.apk` | mipsel_24kc | Xiaomi / GL.iNet / Netgear |
| `lpac-25.12.5-ath79-generic.apk` | mips_24kc | router MIPS lama dengan USB |
| `lpac-25.12.5-x86-64.apk` | x86_64 | router mini-PC / VM |

Verifikasi paket lpac sesuai petunjuk penerbit sebelum memasangnya.

## Izin akses

Aplikasi berjalan sebagai **root** dan membuka kemampuannya melalui grup ACL
`luci-app-5gmodem` (`/usr/share/rpcd/acl.d/`). Grup itu **setara root**,
dan hal ini penting sebelum memberikannya kepada siapa pun selain administrator penuh:

- grup ini mengizinkan pengiriman **perintah AT apa pun** ke modem (melalui `atcmd.sh` - konsol
  AT memang membutuhkannya). Binary `sms_tool` sendiri sudah tidak ada lagi di
  ACL: melaluinya browser juga bisa menjalankan `send`, `delete all` dan menjangkau
  `/dev/*` lain, tanpa ada yang bisa memeriksa argumennya;
- membaca konfigurasi `5gmodem` akan memperlihatkan kata sandi SMTP untuk penerusan SMS jika
  diatur (OpenWrt menyimpan kata sandi di `/etc/config` dalam teks biasa, sama
  seperti menyimpan kunci Wi-Fi).

## Kredit

Berdasarkan karya [Rafał Wabik (IceG)](https://github.com/4IceG) dan [Cezary Jackiewicz](https://github.com/obsy). Perhitungan bar sinyal diadaptasi dari [koshev-msk](https://github.com/koshev-msk). Dilisensikan di bawah **GPL-3.0**.
