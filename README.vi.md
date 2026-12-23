# luci-app-5gmodem

*[Русский](README.ru.md) · [English](README.md) · [简体中文](README.zh-CN.md) · [日本語](README.ja.md) · [Bahasa Indonesia](README.id.md) · [繁體中文](README.zh-TW.md)*

Ứng dụng quản lý modem trên OpenWrt, Linux và Windows.

<img width="1960" height="1474" alt="Screenshot From 2026-07-30 07-02-39" src="https://github.com/user-attachments/assets/1adb9ca6-8f38-445c-8cb8-2a0f6b8005c9" />

## Cài đặt trên OpenWrt

Kết nối với bộ định tuyến qua SSH. Trên OpenWrt 25.12 (APK) hoặc 24.10 (OPKG) tiêu chuẩn, chạy một lệnh cho phiên bản bạn chọn. Với PhotonicatWrt, xem [hướng dẫn cho Photonicat 2](#photonicat-2--photonicatwrt-26100-apk).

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

Sau khi thêm kho gói có chữ ký, bạn có thể cập nhật từ phần cài đặt 5gmodem hoặc trình quản lý gói.

Full bao gồm ModemManager và các gói QMI/MBIM. Lite dành cho thiết bị ít dung lượng lưu trữ, dùng cổng AT để đọc thông số, xử lý SMS và chọn băng tần. Hãy giữ Full nếu kết nối cần các gói này.

[Cài đặt thủ công, gỡ và cài đặt lại](docs/installation.md)

> **Muốn lấy dữ liệu từ ứng dụng cho dịch vụ của riêng bạn?** Nhà thông minh,
> màn hình ngoài, bảng điều khiển của người khác, một script tự viết — tất cả
> đều ở một chỗ: [Telemetry: cách lấy các thông số](docs/telemetry.md).
> Định dạng trường, thỏa thuận với bên sử dụng và bốn cách truyền dữ liệu — tệp, SSH,
> MQTT, HTTP.

## Modem không hoạt động hoặc chưa được hỗ trợ?

Hãy gửi báo cáo chẩn đoán: nhờ đó chúng tôi thêm modem mới và sửa lỗi.

1. Trong LuCI, mở **Modem → Modem 5G → Modem**, tìm **Báo cáo chẩn đoán** và bấm **Thu thập nhật ký** - tệp sẽ được tải về máy tính. Nếu trang không mở được, hãy chạy lệnh sau qua SSH rồi lấy tệp từ router:
   ```sh
   /usr/share/5gmodem/collect.sh run > /tmp/5gmodem-diag.txt
   ```
2. [Tạo issue](../../issues/new), ghi rõ model modem và lỗi gặp phải, rồi đính kèm tệp.

Trước khi đăng, hãy kiểm tra báo cáo và xóa dữ liệu cá nhân như IMEI, IMSI, ICCID và số điện thoại.

## Tính năng

- Nút **tạo giao diện modem dễ dàng** (Cài đặt modem) — tự động thiết lập một giao diện `network` cho modem.
- **Chế độ hai modem và bộ chuyển đường lên (uplink)**
- **Chuyển đổi hai SIM và eSIM** đã được kiểm tra và hoạt động với Fibocom FM350-GL (AT) và Foxconn T99W175 / Thales MV31-W (MBIM) — hãy cài bản `lpac` đã vá cho nền tảng của bạn từ [các bản phát hành lpac-build](https://github.com/fildunsky/lpac-build/releases/latest) (xem mục [eSIM / lpac](#esim--lpac) bên dưới)!
- **Mạng** — mức tín hiệu chi tiết, nhà mạng, công nghệ kèm gộp sóng mang (ví dụ `4G+ | B1 + B40 / B7 / B3`), IPv4/IPv6 của giao diện, thống kê kết nối và nhiệt độ modem (nếu modem có báo).
- **Quản lý băng tần và chế độ** — chọn chế độ mạng (Tự động / 2G / 3G / 4G / 4G+5G / 5G) và bật/tắt từng băng tần LTE/NR.
- **Cố định TTL** — ép TTL IPv4 và hop-limit IPv6 cho lưu lượng vào/ra trên giao diện modem (qua một include `nftables` trong `fw4`).
- **Bản đồ trạm phát sóng** — Cell ID là một nút mở trạm trên [4cells.ru](https://4cells.ru).
- **Khởi động lại modem** — một cú nhấp để khởi động lại sóng radio mềm `AT+CFUN=4,1` và đặt lại modem `AT+CFUN=1,1`.
- Các thẻ **Hộp thư SMS / Gửi**, **USSD** và **AT**, mỗi thẻ có một bảng cài đặt riêng có thể thu gọn. Tùy chọn chuyển tiếp SMS đến qua e-mail và hỗ trợ đèn LED/thông báo.
- **Bot Telegram** — SMS đến từ mọi modem đều được gửi vào cuộc trò chuyện, và các lệnh `/sms`, `/status` và `/modem` hoạt động ngay từ cuộc trò chuyện.
- **Ô lân cận** — một bảng dưới phần gộp sóng mang: ô phục vụ và các ô lân cận với PCI, kênh và mức tín hiệu (Fibocom FM350-GL, modem QMI).
- **Nút cập nhật cơ sở dữ liệu APN** — làm mới cơ sở dữ liệu nhà mạng toàn cầu (GNOME MBPI + AOSP) mà không cần cài lại ứng dụng.
- **Tự động nhận diện cổng** — cổng AT và giao diện mạng được nhận diện tự động; có thể đặt thủ công.
- **USB modem không có cổng AT** (Huawei HiLink và các loại tương tự) cũng được hỗ trợ — xem bên dưới.
- **Telemetry cho nhà thông minh** — một tệp JSON phẳng tại `/tmp/5gmodem/tele.json` (tín hiệu, nhà mạng, chế độ, gộp sóng mang, tốc độ, số SMS) cùng tùy chọn xuất bản qua MQTT với tự động nhận diện Home Assistant; xem [docs/telemetry.md](docs/telemetry.md).
- **`5gtop`** — bảng điều khiển trong terminal với cùng dữ liệu, dành cho khi bạn đang ở SSH chứ không phải trong trình duyệt.

## Một số modem được hỗ trợ

Tính năng phụ thuộc vào firmware và chế độ kết nối. Ứng dụng cũng hỗ trợ modem USB HiLink không có cổng AT.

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

## API OpenStick cho Debian

[Kết nối bộ định tuyến OpenWrt với USB chạy Debian](desktop/linux/README.md#serve-an-openwrt-router-from-debian) có 5gmodem Web và một modem do ModemManager quản lý. Bản xem trước cho Linux được cung cấp dưới dạng mã nguồn.

## 5gtop

Bảng điều khiển trong terminal, dành cho khi bạn đang ở SSH chứ không phải trong trình duyệt. Cùng
dữ liệu với các trang web, cùng backend — không thăm dò modem thêm.

```sh
5gtop        # English
5gtop ru     # Russian
```

<img width="1656" height="1226" alt="Screenshot From 2026-07-19 23-36-52" src="https://github.com/user-attachments/assets/9fa44f0c-7eb9-4ca3-a2a3-9de962e94ee7" />

<img width="1658" height="640" alt="Screenshot From 2026-07-19 23-37-41" src="https://github.com/user-attachments/assets/f7cb2f47-384c-4767-accd-c87ad61e1dc1"/>

## eSIM / lpac

Thẻ eSIM (tải xuống / bật / tắt / xóa profile, thông báo) cần [`lpac`](https://github.com/estkme-group/lpac). `lpac` chính thức của OpenWrt 25.12 (2.3.0) có backend stdio bị lỗi, nên chúng tôi cung cấp một **bản dựng đã vá** — [`fildunsky/lpac-build`](https://github.com/fildunsky/lpac-build) — với các PR tăng độ ổn định cho driver AT gốc, hỗ trợ CCHO trần và bản sửa trình nạp cho OpenWrt. Đây là bản dựng đa dụng mang mọi backend APDU (AT, QMI, uqmi, MBIM), nên ứng dụng chọn đúng phương thức truyền cho từng modem: AT cho **Fibocom FM350-GL**, MBIM/QMI cho các module Qualcomm SDX55 như **Foxconn T99W175 / Thales MV31-W**.

Tải `.apk` cho **nền tảng của bạn** từ [bản phát hành lpac-build mới nhất](https://github.com/fildunsky/lpac-build/releases/latest):

| Tệp | Kiến trúc | Thiết bị điển hình |
|------|------|-----------------|
| `lpac-25.12.5-mediatek-filogic.apk` | aarch64_cortex-a53 | WH3000 và các router WiFi6 mới có USB |
| `lpac-25.12.5-rockchip-armv8.apk` | aarch64 | NanoPi R2S/R4S/R5S |
| `lpac-25.12.5-bcm27xx-bcm2711.apk` | aarch64_cortex-a72 | Raspberry Pi 4 |
| `lpac-25.12.5-armsr-armv8.apk` | aarch64_generic | VM / container / ARM64 chung |
| `lpac-25.12.5-armsr-armv7.apk` | arm | ARM32 chung |
| `lpac-25.12.5-ramips-mt7621.apk` | mipsel_24kc | Xiaomi / GL.iNet / Netgear |
| `lpac-25.12.5-ath79-generic.apk` | mips_24kc | router MIPS cũ có USB |
| `lpac-25.12.5-x86-64.apk` | x86_64 | router mini-PC / VM |

Hãy xác minh gói lpac theo hướng dẫn của nhà phát hành trước khi cài đặt.

## Quyền hạn

Ứng dụng chạy với quyền **root** và cung cấp các khả năng của mình qua nhóm ACL
`luci-app-5gmodem` (`/usr/share/rpcd/acl.d/`). Nhóm này **tương đương root**,
điều quan trọng cần cân nhắc trước khi cấp nó cho bất kỳ ai không phải quản trị viên đầy đủ:

- nhóm cho phép gửi **bất kỳ lệnh AT nào** tới modem (qua `atcmd.sh` — bảng điều khiển
  AT cần điều đó theo thiết kế). Bản thân tệp nhị phân `sms_tool` không còn nằm trong
  ACL: qua nó trình duyệt còn có thể chạy `send`, `delete all` và truy cập
  `/dev/*` không liên quan, mà không có gì kiểm tra được các tham số;
- đọc cấu hình `5gmodem` sẽ làm lộ mật khẩu SMTP cho việc chuyển tiếp SMS nếu
  có đặt (OpenWrt giữ mật khẩu trong `/etc/config` dưới dạng văn bản thuần, giống
  như cách nó giữ khóa Wi-Fi).

## Ghi công

Dựa trên công trình của [Rafał Wabik (IceG)](https://github.com/4IceG) và [Cezary Jackiewicz](https://github.com/obsy). Phần tính toán vạch tín hiệu được phỏng theo [koshev-msk](https://github.com/koshev-msk). Cấp phép theo **GPL-3.0**.
