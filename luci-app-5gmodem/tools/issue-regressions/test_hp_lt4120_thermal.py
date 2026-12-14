import os
from pathlib import Path
import subprocess
import tempfile
import time
import unittest


PROFILE = Path(__file__).resolve().parents[2] / "root/usr/share/5gmodem/modem/usb/03f09d1d"


class Lt4120TemperatureTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.port = self.root / "cdc-wdm0"
        self.port.symlink_to("/dev/null")
        (self.root / "hp-thermal.uc").touch()
        self.profile = self.root / "profile"
        self.profile.write_text(PROFILE.read_text().replace("/dev/cdc-wdm", str(self.root / "cdc-wdm"))
                                .replace('"/tmp/5gmodem/hp_thermal_', '"$FIXTURE/hp_thermal_'))
        switch = self.root / "modemswitch.sh"
        switch.write_text('#!/bin/sh\n[ "$1:$2" = wdm:1-1 ] && printf "%s\\n" "$FIXTURE/cdc-wdm0"\n')
        switch.chmod(0o755)
        self.calls = self.root / "calls"
        self.cache = self.root / "hp_thermal_test"
        self.settings = {"PROTO": "modemmanager", "FREE": "yes", "DRIVER": "cdc_mbim",
                         "PROXY": "yes", "DEVNUM": "5", "NOW": "100", "MEASURED": "28",
                         "SOCAT": "yes", "UCODE_FS": "yes"}

    def poll(self):
        shell = r'''
_catalog_dir=$CAT_DIR
. "$_catalog_dir/catalog.sh"
profile_metrics usb/03f09d1d "" "" mbim mm || exit 1
RES=$FIXTURE
_POLL_AM=1-1
_MKEY=test
DEVICE=
_qmi_target_iface() { printf 'mobile'; }
uci() { [ "$3" = network.mobile.proto ] && printf '%s' "$PROTO"; }
qmi_channel_free() { [ "$FREE" = yes ]; }
proto_in() { [ "$1" = mm ] && { [ "$2" = modemmanager ] || [ "$2" = mbimp ]; }; }
readlink() { printf '/sys/bus/usb/drivers/%s\n' "$DRIVER"; }
awk() { [ "$PROXY" = yes ]; }
cat() { printf '%s\n' "$DEVNUM"; }
uptime_s() { printf '%s\n' "$NOW"; }
command() {
    if [ "$1:$2" = "-v:socat" ] && [ "$SOCAT" = no ]; then return 1; fi
    builtin command "$@"
}
ucode_fs_available() { [ "$UCODE_FS" = yes ]; }
socat() {
    [ "$1:$2:$3" = "-T:3:ABSTRACT-CONNECT:mbim-proxy" ] || return 1
    [ "$4" = "EXEC:/usr/bin/ucode $FIXTURE/hp-thermal.uc $FIXTURE/cdc-wdm0" ] || return 1
    printf '%s\n' "$MEASURED" >> "$FIXTURE/calls"
    [ "$MEASURED" != fail ] && printf '%s\n' "$MEASURED" >&2
}
. "$FIXTURE/profile"
printf '%s' "$TEMP"
'''
        return subprocess.check_output(["bash", "-c", shell], text=True,
                                       env={**os.environ, "FIXTURE": str(self.root), "CAT_DIR": str(PROFILE.parents[1]), **self.settings})

    def wait_cache(self, expected):
        for _ in range(50):
            if self.cache.exists() and self.cache.read_text().strip() == expected:
                return
            time.sleep(0.01)
        self.fail(f"Probe did not publish {expected!r}")

    def test_full_connector_without_socat_uses_mbim_and_profile_sensors(self):
        self.settings["SOCAT"] = "no"
        (self.root / "hp-qmi-connect.sh").write_text(
            'test "$1:$2:$3" = "$FIXTURE/cdc-wdm0:mbim-proxy:pa,pa_1" || exit 1\n'
            'echo 31 >&2\n')
        self.assertEqual(self.poll(), "")
        self.wait_cache("100 5 31")
        self.assertEqual(self.poll(), "31 &deg;C")
        self.assertFalse(self.calls.exists())

    def test_unavailable_native_arch_still_allows_existing_socat(self):
        (self.root / "hp-qmi-connect.sh").write_text('exit 127\n')
        self.assertEqual(self.poll(), "")
        self.wait_cache("100 5 28")
        self.assertEqual(self.calls.read_text().splitlines(), ["28"])

    def test_reads_without_an_at_port_and_reuses_the_fresh_sample(self):
        self.assertEqual(self.poll(), "")
        self.wait_cache("100 5 28")
        self.assertEqual(self.poll(), "28 &deg;C")
        self.assertEqual(self.calls.read_text().splitlines(), ["28"])
        self.settings.update(DEVNUM="6", NOW="101", MEASURED="30")
        self.assertEqual(self.poll(), "")
        self.wait_cache("101 6 30")
        self.assertEqual(self.poll(), "30 &deg;C")

    def test_never_reads_from_a_direct_connection_or_without_a_proxy(self):
        for key, value in (("PROTO", "mbim"), ("PROTO", "qmi"), ("FREE", "no"),
                           ("PROXY", "no"), ("DRIVER", "qmi_wwan")):
            with self.subTest(key=key, value=value):
                original = self.settings[key]
                self.settings[key] = value
                self.assertEqual(self.poll(), "")
                self.assertFalse(self.calls.exists())
                self.settings[key] = original

    def test_failure_drops_an_expired_value_and_backs_off(self):
        self.cache.write_text("60 5 28\n")
        self.settings.update(MEASURED="fail", PROTO="mbimp")
        self.assertEqual(self.poll(), "")
        self.wait_cache("100 5 -")
        self.settings["NOW"] = "190"
        self.assertEqual(self.poll(), "")
        self.assertEqual(self.calls.read_text().splitlines(), ["fail"])

    def test_lite_without_the_reader_never_launches_the_probe(self):
        (self.root / "hp-thermal.uc").unlink()
        self.assertEqual(self.poll(), "")
        self.assertFalse(self.calls.exists())

    def test_missing_optional_tools_skip_the_probe(self):
        for key in ("SOCAT", "UCODE_FS"):
            with self.subTest(key=key):
                self.settings[key] = "no"
                self.assertEqual(self.poll(), "")
                self.assertFalse(self.calls.exists())
                self.assertFalse(self.cache.exists())
                self.settings[key] = "yes"


if __name__ == "__main__":
    unittest.main()
