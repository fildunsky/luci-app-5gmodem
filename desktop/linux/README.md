# 5gmodem desktop prototype for Linux

Run `./desktop/linux/app.py` from this checkout as your desktop user. On Ubuntu
the app uses the distro Python, ModemManager, and the GTK 3, WebKitGTK 4.1 and
AyatanaAppIndicator3 introspection bindings. The desktop must support AppIndicators
to show the tray menu. Closing the window hides it. The menu opens it again or exits.
Launching the same command again also reopens the existing window.
Run `./desktop/linux/app.py --install-launcher` to register 5gmodem and its icon
in your desktop's applications menu and dock. Run it again if you move the checkout.
The launcher starts the application through the desktop session bus.
The tray shows the current level using the same five bars as the Network card.
Choose a color or monochrome icon from the signal icon submenu. The choice is
saved, and the tray continues to refresh while the window is hidden.

Attach USB modems recognized by `mmcli -L`. When more than one modem is available,
the top tabs select the device for the card, tray signal, and device actions.
The card displays the model, operator,
connection state, radio technology and signal measurements reported by ModemManager.
It refreshes every five seconds while visible. When extended signal polling is off,
the app tries to enable it while running. On exit it restores the previous rate if
the rate still matches the one it set. Standard signal remains available if the
driver or policy does not allow extended polling.

The prototype can also monitor Android phones connected over USB with USB
debugging authorized for this computer. It needs the host `adb` and `awk`.
This adapter uses the existing 5gmodem Android parser and reads the active data
SIM over ADB. It streams the shell probe and temporarily copies the existing
cell probe into a private directory on the phone. The directory is removed when
the probe finishes. Both network probes only read the device.

The Android card also shows the SIM, battery, temperatures, serving cell,
carrier aggregation and fresh neighboring cells when reported. A secondary
channel matched to a unique neighboring-cell PCI is identified in the UI.
When PCI and EARFCN identify a single fresh neighboring report, its measurements
can fill missing secondary-carrier fields. An asterisk labels those values.
For USB tethering, IPv4/IPv6 and byte counts belong to the computer's USB
interface. The connection timer uses the NetworkManager activation event when
available. Otherwise it uses the time since the app first observed the link.

`./desktop/linux/app.py --snapshot` prints the current snapshot without changing
ModemManager polling. This is useful for checking that the modem is selected and
seeing which fields the driver makes available. The Android snapshot can contain
SIM identifiers, a phone number and connection addresses.

## What the desktop app can do

- Internet priority discovers Ethernet, Wi-Fi, modems and other interfaces.
  The settings gear controls visibility. For active NetworkManager default
  routes, use the priority cards or enter a metric for IPv4 or IPv6 in the
  settings dialog. This updates the live connection and leaves the saved
  profile intact. A LAN-only interface without a gateway is listed as such.
  Policy routing and externally managed VPN routes are outside this control.
- The service cards try ICMP ping and fall back to HTTPS when ICMP gets no
  response. A separate card runs a bounded download/upload speed test over
  the computer's current internet connection. Configure the ping hosts and
  the download and upload servers in the native Settings page.
- GPS uses the existing Android GNSS probe or an available ModemManager GPS
  source. A fix can be displayed on the built-in OpenStreetMap map or opened in
  an external map. The map loads when opening GPS.
  The phone's GNSS provider must be enabled. Android GPS searches run in a
  separate ADB session, and satellite counts can appear before a fix.
- SMS on Android is read-only and depends on the phone permitting the query.
  ModemManager devices with Messaging support can also send and delete messages.
  USSD supports starting a session, replying, and cancelling on compatible modems.
- The AT console uses ModemManager's Command method and the same templates and
  model selection as LuCI. ModemManager exposes raw AT command execution only in
  its debug mode. The app does not open the serial port behind ModemManager.
- Settings can enable per-modem local history. It stores a sample at most once
  a minute per modem and caps the history at 1,440 samples per modem. The
  history contains timestamps, signal level, and interface counters.

## Native controls and shared views

