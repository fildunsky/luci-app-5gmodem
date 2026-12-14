import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from test_runtime_audit import function


SCRIPT = Path(__file__).resolve().parents[2] / "root/usr/share/5gmodem/usbmode-fix.sh"


class UsbmodeFixTest(unittest.TestCase):
    def test_auto_prefers_mm_only_for_the_matching_lt4220_qmi_port(self):
        source = SCRIPT.with_name("mkiface.sh").read_text()
        start = source.index('\ncase "$REQ" in\n\tauto|"")\n\t\t_mki_saved=')
        end = source.index('\n\t\telif soc_modem_node', start)
        select = source[start:end].replace("/lib/netifd/proto", "$HANDLERS")
        for request, saved, port, installed, expected in (
            ("auto", "", "/dev/cdc-wdm0", True, "modemmanager"),
            ("auto", "", "/dev/cdc-wdm1", True, "qmi"),
            ("auto", "", "", True, "qmi"),
            ("auto", "", "/dev/cdc-wdm0", False, "qmi"),
            ("auto", "qmi", "/dev/cdc-wdm0", True, "qmi"),
            ("qmi", "", "/dev/cdc-wdm0", True, "qmi"),
        ):
            with self.subTest(request=request, saved=saved, port=port, installed=installed), \
                    tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                (root / "qmi.sh").touch()
                if installed:
                    (root / "modemmanager.sh").touch()
                stub = root / "mmcli"
                stub.touch(mode=0o755)
                result = subprocess.run(
                    ["sh", "-c", '''
uci() { printf '%s' "$SAVED"; }
lt4220_legacy_qmi_port() { printf '%s' "$PORT"; }
logger() { :; }
DEV=/dev/cdc-wdm0 DRV=qmi_wwan AMP=1-1
''' + select + '\nelse PROTO=qmi; fi ;;\n*) PROTO=$REQ ;;\nesac\nprintf "%s\\n" "$PROTO"'],
                    capture_output=True, text=True, check=True,
                    env={**os.environ, "HANDLERS": tmp, "SAVED": saved, "REQ": request, "PORT": port,
                         "PATH": f"{tmp}:{os.environ['PATH']}"},
                )
                self.assertEqual(result.stdout.strip(), expected)

    def test_lt4220_mm_qmi_requires_the_configured_device_and_qmi_driver(self):
        source = "\n".join(function(name, "lib.sh") for name in
                           ("lt4220_legacy_qmi_port", "lt4220_mm_qmi_port"))
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            node = root / "1-1"
            node.mkdir()
            (node / "idVendor").write_text("03f0\n")
            (node / "idProduct").write_text("0857\n")
            (node / "bConfigurationValue").write_text("1\n")
            (node / "bNumConfigurations").write_text("1\n")
            iface = root / "1-1:1.1"
            (iface / "usbmisc/cdc-wdm0").mkdir(parents=True)
            (root / "cdc-wdm0").symlink_to("/dev/null")
            driver = iface / "driver"
            script = source.replace("/sys/bus/usb/devices/", f"{root}/").replace("/dev/", f"{root}/")
            script += '''
uci() {
    case "$3" in
        network.modem.device) printf '%s\\n' "$DEVICE" ;;
        network.modem.proto) printf '%s\\n' "$PROTO" ;;
    esac
}
lt4220_mm_qmi_port 1-1 modem
'''
            for device, proto, binding, matched in (
                (node, "modemmanager", "qmi_wwan", True),
                (root, "modemmanager", "qmi_wwan", False),
                (node, "modemmanager", "cdc_mbim", False),
                (node, "qmi", "qmi_wwan", False),
            ):
                with self.subTest(device=device, proto=proto, binding=binding):
                    driver.symlink_to(binding)
                    result = subprocess.run(["sh", "-c", script], capture_output=True, text=True,
                                            env={**os.environ, "DEVICE": str(device), "PROTO": proto})
                    driver.unlink()
                    self.assertEqual((result.returncode, result.stdout.strip()),
                                     (0, str(root / "cdc-wdm0")) if matched else (1, ""))

    def test_lt4220_qmi_fallback_uses_its_own_control_port(self):
        source = function("lt4220_qmi_port", "lib.sh")
        for product, count, proto, port, matched in (
            ("0857", 1, "qmi", 0, True),
            ("0857", 1, "qmiraw", 0, True),
            ("0857", 1, "qmi", 1, False),
            ("0857", 3, "qmi", 0, False),
            ("0857", 1, "modemmanager", 0, False),
            ("0a57", 1, "qmi", 0, False),
        ):
            with self.subTest(product=product, count=count, proto=proto, port=port), \
                    tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                node = root / "1-1"
                node.mkdir()
                (node / "idVendor").write_text("03f0\n")
                (node / "idProduct").write_text(product + "\n")
                (node / "bNumConfigurations").write_text(f"{count}\n")
                (root / "1-1:1.1/usbmisc/cdc-wdm0").mkdir(parents=True)
                for number in (0, 1):
                    (root / f"cdc-wdm{number}").symlink_to("/dev/null")
                script = source.replace("/sys/bus/usb/devices/", f"{root}/").replace("/dev/", f"{root}/")
                script += '''
uci() {
    case "$3" in
        network.modem.device) printf '%s\\n' "$WDM" ;;
        network.modem.proto) printf '%s\\n' "$PROTO" ;;
    esac
}
lt4220_qmi_port 1-1 modem
'''
                wdm = str(root / f"cdc-wdm{port}")
                result = subprocess.run(["sh", "-c", script], capture_output=True, text=True,
                                        env={**os.environ, "WDM": wdm, "PROTO": proto})
                self.assertEqual((result.returncode, result.stdout.strip()),
                                 (0, wdm) if matched else (1, ""))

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
                (root / "modem").symlink_to(SCRIPT.parent / "modem")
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
