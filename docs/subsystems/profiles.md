# Shared modem profiles

Start in [modem/catalog.tsv](../../luci-app-5gmodem/root/usr/share/5gmodem/modem/catalog.tsv).
OpenWrt and Linux use the same [resolver](../../luci-app-5gmodem/root/usr/share/5gmodem/modem/resolve.awk).
Each row has three tab-separated columns. The first is a physical key, the second is a condition
or `-`, and the third contains space-separated `name=value` pairs.

Run `python3 luci-app-5gmodem/tools/profile-list.py` from the repository root
for a Markdown table of physical IDs and conditional rules. It omits vendor
defaults and keeps separate rows for variants sharing one ID.

## USB serial roles

Put `at_layout` on the unconditional physical USB row only. Each character
represents one USB interface starting at zero, regardless of tty numbering.
`C` and `N` identify network control and data, `A` is the primary AT port,
`M` is the secondary modem port, `Q` is QCDM, `D` is other diagnostics,
`G` is GPS, `L` is logging and `X` leaves an interface unassigned.
For example, EC200A uses `CNDAM` with AT on interface 3.

The selector checks the active configuration, interface count and USB classes.
If they differ, OpenWrt keeps its existing search order and Linux supplies no
udev hints. Check the actual composition before reusing a layout across IDs.
The modem parser alias alone does not determine the serial roles.

Two descriptor-based rules handle OEM layouts with service ports.
`FOX` requires seven functions, with AT on interface 2 (`ff/ff/40`),
GPS on 4 (`ff/ff/60`), diagnostics on 5 (`ff/ff/30`) and ADB on
6 (`ff/42/01`). Other compositions retain their existing selection rules.
`FOX2` restricts `1e2d:00b3` to interface 2 with the AT descriptor even
during partial enumeration. If that descriptor is missing, no port is
eligible. On a match, AT, SMS and USSD share the command port. The
global shared-port preference stays unchanged.

## Adding a device

For a new ID with the same commands as an existing modem, point to the existing
metric and band handlers. This synthetic example also restricts direct QMI band access.

```tsv
usb/00000000	-	metrics=usb/0e8d7127 bands=0e8d7127
usb/00000000	proto=qmi|qmiraw,owner=direct	nas_access=read
```

Use lowercase `usb/<vidpid>`, `pci/<vendoriddeviceid>` (eight hex digits, optionally followed
by `_<subsystem_vendor>`), or `soc/<id>`. Put generic `vendor/<vid>` rules first.
A matching row overrides only its own fields. Place narrower rules after broader
ones. An alias borrows a parser. Verify the USB layout separately on the physical
device before declaring any configuration, driver, or port assignment.

A new command family needs its own handler under `modem/` or `modemband/`.
A new transport needs an adapter on each platform that will use it. Both Linux
bundles and the direct service include the shared files at build time. Rebuild
the installed copies when the catalog changes.

## Selection

- A comma joins requirements. A vertical bar lists alternatives within one requirement.
  `product` matches the exact USB product string. `model` matches a normalized model
  fragment and `firmware` matches a normalized revision prefix. Keep the original
  model available even when `label` shortens the display name. Underscores in
  `label` represent spaces. `generic_label` handles generic USB descriptors on OpenWrt.
- Use `family` for boards sharing an ID. For example, `usb/05c690d5` can be a
  Compal or a Foxconn. A scoped hardware probe takes precedence over text hints.
  Bind the probe to the target USB path and its own ports.
- `proto` describes the transport. `owner` is `mm` or `direct`. An MBIM device
  managed by ModemManager matches `proto=mbim,owner=mm`. OpenWrt maps `mbimp`
  to the same pair. A missing physical driver leaves the protocol unknown.
- `variants` lists the suffixes of regional band files. Use the complete model
  or USB product, then the firmware prefix to distinguish similar names.
  An ambiguous short name such as `EP06` alone cannot select a regional mask.
  A short name with a single matching region can use it when the firmware
  is unavailable and there is no generic handler. A verified generic handler
  remains available through `bands`. Use `base_variant` when the unsuffixed file
  belongs to one specific region, as on RM500U-CNV. Only catalog literals
  select variant files.
