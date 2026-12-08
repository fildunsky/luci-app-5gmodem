import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


SCRIPT = Path(__file__).resolve().parents[2] / "root/usr/share/5gmodem/usbmode-fix.sh"


class UsbmodeFixTest(unittest.TestCase):
    def test_lt4220_rule_is_removed_before_detection_without_switching_usb(self):
        for usbmode_config, arguments, removed in (
            (0, [], True),
            (0, ["03f0:0857"], True),
            (3, [], False),
            (3, ["03f0:0857"], False),
        ):
            with self.subTest(config=usbmode_config, arguments=arguments), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                config = root / "usb-mode.json"
                devices = {
                    "03f0:0857": {"*": {"msg": [], "config": usbmode_config}},
                    "1234:5678": {"*": {"msg": [1], "config": 2}},
                }
                config.write_text(json.dumps({"devices": devices}, indent=2) + "\n")
                usb = root / "bus/1-1"
                usb.mkdir(parents=True)
                (usb / "idVendor").write_text("03f0\n")
                (usb / "idProduct").write_text("0857\n")
                (usb / "bConfigurationValue").write_text("2\n")
                (usb / "bNumConfigurations").write_text("3\n")
                script = root / SCRIPT.name
                script.write_text(SCRIPT.read_text().replace("/etc/usb-mode.json", str(config))
                                  .replace("/sys/bus/usb/devices", str(usb.parent))
                                  .replace("/tmp/5gmodem", str(root))
                                  .replace("/usr/share/5gmodem", str(root)))
                for name, source in {
                    "listmodems.sh": "#!/bin/sh\nprintf '[]\\n'\n",
                    "logger": "#!/bin/sh\nexit 0\n",
                    "jsonfilter": f"#!{sys.executable}\n" + """
import json, sys
args = sys.argv[1:]
if args[:1] == ['-i']:
    with open(args[1]) as source:
        devices = json.load(source)['devices']
    if args[-1] == '@.devices':
        print(json.dumps(devices))
    else:
        try:
            print(devices['03f0:0857']['*']['config'])
        except KeyError:
            sys.exit(1)
""",
                }.items():
                    tool = root / name
                    tool.write_text(source)
                    tool.chmod(0o755)
                subprocess.run(["sh", str(script), *arguments], check=True,
                               env={**os.environ, "PATH": f"{root}:{os.environ['PATH']}"})
                if removed:
                    self.assertEqual(json.loads((root / "usb-mode.json.5gmodem-bak").read_text())["devices"], devices)
                    del devices["03f0:0857"]
                self.assertEqual(json.loads(config.read_text())["devices"], devices)
                self.assertEqual((usb / "bConfigurationValue").read_text(), "2\n")

    def test_selects_mbim_only_from_an_unused_ethernet_composition(self):
        source = SCRIPT.with_name("usbports.sh").read_text().rsplit('\ncase "$1" in', 1)[0]
        for config, count, driver, rule, flags, expected in (
            (2, 3, True, "", "", 3),
            (2, 3, True, "", "0x1002", 3),
            (2, 3, True, "", "0x1003", 2),
            (2, 3, True, "custom rule", "", 2),
            (2, 3, False, "", "", 2),
            (2, 2, True, "", "", 2),
            (1, 3, True, "", "", 1),
            (3, 3, True, "", "", 3),
        ):
            with self.subTest(config=config, count=count, driver=driver, rule=rule, flags=flags), \
                    tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                node = root / "1-1"
                node.mkdir()
                (node / "bConfigurationValue").write_text(f"{config}\n")
                (node / "bNumConfigurations").write_text(f"{count}\n")
                iface = root / "1-1:2.0"
                iface.mkdir()
                (iface / "bInterfaceClass").write_text("02\n")
                (iface / "bInterfaceSubClass").write_text("06\n")
                if flags:
                    net = iface / "net/usb0"
                    net.mkdir(parents=True)
                    (net / "flags").write_text(flags + "\n")
                if driver:
                    (root / "cdc_mbim").mkdir()
                (root / "usb-mode.json").touch()
                shell = (source.replace("/tmp/5gmodem", tmp)
                         .replace("/sys/bus/usb/drivers/cdc_mbim", str(root / "cdc_mbim"))
                         .replace("/etc/usb-mode.json", str(root / "usb-mode.json")))
                subprocess.run(
                    ["sh", "-c", shell + '\nlogger() { :; }\njsonfilter() { printf "%s" "$RULE"; }\n'
                     'lt4220_select_mbim "$1"', "test", str(node)],
                    env={**os.environ, "RULE": rule}, check=True,
                )
                self.assertEqual((node / "bConfigurationValue").read_text(), f"{expected}\n")

    def test_only_the_lt4220_mbim_control_port_is_accepted_without_at(self):
        source = SCRIPT.with_name("5gmodem.sh").read_text()
        start = source.index("lt4220_mbim_port() {")
        function = source[start:source.index("\n}\n", start) + 3]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            node = root / "usb/1-1"
            wdm = root / "usb/1-1:3.0/usbmisc/cdc-wdm0"
            node.mkdir(parents=True)
            wdm.mkdir(parents=True)
            (root / "dev").mkdir()
            (root / "dev/cdc-wdm0").symlink_to("/dev/null")
            (node / "idVendor").write_text("03f0\n")
            (node / "idProduct").write_text("0857\n")
            (node / "bConfigurationValue").write_text("3\n")
            driver = wdm.parent.parent / "driver"
            driver.symlink_to("../../drivers/cdc_mbim")
            shell = (function.replace("/sys/bus/usb/devices/", str(root / "usb") + "/")
                     .replace("/dev/", str(root / "dev") + "/") + '\nlt4220_mbim_port "$1"')
            def poll():
                return subprocess.run(["sh", "-c", shell, "test", "1-1"], capture_output=True, text=True)
            self.assertEqual(poll().stdout.strip(), str(root / "dev/cdc-wdm0"))
            driver.unlink()
            driver.symlink_to("../../drivers/qmi_wwan")
            self.assertEqual(poll().returncode, 1)
            driver.unlink()
            driver.symlink_to("../../drivers/cdc_mbim")
            (node / "idProduct").write_text("9d1d\n")
            self.assertEqual(poll().returncode, 1)


if __name__ == "__main__":
    unittest.main()