Page navigation, settings, route settings, SMS, USSD, Statistics and AT
are GTK widgets. Settings apply as they change. Sign-in submits
credentials only when the user activates the sign-in button. The Network page
loads the original LuCI widgets and styles for the Modem, internet priority,
ping and speed-test cards. GPS uses the original responsive LuCI layout with more width in the
desktop window. GTK paints its buttons, checkboxes and selectors in the
original control positions. The map loads when opening GPS and the desktop
color scheme applies to both surfaces.

Run with `--luci-source /path/to/luci` to supply a LuCI source checkout. The
launcher also checks `desktop/vendor/luci` and the local OpenWrt snapshot feed.
The tested feed revision is `4bfd1102236f7f737da4257ca7f6e56146fc80f6`.
Install the distro `gettext` tools for Russian translations from the project's
PO file. The embedded pages use the LuCI Bootstrap theme.

The 4Cells and Speedmetrics native sign-in controls and the map use the same
provider, authentication, and rate limiting as the router. The app uses the
native host `jshn` and `jshn.sh` from the OpenWrt build's `staging_dir/host`.
To supply this dependency separately, set `MODEM5G_LIBUBOX_HOST` to a directory
containing `bin/jshn` and `share/libubox/jshn.sh`. The desktop keeps accounts
and tokens in its private configuration directory.

The Linux process serves embedded assets on a private loopback address using an
unguessable per-process path. The adapter translates a fixed set of LuCI and
native operations to the platform services. The Linux provider returns snapshots
with modems, capabilities, normalized radio values, optional telemetry and
per-interface counters.

## Almond+ LCD on Debian

The installed LCD opens the 5gmodem widget grid from the **Modem** menu tile.
Its status bar, pager, back button and screen saver belong to the Almond LCD
shell. The Almond Debian LCD builder calls `almond-stage.py` to include the
native modem page, SVG-derived icons and watchdog in the LCD bundle. The
standalone `almond-lcd.py --windowed` is available for testing away from the
native screen.

The watchdog runs independently of the display. The bundled LCD startup
starts it when needed, and an existing SysV service
`5gmodem-lcd-watchdog` can start it separately. Its launcher can start
PolicyKit and ModemManager on the Debian image. NetworkManager owns the
mobile profile, APN and route metrics.
The backend uses 5gmodem's APN files first, and leaves the wired route alone
while both uplinks are healthy. A mobile metric or APN change may require
one mobile-only reconnect on MBIM devices. The initial watchdog supports
one USB modem, a wired WAN and IPv4 failover. It does not reboot hardware.

The **Internet priorities** tile opens a page for interfaces with default
routes. Tap a card to make it primary. The preference is saved and reapplied
when the available routes change. The LCD uses NetworkManager to change
competing route metrics while leaving the active mobile bearer in place.

The **SMS** tiles in the LCD menu and on the modem page open the same native
inbox used on OpenWrt. On Debian, ModemManager supplies incoming messages
and handles deletions. The watchdog stores read markers locally, starting
with the messages already present on first use.

On the Almond+ Debian test image, the HP lt4120 (03f0:9d1d) can enumerate as
USB Ethernet. For a ModemManager test with this model, install
`89-almond-lcd-lt4120.rules` under `/etc/udev/rules.d/`, reload the rules and
reconnect the modem. The rule selects the modem's built-in MBIM USB
configuration for this identifier only.
With Debian's `libqmi-utils` installed, the backend can also read the current
LT4120 LTE band through ModemManager's MBIM proxy.
With libqmi available it also queries the LT4120's two power amplifier sensors
through QMI TS on that proxy. The warmer of the two is published as the modem
temperature. The firmware's `modem_bcl_warning` indicator is excluded.

The service replaces `/tmp/5gmodem/tele.json` atomically for the existing LCD
widgets. A confirmed unplug writes an empty object. Display-only state and
local SMS are kept separately under `/run/5gmodem-lcd`.
Only reported values from the shared telemetry format are published. Traffic
rates are bytes per second, derived from two samples of the same bearer link.
