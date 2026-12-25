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

## Browser version

For the versioned Linux and Windows ZIP archives see the
[portable Web instructions](../portable/README.md). The Settings card
checks the signed Web index on Pages and falls back to release downloads.
Only a local portable launcher may install and restart. Source checkouts,
LAN views and system services keep their existing deployment method.

Run `./desktop/linux/web.py --open` as your desktop user. The server listens on
loopback by default. Open `http://127.0.0.1:8088/` in a browser. A new
installation opens without a password. Under **Settings → 5gmodem Web
access**, you can set a password for the entire dashboard, including paired
modems. To remove it, enter the current password and leave both new fields
empty. Changing the password signs out other browsers. A modem's own
admin account stays separate. Stop the terminal command with Ctrl+C.

Bookmark the short Web paths such as `/detail`, `/sms`, `/diagnostics` and
`/settings`. Older LuCI-style links redirect to the corresponding page and
keep the query and fragment. The router's LuCI paths are unchanged.

Web shows icons by default. Use the double chevron to switch between
labels and icons. Each browser remembers its own choice. On phones the tabs
stay visible in two rows. Modem detection does not move the tabs.

Under **Settings → Internet priority**, check the interfaces to show on
the Network page. Each checkbox saves immediately. The gear on the Network
page opens the same cards for batch changes. Hiding a card leaves the
system connection up. If an unlisted route would prevent a priority change,
Web reports the conflict and leaves the route metrics untouched.

Enable **Alignment** in **Settings → Advanced settings** to show the antenna
alignment tab. The shared LuCI view at `/align` reads the selected modem's
signal measurements. Polling the page more often than the Linux collector
updates does not add duplicate samples to the chart.

The LCD and Web use one incoming message list when the LCD owns the modem.
Web requests read marks through the owner's private queue. In standalone
mode the first existing MM inbox is considered read. Later messages are
identified by a fingerprint scoped to the modem and SIM. Message text stays
outside the general modem snapshot and public telemetry.

For modems managed by ModemManager, Web and the GTK app can retry an SMS
after a temporary refusal. Pending messages, including their text and
destination, stay in private files in the smsq subdirectory of the app's
configuration directory. The app checks the original modem and SIM before
each retry. It stops after ten retries or one day. An ambiguous send result,
including a timeout, stops automatic retries. Check delivery before resending.

The **USSD** page has a per-modem 3G switch. Its default comes from the
shared modem catalog. On a compatible modem this temporarily interrupts data
for one request, ends any prompt and restores the previous network mode.
Leave the switch off for interactive USSD menus. If a network mode change
returns DeviceInUse, the app can retry once after pausing its own active
NetworkManager connection. Both operations reuse the existing profile.
The LCD watchdog defers redial until the operation finishes.

The SSClash-Go card opens the local service in a new tab. On the LCD image
the panel can run while the routing engine is stopped. A click on the card
does not start or stop routing.

`./desktop/linux/web_launcher.py --install` adds a separate **5gmodem Web**
entry to the current user's application menu. Launching it again reuses the
running process. With GTK 3 and WebKitGTK 4.1 it opens its own window. On
desktops with AppIndicator support the tray shows signal strength in color
or monochrome. Closing the window hides it while the tray is available.
The menu can reopen the window, open SMS or Settings, launch a browser or quit.
Without WebKitGTK the launcher opens the same site in a browser. In browser-only
mode without a tray it exits after ten idle minutes.
The desktop backend uses Python 3, PyGObject,
Gio, ModemManager, NetworkManager and optionally ADB. It shares the existing
Linux provider, LuCI RPC adapter, original views and Bootstrap theme.
The browser version has its own settings directory. The regular desktop
mode supports direct USB modems and Android. GPS, USSD and eSIM report
availability on their respective pages.
OpenWrt-only package and system controls are omitted.

### Shared interface

Edit the Network, Modem, SMS, USSD, eSIM, GPS, Alignment, Statistics, AT and Settings views
under `luci-app-5gmodem/htdocs/luci-static/resources/view/modem5g`. Linux
Web loads these modules from the LuCI menu. In a checkout a hard refresh
picks up changes to their JS and CSS. Restart Web for menu, catalog and
backend changes. For installed copies, run the staging step again and deploy
the updated files. Staging checks the packaged assets against the LuCI sources.

Settings loads the LuCI widget previews, animations and service icons.
Cards use background icons by default, as on OpenWrt. The card background
and network tools save directly to the Web configuration.
Web provides its own access form, navigation and platform-specific controls.
Router themes apply to LuCI. Web uses Bootstrap plus `web.css`. The LCD uses
the same telemetry with its own screen layout.

**Settings → Telemetry** controls the Web export. The file path is shown
in the card. The server writes a new private `tele.json` every ten seconds
from the selected local modem's latest sample. The LCD keeps its separate
output path and shares the same serializer. On the embedded USB version,
Web uses the most recent Network page sample. Stale data expires after
30 seconds. Turning off Web telemetry removes its file.

