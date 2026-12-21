#!/usr/bin/python3
"""Include the native 5gmodem page and its runtime in an Almond Debian LCD bundle."""

import argparse
from pathlib import Path
import runpy
import shutil
import subprocess
from profile_catalog import stage_profiles


SOURCE = Path(__file__).resolve().parent
ROOT = SOURCE.parents[1]
RADIO_DATA = Path("luci-app-5gmodem/root/usr/share/5gmodem")
BACKEND = (
    "almond-launcher.sh", "almond-watchdog.py", "almond_backend.py", "telemetry.py",
    "almond-lcd.py", "almond_sms.py", "android_details.py", "features.py", "uplink_health.py", "mm_outbox.py", "modem.py", "radio_common.py", "qmi_thermal.py",
    "connection.py", "serial_at.py", "usb_rules.py", "direct_client.py", "profile_catalog.py", "profile_probes.py", "profile_runtime.py", "profile-run.sh", "profile_bands.py", "modem_snapshot.py", "sms_common.py",
    "web_modems.py", "usb_at.py", "usb_sms.py", "web_net.py", "web-profile.sh",
)


def stage(output):
    output = Path(output)
    ui = output / "ui.uc"
    integrate = runpy.run_path(str(SOURCE / "almond-integrate.py"))["patch"]
    integrated = integrate(ui.read_text())
    artwork = subprocess.check_output(["/usr/bin/python3", "-B", str(SOURCE / "almond-operator-icons.py")])
    target = output / "5gmodem"
    backend = target / "desktop/linux"
    data = target / RADIO_DATA
    backend.mkdir(parents=True, exist_ok=True)
    data.mkdir(parents=True, exist_ok=True)
    for name in BACKEND:
        shutil.copy2(SOURCE / name, backend / name)
    stage_profiles(data, udev=backend / "udev")
    shutil.copy2(SOURCE / "almond-modem-page.uc", output / "5gmodem-page.uc")
    (output / "5gmodem-operators.json").write_bytes(artwork)
    ui.write_text(integrated)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, help="Debian LCD bundle containing the generated ui.uc")
    stage(parser.parse_args().output)
