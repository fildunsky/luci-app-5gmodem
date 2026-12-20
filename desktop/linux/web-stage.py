#!/usr/bin/python3
"""Stage a standalone USB server with local, version-matched LuCI assets."""
from argparse import ArgumentParser
import json
from pathlib import Path
from shutil import copyfile
from diagnostics import version
from profile_catalog import stage_profiles
from luci_host import ASSET_TYPES, ROOT, MENU, STATIC, TEMPLATES, checkout, russian_catalog


def stage(destination, source, linux=False):
    def copy(src, path=None):
        target = destination / (path or src.relative_to(ROOT))
        target.parent.mkdir(parents=True, exist_ok=True)
        copyfile(src, target)

    def assets(folder, dest):
        for file in folder.rglob("*"):
            if file.is_file() and file.suffix in ASSET_TYPES:
                copy(file, dest / file.relative_to(folder))

    here = Path(__file__).resolve().parent
    for name in ("web.py", "web_update.py", "service_cards.py", "diagnostics.py", "diagnostic_system.py", "uplink_health.py", "web_access.py", "usb_pair.py", "web_net.py", "web_peer.py", "openstick.py", "luci_host.py", "web.html", "web.css",
                 "5gmodem-radio.service", "openstick_radio.py", "openstick_qmi.py", "openstick_loc.py", "qmi_bands.py",
                 "radio_common.py", "web_probes.py", "web_widgets.py", "telemetry.py", "web_telemetry.py",
                 "web.js", "5gmodem.svg", "5gmodem-web.service"):
        copy(here / name)
    (destination / "desktop/linux/build-version").write_text("PKG_VERSION:=" + version() + "\n")
    if linux:
        for name in ("modem.py", "modem_snapshot.py", "sms_common.py", "web_modems.py", "usb_window.py", "usb_at.py", "usb_sms.py", "web-profile.sh",
                     "android_details.py", "features.py", "mm_outbox.py", "luci_adapter.py", "openstick_api.py",
                     "openstick_sim.py", "net_mode.py",
                     "connection.py", "dialer.py", "direct_client.py", "direct_link.py", "direct_radio.py", "direct_fibocom.py", "direct_bands.py",
                     "direct_sms.py", "direct_ussd.py", "serial_at.py", "usb_rules.py",
                     "linux_esim.py", "profile_catalog.py", "profile_probes.py", "profile_runtime.py", "profile-run.sh", "profile_bands.py", "qmi_thermal.py", "5gmodem-web.init"):
            copy(here / name)
        resources = Path("luci-app-5gmodem/root/usr/share/5gmodem")
        stage_profiles(destination / resources, udev=destination / here.relative_to(ROOT) / 'udev')
        copy(ROOT / resources / "usb-window.html")
        copy(ROOT / "luci-app-5gmodem/root/etc/config/5gmodem")
    copy(MENU)
    for name in ("apn.list", "operator-brands.list", "operator-brand.awk", "lte-earfcn.tsv", "signal-percent.awk", "speedtest-probes.awk",
                 "licenses/TwemojiCountryFlags.txt"):
        copy(ROOT / "luci-app-5gmodem/root/usr/share/5gmodem" / name)
    for name in ("ussdcodes.user", "phonebook.user", "atcmmds.user", "atcmmds/generic.user", "atcmmds/qualcomm.user"):
        copy(TEMPLATES / name)
    catalog = {k: v for k, v in russian_catalog().items() if isinstance(k, str) and k}
    if not catalog:
        raise SystemExit("Install gettext to compile the Russian translation.")
    (destination / "desktop/linux/catalog.json").write_text(json.dumps(catalog, ensure_ascii=False))
    assets(STATIC, STATIC.relative_to(ROOT))
    for file in STATIC.rglob("*"):
        if file.is_file():
            path = file.relative_to(ROOT)
            if file.suffix not in ASSET_TYPES or (destination / path).read_bytes() != file.read_bytes():
                raise ValueError(f"Web assets differ from LuCI: {path}")
    for part in ("modules/luci-base", "themes/luci-theme-bootstrap"):
        path = Path(part) / "htdocs/luci-static"
        assets(source / path, Path("desktop/vendor/luci") / path)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--luci-source")
    parser.add_argument("--linux", action="store_true", help="Include ModemManager and native Linux profiles")
    options = parser.parse_args()
    stage(options.directory, checkout(options.luci_source), options.linux)