- `exact_vendor=ZTE` restricts variant matching to a full normalized model
  with an optional vendor prefix. An explicit model takes precedence over
  the USB product. Firmware and suffix matching are disabled for this row.
- OpenWrt performs extra AT identification only for unresolved variants after the
  port and owner checks. A failed query leaves those controls unavailable.
  The Linux adapter uses identity data already reported by the owner.

## Capability and ownership rules

| Fields | Purpose |
| --- | --- |
| `metrics`, `bands` | Select a handler relative to `modem/` or `modemband/`. Exact local legacy files remain usable. |
| `prefer`, `mm_only`, `mm_at` | Guide OpenWrt automatic setup, prevent unsafe direct fallback, and limit polling to a reserved AT channel on sensitive models. |
| `band_via`, `band_access`, `band_fallback`, `nas_access`, `mode_via` | Select a control method, restrict writes, and allow verified exceptions such as read-only QMI fallback on the lt4220. |
| `band_recovery=wds` | On direct QMI, recheck the active netifd clients after a live band or mode write. Only a repeated disconnect on every client permits a targeted reconnect. |
| `repair`, `fibocom`, `xmm_switch` | Select the recovery owner, Fibocom dialer family and supported XMM switches. |
| `usbmode_fix`, `fcc`, `carrier_note` | Select existing USB corrections, ModemManager initialization and diagnostic hints. Installation reads only unconditional USB IDs. |
| `slots`, `esim`, `esim_reset`, `sms_if`, `cnmi`, `ussd`, `gps` | Describe SIM and radio quirks. Native Linux operations also require a working provider for the requested function. |
| `mm_gsv` | Enable the QMI LOC workaround for missing satellite reports on a tested ModemManager profile. |
| `mm_wwan_nas` | Read LTE band and cell data through the active QMI proxy on a ModemManager WWAN port. |
| `web`, `web_debug`, `web_radio`, `usb_at`, `usb_mode`, `usb_bands`, `usb_sms` | Select USB Ethernet and panel behavior, including hybrid sticks and optional product guards. Live driver, API and port checks still apply. |
| `web_login`, `web_account` | Select factory or manual sign-in. An exact model name in `web_account` identifies an optional shared account preference for that model in Linux Web. Keep passwords out of the catalog. |
| `tether=router` | Mark a USB gadget vendor for router detection. Linux requires a valid 5gmodem telemetry response on the USB link before showing a modem. |
| `driver`, `newid`, `data`, `adb`, `coldplug`, `debug_ports`, `PROFILE_USB_*`, `PROFILE_QMI_AT_CONFIG` | Describe driver binding and [physical USB layouts](device-detection.md#shared-usb-layouts). |
| `PROFILE_MBIM_NAS`, `PROFILE_TS_SENSORS`, `PROFILE_IDLE_MBIM_RESET` | Enable specific measurements or recovery paths after runtime checks. |

The platform adapter checks who owns the device before polling or changing it.
OpenWrt retains the existing per-interface ModemManager exclusion policy and
explicit user overrides. Linux requires an exclusion or a per-device lease for
direct access. ModemManager reports its native writable bands dynamically.
Linux uses vendor AT profiles for read-only measurements and band snapshots.

## Offline verification

Run these commands from the checkout with BusyBox and the Linux test dependencies installed.

```sh
python3 -B -m unittest discover -s desktop/linux -p test_profile_catalog.py
python3 -B desktop/linux/profile_audit.py
sh luci-app-5gmodem/tools/profile-smoke/run.sh
```

The catalog tests check references in both directions, compare shell and Linux
selection, and exercise ambiguous devices, blocked ports and ownership changes.
Add a synthetic case for each new condition. Verify writes, reconnects and
hardware-specific USB transitions on a suitable device before claiming hardware support.