HTTP export is off by default. Enabling it makes `/cgi-bin/5gmodem-tele`
readable without a password by anyone who can reach the Web listener.
Addresses, the SIM phone number and GPS coordinates have independent opt-in
switches for all outputs. The exporter uses cached address data and only
checks GPS when the receiver is already on.

For MQTT, install `python3-paho-mqtt` and restart Web. Use a trusted local
broker since this transport is unencrypted. The default topics are
`5gmodem/<hostname>/state` and `5gmodem/<hostname>/available`.
Home Assistant discovery runs only when requested.

The launcher detects a single AI OpenStick on the first address of its USB
/24 subnet. To select a different address, run
`./desktop/linux/web.py --openstick <USB-panel-IP> --open`. The peer must
be on the matching USB network. The regular `web.py --open` command always
selects the desktop backend. After swapping USB device types, launch the
menu entry again to refresh discovery. Open **Modem** to sign in to a USB
panel and to download a diagnostic report. **Settings** manages the Web
application password. On the embedded server the device account also
protects the initial login to the server.

**Modem → Diagnostics → Collect logs** downloads a text file. The native
window saves it in Downloads with owner-only permissions and keeps earlier
reports. The browser uses its own download settings.

The report compares the selected modem's snapshot, USB drivers, radio and
SIM state, bearer settings, Linux addresses, default route metrics and DNS
counts. It checks reachability over the modem when a default route exists.
The separate DNS lookup uses the system resolver, which may use another
connection. Recent journal events from this boot are reduced to categories
and timestamps. Service events can involve other interfaces. Missing tools
or permissions leave partial results. Collection never takes over a port
or starts an AT or eSIM session.

Anonymous mode is on by default and omits operator and cell identifiers.
Turning it off includes those fields. Neither mode includes subscriber or
device serial numbers, IP addresses, SMS contents, passwords or raw logs.

The Linux Web backend uses the OpenWrt USB vendor list and the functions
in `hilink.sh` for HiLink, ZTE and Yota network readings. It needs curl
and a local IPv4 address on the USB network interface. Each device has its
own temporary session and a device-bound HTTP client. For a known factory
profile, check the prefilled fields under **Modem**. For the GW510-U, use
**Sign in and enable automatic sign-in** once. A successful sign-in
enables the preference for all GW510-U sticks connected to this installation.
You can turn it off on the same page. Other models sharing a USB ID keep
their own settings.

Automatic sign-in requires an exact model match and a stable device identity.
The service makes one request per connection. A rejection or interruption
leaves that stick in manual mode across service restarts. Other sticks of
the same model keep working. Entering a custom password also switches the
stick to manual mode. The service stores only the model preference and
per-device exceptions. It does not save the passwords.
HiLink exposes mode and band selection, SMS, USSD and restart. ZTE
supports a different set of actions depending on firmware. Yota status
is read-only. Devices with a ModemManager control interface are excluded
from HTTP polling.

For a USB router such as a UFI003 running OpenWrt, Linux can show a basic
device card even when a custom admin page replaces the LuCI login screen.
It checks for a public 5gmodem module on the USB gateway without following
the login page's redirects. To show measurements, enable HTTP telemetry
in 5gmodem on the stick. Anyone with access to that LAN can then read
`/cgi-bin/5gmodem-tele` without a password. Signal,
operator, bands and temperature come from the stick. Traffic counters and
connection time describe the USB link. The endpoint is read-only and
reports an SMS count without message contents. If ModemManager manages
the modem on the router, [pair the USB router](#control-an-openwrt-usb-router-from-linux)
for band controls and SMS. For built-in MediaTek modems using native
`ccmni`, use the router's own 5gmodem page for these functions.

With `adb` installed, Linux requests USB debug mode for the GW510-U and
compatible ZTE sticks marked `web_debug=enable` in the shared catalog.
The switch requires a working USB web panel and briefly restarts the stick.
The backend skips devices that already expose serial, vendor-specific or
modem control interfaces. It also guards against a repeat restart if the
stick comes back in normal mode. To keep the original USB layout, set
`FIVEGMODEM_AUTO_DEBUG=0` in the service environment before connecting it.

On the GW510-U in the USB configuration with AT and ADB, Linux uses the
unbound AT function through libusb. On minimal ARM, x86 and riscv64 Linux
systems without libusb, it uses the kernel's usbfs bulk transfers on the
same profile-selected interface. Both paths leave bound drivers alone.
The OpenWrt profile supplies network
mode and LTE band operations. Changing bands briefly interrupts the mobile
connection. Web checks the device and original mask again before writing,
then verifies the radio state and the resulting mask. The shared ZTE
profile can read missing WAN duration and byte counts over authorized ADB.
The AT console shares the verified USB function with telemetry and band
controls. It becomes available after a successful AT probe.

When the panel withholds its SMS list, the visible inbox automatically
loads new messages over USB. The modem marks them read during this operation.
The envelope and hidden tabs leave unread messages untouched. The SIM usage
counter includes all occupied slots, including multipart and outgoing SMS.
Sending and deleting require a working panel login.

The Network page uses the same serving-cell link and restart controls as
LuCI. The link needs the serving network and cell ID. ModemManager handles
radio disable/enable and full reset requests. Actual reset support depends
on the modem plugin. Power cycling a USB slot is specific to the platform.

The launcher can use the on-stick Web service or the compatible OpenStick
API on the USB gateway. A stock panel provides basic status, network mode,
SMS and USSD. With the optional Debian API, the same desktop tab also shows
the reported radio and cell measurements, connection counters and mobile
addresses. GPS and LTE/3G band controls depend on modem capabilities.
After a band change, the client reads the selection back and checks the
unchanged radio technologies. Only a browser opened through the computer's launcher can
also access local modem tabs and NetworkManager priorities. The selected
modem determines which device receives a command. An address on the USB
subnet never stands in for a missing mobile address.

### Experimental direct USB connection

NetworkManager and ModemManager manage mobile connections by default.
On Debian or Ubuntu with systemd, install the optional direct connection
service to use an idle USB modem with `cdc_mbim` or `qmi_wwan`. From the
repository root, build and install the service once.

```sh
/usr/bin/python3 -EsB desktop/linux/build-direct-deb.py ./5gmodem-direct.deb
sudo dpkg -i ./5gmodem-direct.deb
```

The package also installs udev hints for supported Quectel USB layouts.
On the next connection, these help ModemManager distinguish the AT ports
from diagnostics, logs and GPS. Existing port assignments take precedence.
The Web app alone uses the ports selected by ModemManager.

Run the Web app as the desktop user. In a local graphical session with
`pkexec`, open **Modem → Connection**. Select ModemManager or the direct
protocol for the current USB driver, disconnect the selected modem if
necessary, then click **Apply** and confirm the system prompt. The helper
reserves only this device through ModemManager. Other modems stay with
their current owners. The direct connection starts with metric 900 and
leaves system DNS unchanged. Check the APN and metric before clicking
**Connect**. Switching back to ModemManager removes the direct settings
for this device. The protocol selector does not change USB configurations.

For MBIM profiles that declare NAS measurements or temperature sensors,
selecting ModemManager leaves the helper in read-only mode. This lets
an ordinary desktop user see additional radio data on systems where only
root can query the MBIM proxy. ModemManager retains the modem and handles
SMS. The helper supplies measurements only for a matching connected bearer.
It does not request a data connection or modify routes in this mode.

An administrator can also configure the service from the command line.
Substitute the actual primary port and choose one command. Use `enable`
for automatic direct connection, `observe` for additional readings on an
existing ModemManager connection, or `disable` to stop the service and
remove its device configuration.

```sh
sudo /usr/sbin/5gmodem-direct enable cdc-wdm0 --connect --no-dns --metric 900
sudo /usr/sbin/5gmodem-direct observe cdc-wdm0
sudo /usr/sbin/5gmodem-direct disable cdc-wdm0
```

The service remembers the desired connection state, APN, metric, IP type,
DNS and roaming policy across reboots. It matches the USB profile, protocol and serial,
falling back to the physical port if the serial is unavailable. It waits
when the match is ambiguous. The Web app and tray can be closed independently.

#### Optional USB modem recovery

On an explicitly enabled direct connection, the Linux helper checks compatible
Foxconn profiles before dialing. ModemManager users can opt in per **normal**
USB ID if radio enable fails and the distribution has no working hook.
For example, for a DW5821e reporting `413c:81e0`:

```sh
sudo mkdir -p /etc/ModemManager/fcc-unlock.d
sudo ln -s /usr/lib/5gmodem-direct/fcc-unlock /etc/ModemManager/fcc-unlock.d/413c:81e0
```

Leave existing hooks intact. ModemManager retries radio enable after the helper
returns. Check the current power state in diagnostics. A disabled radio alone
does not establish an FCC lock.

If the modem instead starts in **Fastboot** (for example `413c:81e1`),
install the distribution's `fastboot` tool and enable recovery once with
`sudo touch /etc/5gmodem-direct/fastboot-rescue`. It applies on subsequent USB
attachments to all known bootloader pairs with the Fastboot interface.
Before any firmware update, disable it with
`sudo unlink /etc/5gmodem-direct/fastboot-rescue` and wait for any active
recovery to finish. EDL and factory test mode require separate diagnosis.

#### Temporary foreground test

For a one-off test without the service, use `--borrow` for a device
managed by ModemManager. Otherwise, on systems running ModemManager,
the USB device must have the udev property `ID_MM_DEVICE_IGNORE=1`.
The helper checks the physical device, driver, ports, bearer state and
host interface. Its temporary reservation ends when the helper exits.

Use the administrator-owned Linux installation described below. Install
`libmbim-utils` for MBIM or `libqmi-utils` for QMI. The network setup uses
`iproute2` and applies per-interface DNS through `systemd-resolved`. With
another resolver, configure DNS separately. For example, reserve an idle
port for the current desktop user and keep the helper running in a terminal.

```sh
cd /opt/5gmodem-web/desktop/linux
/usr/bin/python3 -EsB direct_link.py cdc-wdm0 --check
sudo /usr/bin/python3 -EsB direct_link.py cdc-wdm0 --user "$(id -un)"
```

For a temporary test alongside an existing uplink, choose a larger route
metric than the current default in the connection form. Use `--no-dns` to
leave the resolver unchanged. The first command only checks eligibility.

```sh
/usr/bin/python3 -EsB direct_link.py cdc-wdm0 --borrow --check
sudo /usr/bin/python3 -EsB direct_link.py cdc-wdm0 --borrow --no-dns --user "$(id -un)"
```

Web and GTK discover the local service via a Unix socket. Select the modem
and open **Modem → Connection**. Verify the APN and route metric, then click
**Connect**. The first connection requires an explicit request. Until
**Disconnect**, the helper retries after a confirmed session loss. Ctrl+C
stops its connection. Unplugging the modem ends the helper to avoid applying
the previous device's settings to a replacement.

Direct connections default to IPv4 and home networks. To request dual stack,
disconnect in **Modem → Connection**, select **IPv4 and IPv6**, check the
route metric and operator DNS setting, then reconnect. The data session
shows the address families actually assigned. Direct MBIM retains IPv4
if IPv6 is unavailable and checks for a late prefix without redialling.
The NetworkManager GSM profile can also request both families. Direct QMI
and Fibocom currently configure only IPv4. PIN entry and APN authentication
are unavailable in the direct helper. QMI requires matching
driver and modem framing. The helper leaves firmware and global network
settings unchanged. Incoming SMS can be read via MBIM or QMI WMS where
supported. Read markers are local to the SIM. Sending and deleting SMS
are unavailable in direct mode. The USB OpenStick image uses its own radio
service.

Direct MBIM checks whether the device advertises USSD CID 1. Initiation,
numeric replies and cancellation use the owner's MBIM proxy. A request
can finish with a command response or a separate USSD indication. Web
does not change the radio mode or retry a timed-out code. The HP lt4120
has no serial AT port in MBIM configuration 3. Its QMI composition
(configuration 1) exposes serial ports. Opening the AT page leaves
the current USB composition and data connection untouched.

On QMI and on MBIM profiles with QMI NAS support, the Network page uses
libqmi through the local proxy for band controls. Install `libqmi-utils`
also for those MBIM profiles. The helper reads the supported bands and
current selections from the modem, applies only the edited groups and
checks the result before reporting success. Mode selection is available
when the active technologies can be represented by the controls. A radio
change may interrupt data service briefly. The Network page follows a
new USB device or owner on the next poll. Writes targeting a previous
device are rejected.

For the experimental FM350 USB path, add `--fibocom` and specify the reserved
AT port in place of the WDM port. The helper requires an existing IPv4 or
IPv4v6 context with a matching APN. Disconnect releases the host link and
leaves the modem's own data context intact.

### eSIM on Linux

The browser uses the LuCI eSIM page. Install the patched lpac from a local
source checkout to enable the drivers for AT, QMI and MBIM. Building needs
CMake, a C compiler, pkg-config and development files for GLib, cJSON,
libcurl, libmbim and libqmi.

```sh
desktop/linux/build-lpac.sh /path/to/lpac "$HOME/.local/lib/5gmodem/lpac"
```

For a system installation use `/opt/5gmodem-web/lpac` as the destination.
The driver libraries and the executable must stay together. The Web service
account needs permission to inhibit the device in ModemManager and to access
its control port. Opening the tab only checks local capabilities. A compatible
port does not guarantee that the active SIM is an eUICC.

Choosing Read eSIM temporarily disconnects the mobile bearer. The program
requests exclusive control of the selected modem from ModemManager, uses
the active slot and releases the lease after 90 seconds of inactivity.
Leave another uplink available for downloads. The standalone USB panel
has no local ModemManager driver and keeps the eSIM page hidden.

### Run on a Debian LAN appliance

Use `python3 desktop/linux/web-stage.py --linux <empty-output-directory>`
and copy the contents to `/opt/5gmodem-web` on the appliance. Keep the
installation writable only by the administrator. The Linux backend needs
Python 3, PyGObject, ModemManager, NetworkManager, iproute2 and awk. Install
BusyBox for AT profiles, libqmi-utils for proxy measurements and iputils-ping
for ICMP. The deployment includes the LuCI assets.

To serve the UI on a trusted private network use
`/usr/bin/python3 -EsB /opt/5gmodem-web/desktop/linux/web.py --lan lan1`.
The supplied SysV example `desktop/linux/5gmodem-web.init` uses that port
on the Almond+ and stores configuration in `/var/lib/5gmodem-web`.
Open port 8088 on the LAN address. Without a password every client on that LAN can access
messages and modem controls. Use only a trusted local link. HTTP does not
encrypt traffic. Do not forward the port.

When the LCD watchdog is active, Web uses its fresh measurements for the
matching modem and connection. It keeps control of the bearer with the
existing watchdog and avoids a second set of MBIM probes.

### Serve an OpenWrt router from Debian

Use this setup when the stick runs Debian and owns the cellular modem.
The OpenWrt router can then read measurements and control that modem over
USB Ethernet. One 5gmodem Web process serves both the Web UI and the optional
API. Leave the API disabled on a normal desktop.

**Prepare the stick.** The OpenWrt detector expects a USB network gadget
with ID `18d1:d001`, product `HandsomeMod Device`, an RNDIS, CDC Ethernet
or CDC NCM interface and no exposed serial or WDM ports. Set up addressing
and DHCP so the router learns the stick's IPv4 address as the gateway on
this link. The API leaves USB modes, IP passthrough, NAT, routes and
forwarding unchanged. It has no command to force a SIM refresh.

**Prepare the Linux files.** Use the 5gmodem source tree and a
[LuCI checkout](#native-controls-and-shared-views) on the build machine.
Install gettext for the translations. From the 5gmodem project root, stage
the Web files in a new directory and copy its contents to the stick.

```sh
python3 desktop/linux/web-stage.py --linux --luci-source /path/to/luci /tmp/5gmodem-web
```

**Start the service on Debian.** Use the distro Python with `python3-gi`
and Gio, ModemManager and `iproute2`. Check that `mmcli -L` lists exactly
one modem and that the USB interface has a private IPv4 address. Run from
the copied directory, replacing `usb0` with that interface. The service
account needs permission to bind to the interface and port and perform
the requested ModemManager operations.

On an image with its own modem service and Web panel, check which processes
own the radio and TCP port 80 before starting the bridge. Only one dialer
should manage the modem. Verify that the cellular connection works through
ModemManager first. If NetworkManager manages the link, enable autoconnect
on its cellular profile so it can reconnect after a mode or band change.
Check the USB link and DHCP again after a reboot.

```sh
mmcli -L
ip -4 addr show dev usb0
/usr/bin/python3 desktop/linux/web.py --lan usb0 --port 80 --openstick-api
```

**Connect the router.** Keep this listener on a dedicated USB link because
the router uses plain HTTP on port 80. Open `http://<USB-gateway>/` on
that link and set a nonempty 5gmodem Web password in **Settings**.
On OpenWrt, check that `curl`, `flock`
and `ucode` with the `fs` module are available. In **Modem**, enter the
API username `root` and the 5gmodem Web password. The username is a protocol
convention. The service never reads the system account password.

**Check the link.** From the router, request `http://<USB-gateway>/api/session`
with `curl -i`. A request without cookies should return HTTP 200 with
`{"authenticated":false}`. HTTP 403 means Web still needs a password.
HTTP 404 from 5gmodem Web means the API is disabled. Start with the signal
and operator on the **Network** page before trying any changes.

The Linux launcher recognizes the `X-5gmodem-API: openstick` response header
on the gateway's home page. A normal Web instance omits this header. For
manual selection, use `--openstick <USB-panel-IP>` on the computer and enter
the same credentials under **Modem**. Device selection is local to the
browser session.

The router can use `/api/login`, `/api/session`, `/api/logout`, `/api/status`,
`/api/radio`, `/api/bands`, `/api/gps`, `/api/sms`, `/api/sms/outgoing`,
`/api/sms/send`, `/api/sms/delete`, `/api/ussd` `/api/sim/refresh` and `/api/network-mode`. Availability depends on
the selected hardware and ModemManager capabilities. Multiple local MM
modems prevent automatic selection. The API uses separate cookies and CSRF
tokens. A Web password change closes both kinds of session. On single-modem
QMI setups, `--openstick-api` runs `openstick_sim.sim_hotplug_loop` scoped to
that modem's `primary_port`, active SIM slot and connection UUID without
restarting `ModemManager`. It skips PIN-locked modems and transient `qmicli`
errors, bounds retries while a SIM stays absent, and omits ICCID values from
logs. `POST /api/sim/refresh` runs the same scoped operation (returning 409
when zero or multiple local modems are present, and failing if UIM power
cycling fails).

Enable network mode only on a dedicated Linux stick with an independent recovery
console. It requires root, NetworkManager, ModemManager, iproute2, sysctl, nftables,
dnsmasq and a USB management profile (`--lan usb0 --port 80`, default
`192.168.5.1/24`). Another default uplink blocks the switch. Changing the gadget
disconnects USB and requires a compatible gt service. A changed
USB profile blocks automatic restoration of the saved routes. In this case restart the
stick with network mode disabled and reconnect the original shared USB profile.

When started explicitly with `--openstick-netmode` alongside `--openstick-api`
(and `/etc/openstick-bridge/config.json` is present), `desktop/linux/net_mode.py`
applies the saved IPv4/IPv6 IP Passthrough (`bridge`) or `nat` configuration,
exposes `network_mode`, `usb_profile` and `usb0_stats` in `/api/status`, and
enables `GET`/`POST /api/network-mode` (`mode`, `usb_profile`, `reconnect`, plus
background job status on `GET`), and adds a USB network mode selector
(`nat` / `bridge`) in the `5gmodem Web` settings page via `POST /network-mode`.
During a USB interruption the page retries status reads only. A network mode switch
and a cell comparison cannot start while the other operation is running.
Without `--openstick-netmode`, `/api/network-mode` and `/network-mode`
return 404 and host routes, addresses and firewall rules are never modified.
Before changing network state, `net_mode.py` validates required tools, the
selected modem's active connected bearer and interface names, checks `nft` rules,
and rolls back addresses, default routes, `sysctl` values, `dnsmasq.conf` and
`nftables` tables if any step fails. If the carrier address changes while
`bridge` is active, switching to `nat` preserves the live cellular link,
keeps the active default route metric (or the saved metric if the route is missing),
cleans up stale `dnsmasq` and `nftables` state, and removes legacy bridge tables. Re-applying
`bridge` updates the saved baseline once the cellular interface holds the new
address. In `bridge` mode, `web.py` accepts the
leased passthrough client IP on `usb0` and the active bridge gateway `Host`/`Origin`
while keeping the socket bound to `usb0`.

On supported LTE devices, `/api/status` includes `qmi.rx_chains` with
one-based receiver numbers, RSRP and optional RSSI in dBm. The API reports
`qmi.txpower` in dBm during transmission and `qmi.bandwidth` in MHz when the
modem provides those measurements. The `temperatures` list names each sensor
and gives its reading in degrees Celsius. An integrated modem can report
the board's thermal zones separately from its own sensor.

The router reads supported and active bands from the same status response.
When changing LTE or 3G bands, it preserves the other selection and reads
the result back. If the bridge is busy or is still signing in, the next
page poll retries the read.

### Control an OpenWrt router over Ethernet or Wi-Fi

This optional connection works with one local modem per OpenWrt router.
Use a trusted home network. On the router, open Settings → Telemetry.
When no USB gadget is present, enable control over the local network
and select Pair device. Certificate generation uses openssl-util.
The router must have a stable private IPv4 address on its LAN interface.
The API listens on HTTPS port 9443 and checks that the client is a
neighbour on that interface. Keep this port off the public Internet.

On Linux, open Settings → Роутеры в локальной сети. Enter the router's
IPv4 address and the one-time code within two minutes. Only explicitly
paired addresses on a single directly connected network are considered.
The server stores the certificate and credentials separately from USB
pairings. A network change or a new certificate can require pairing again.
Use Forget on the computer and revoke access on the router to remove a pairing.

A paired controller can read messages, access the receiver location,
switch GPS on and off, and use band and AT controls when supported.
Set a Web password before sharing the dashboard. The LAN control link
does not make the computer's Ethernet or Wi-Fi connection a mobile uplink.

### Control an OpenWrt USB router from Linux

Both OpenWrt and Linux can act as the modem host or the controller. Use
5gmodem on both devices. The host needs one local modem,
a USB gadget interface with a stable private IPv4 gateway, and a working
clock. The controller needs an address on that link. A normal USB Ethernet
adapter alone does not provide a modem.

A paired Linux controller reads the host’s existing measurements and inbox.
On OpenWrt, non-ModemManager connections use the same local band and SMS
handlers as LuCI, including built-in modems. Linux hosts can also serve
direct QMI/MBIM and HiLink devices. Available controls depend on the
local driver. The USB API never changes the connection manager.

With current software on both devices, **Network → Compare LTE cells**
runs on the modem host. It requires a local driver that can read back the
lock. Choose up to six targets for a scan or one for a hold. The host
measures its own data connection and restores the previous band selection
after a scan. Keep a backup connection during tests. A modem restart may
interrupt service. Optional speed tests use about 6 MB per sample.

Closing the browser does not stop a job. Reopen Network on the paired
controller for progress and results, or choose **Stop and restore** to
release a hold. Keep the host powered and its service running. If the USB
link goes down, you can also stop the job from the host's own dashboard.
The controller does not need remote AT console access.

You can open the modem's own dashboard before pairing. Select the USB
device on the controller, go to **Modem → Modem access** (under **Ports
and interface** in LuCI), then choose **Open modem web interface**.
The new tab opens the stick's login page. Use the stick's own credentials.
HiLink devices open their built-in dashboard and do not need a pairing code.

The button serves the selected USB device over HTTP on a temporary local
port for ten minutes. Use it only on a trusted LAN. The controller does
not add routes or firewall rules. OpenWrt uses a separate instance of the stock
LuCI web server (`uhttpd`) and BusyBox. The router needs a private IPv4
address on `lan` and a browser on that subnet. Supported panels use HTTP on port 80 or 5gmodem Web
on port 8088. HTTPS-only dashboards need a direct connection.

1. On the modem host, sign in to LuCI or the Linux Web dashboard. Under
   **Settings → Telemetry**, enable **Allow modem control over USB**.
   A first-time OpenWrt host needs
   `openssl-util` for certificate creation, `uhttpd` with TLS, `mmcli`
   with JSON output for ModemManager only, `jsonfilter`, and the `fs` and `digest` ucode modules.
   The Linux host uses the native Web backend, OpenSSL and an unbridged
   USB gadget. Use a trusted local connection for both dashboards.
2. Select **Pair device**. Copy the full one-time code to **Modem →
   Modem access** on the controller and select **Pair device** there.
   On OpenWrt, look under the modem's port settings. The controller uses
   curl with HTTPS support and ucode. Pairing requires only this code.
   The host issues a separate credential for each controller.
3. The code includes a certificate fingerprint. It expires after two
   minutes or five incorrect attempts and can be used once. Both sides
   retain the pairing across reboots. Linux reconnects when the saved
   modem becomes available in a new Web session. After a manual disconnect
   select **Connect** on the **Modem** page. OpenWrt reconnects on the next
   modem poll. Neither needs another code.
4. To remove an authorization, select **Revoke access** next to its
   matching ID on the host. This invalidates existing API sessions. Use
   **Forget device** on the controller to remove its local key. To replace
   a device or change its USB gateway, revoke the old pairing first.

On Linux, consider setting a Web password on both devices. Anyone with
dashboard access can read SMS, control the modem and manage USB pairings.
The dedicated HTTPS API uses TCP 9443 and checks the USB link. The
OpenWrt listener also checks the physical bridge port when USB shares a
bridge with Wi-Fi. Public HTTP telemetry is optional. Only the authenticated
connection grants access to the inbox and network mode or band controls.
SMS sending and deletion are disabled on this listener.

The paired AT console accepts one printable AT command per request on a
verified channel. Both dashboards ask for confirmation before known risky
commands. API clients must provide their own confirmation before sending.
Linux uses a reserved port. OpenWrt uses the local queue on a verified
CCMNI CMUX channel. Setting `allow_at` to false disables that channel.
ModemManager requires explicit `allow_at` and command support.
Integrated remoteproc modems such as MSM8916 stay excluded.

Existing manual enrollments from `pair-router.py` continue to work under
**Manual API login**. Use code pairing for the USB AT console.
Treat private pairing files and device backups like
passwords. The optional HTTP OpenStick compatibility service described
above is independent of USB pairing.

### Run directly on Debian AI OpenStick

With a compatible LuCI checkout as described below, run
`python3 desktop/linux/web-stage.py <empty-output-directory>`. Copy the
contents to `/opt/5gmodem` on the stick. Keep the tree owned by root and
readable by the service account. Install the two systemd units from
`desktop/linux/` in the system unit directory. The services expect Python
3.9 or newer with the standard library, awk and system CA certificates.
A private Python runtime can be specified in both units.

```sh
systemctl daemon-reload
systemctl enable --now 5gmodem-radio.service 5gmodem-web.service
```

Open `http://<USB-panel-IP>:8088/` over the direct USB connection. The
service binds only to the USB address and interface. Use the existing
AI OpenStick login. Plain HTTP is intended for the private USB link only.
Do not forward this port. Sessions live in memory and expire after
30 minutes of inactivity. The password is only used for the login request.

The radio service requires an unused DATA6 control channel. The original
LTE service retains its own channel and the data connection. Administrator
sessions can request LTE measurements, SIM details and supported bands
through the local worker. The AT console requires the separate WWAN AT
device. GPS uses the Qualcomm location service on demand. A receiver can
be present without a position fix. The panel remains responsible for SMS,
USSD and network modes. When the panel only reports received messages,
read status is session-local. The timer starts when the session observes
a connection and the counters come from the LTE service.

### Shared web network tools

Settings persist in the web application's configuration directory on the
computer or the systemd state directory on the stick. Ping cards use ICMP
when available and fall back to HTTPS. Automatic checks run only while the
network page is open. Speed tests use the chosen download and upload
sources on the machine serving the page and start only on request.

The external address in the priority bar follows the default route.
The modem card requests its own interface separately. The optional lookup
for a missing country uses a local range table or sends the public
address to the selected service. For local lookup place the IPFire
Location range files in Tor CSV format (`geoip` and optionally `geoip6`)
beside `web_probes.py` or use the existing files under `/usr/share/tor`.
Keep their original data headers and attribution.
A failed lookup leaves the flag blank. Disable external IP in Settings to
stop these requests.

The priority indicators probe each visible default route on its own interface.
The result is cached for 15 seconds. The display never changes a route or
requests a reconnect.

### Optional USB layouts

Linux Web, the LCD bundle and the direct service package generate udev rules
from the [shared USB profiles](../../docs/subsystems/device-detection.md#shared-usb-layouts).
The files live under `desktop/linux/udev/` inside each bundle. Installing a
bundle alone leaves USB configurations unchanged. From a source checkout,
run `python3 -B usb_rules.py udev` in `desktop/linux` to generate the same files.

Choose one rule for the USB ID. For an HP lt4120 with ModemManager, use
`qmi` for the AT console or `mbim` for the built-in MBIM configuration.
QMI requires the kernel drivers `qmi_wwan` and `option`. The two rules share
a filename so changing modes replaces the previous selection. The factory
Compal RXM-G1 exposes MBIM without AT ports and only has an MBIM rule.
If the older
`89-almond-lcd-lt4120.rules` is installed, move it out of the rules directory
before enabling the generated rule.

```sh
mode=qmi
sudo install -m 0644 "udev/$mode/89-5gmodem-03f09d1d.rules" /etc/udev/rules.d/
sudo udevadm control --reload-rules
```

Reconnect the modem to apply the choice. This interrupts mobile data.
On the HP, ModemManager owns QMI, SMS and the first AT port. The Web service
needs permission to open the second port. 5gmodem verifies the USB layout,
udev assignment and ModemManager's ignored-port flag before opening it.
If the HP returns with only one Ethernet configuration, check whether
`cdc_ether` is binding before udev can select QMI. The rule only changes
autoload for the superseded Ethernet interface and leaves loaded drivers alone.

### Shared modem profiles

Register the device once in the [shared modem catalog](../../docs/subsystems/profiles.md).
Point to existing metric and band handlers when the commands match.
Both Linux Web and LCD staging copy the catalog, resolver and handlers.
Rebuild and deploy both targets after changing a profile. See
`test_profile_catalog.py` for the selection rules and `test_shared_profiles.py`
for synthetic replies.

The Linux adapter resolves the physical device through sysfs and uses
ModemManager for device access. When the manager permits AT queries, the
BusyBox runner can execute the same read-only profile with a restricted set
of query commands. When the manager declines, its native measurements and
supported controls remain available. Native band changes preserve groups
the user did not edit and check the returned selection. Vendor-only band
snapshots are read-only. Adding a new transport, a new vendor write operation
or an OpenWrt-specific dependency still requires adapter support.
The OpenStick panel and Android use their own transports.

Run `python3 desktop/linux/profile_audit.py` from the checkout to compare
read-only profile results with the OpenWrt fixtures. Missing transports,
privileged configuration commands and vendor write paths need separate
hardware tests. The Modem page displays the actual MM primary port type.
NetworkManager and MM own Linux connections by default. The experimental
direct USB paths above use Linux tools. QMI data framing follows the
kernel driver and must match the modem. The OpenWrt netifd scripts for
ATC, XMM and shared MBIM with MM (`mbimp`) still require platform adapters.

Shared data include `apn.list`, `providers.tsv`, `lte-earfcn.tsv`,
`qmi-lte-cells.awk` and `signal-percent.awk`. The HP profile declares its
MBIM probes and sensor names. Device-independent conversions belong in the
shared parsers.
Use `label` in the catalog for a device name and `model_alias` in OpenWrt
`lib.sh` for general string normalization. The Linux
adapter applies those rules once per model and device ID before it publishes
the snapshot. It retains the full reported model for selecting band profiles.
Web, GTK and the LCD watchdog share the same measurement pipeline. When the
watchdog runs, it owns periodic ModemManager reads, profile probes, dialling
and recovery. LCD reads the display state and sends user actions to the
owner. Local clients running as the same user receive the owner’s current
in-memory snapshots via a private read-only Unix socket. A stale snapshot
or an empty list clears the UI. With older watchdogs the client can merge
an atomic `radio.json` after checking freshness and modem identity.
On Almond+ with Web running, the LCD can also display a HiLink, hybrid
ZTE or USB router when there is no ModemManager device. Web owns the USB
panel and passes only display fields to the LCD. The LCD checks the USB
device number and discards readings after 25 seconds. Use Web for band
selection and messaging on these devices. ModemManager dialling and SMS
polling stay disabled for the USB panel.
The web UI uses the LuCI command and configuration contracts. Public
telemetry stays separate from authenticated operations and SIM identity.

## What the desktop app can do

- Internet priority discovers Ethernet, Wi-Fi, modems and other interfaces.
  The settings gear controls visibility. For active NetworkManager default
  routes, use the priority cards or enter a metric for IPv4 or IPv6 in the
  settings dialog. This updates the live connection and leaves the saved
  profile intact. WAN ports, modem links and active Wi-Fi clients appear by
  default. A LAN port needs an active default route. A local management
  address alone leaves the port in the visibility settings. A failed
  reachability check changes the indicator and keeps the card visible.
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

On the Almond+ Debian test image, the HP lt4120 can enumerate as USB Ethernet.
See [Optional USB layouts](#optional-usb-layouts) to select QMI or MBIM.
With Debian's `libqmi-utils` installed, the backend can read the current
LT4120 LTE band and cell data through the active MBIM or QMI proxy.
With libqmi available it also queries the LT4120's two power amplifier sensors
through QMI TS on that proxy. The warmer of the two is published as the modem
temperature. The firmware's `modem_bcl_warning` indicator is excluded.

The service replaces `/tmp/5gmodem/tele.json` atomically for the existing LCD
widgets. A confirmed unplug writes an empty object. Display-only state and
local SMS are kept separately under `/run/5gmodem-lcd`.
Only reported values from the shared telemetry format are published. Traffic
rates are bytes per second, derived from two samples of the same bearer link.
