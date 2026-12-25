#!/usr/bin/python3
"""Build a local, opt-in systemd owner. The UI continues running as the user."""
from argparse import ArgumentParser
from pathlib import Path
from shutil import copyfile, copy2
from subprocess import run
from tempfile import TemporaryDirectory

from profile_catalog import stage_profiles
from radio_common import RES, recovery_ids
from usb_rules import at_hints

HERE = Path(__file__).resolve().parent
MODULES = """direct_service direct_link direct_radio direct_fibocom direct_sms direct_ussd direct_client direct_bands mm_observer
             connection serial_at usb_rules radio_common profile_probes profile_catalog profile_runtime profile_bands qmi_bands qmi_thermal
             modem modem_snapshot sms_common android_details telemetry web_modems usb_at usb_sms web_net""".split()


def stage(root):
    lib = root / 'usr/lib/5gmodem-direct'
    dest = lib / 'desktop/linux'
    dest.mkdir(parents=True)
    for name in MODULES:
        copyfile(HERE / (name + '.py'), dest / (name + '.py'))
    copyfile(HERE / 'profile-run.sh', dest / 'profile-run.sh')
    stage_profiles(lib / 'luci-app-5gmodem/root/usr/share/5gmodem', udev=dest / 'udev')
    unit = '5gmodem-direct@.service'
    units = root / 'usr/lib/systemd/system'
    units.mkdir(parents=True)
    copyfile(HERE / unit, units / unit)
    helpers = lib / 'luci-app-5gmodem/root/usr/share/5gmodem'
    for name in ('fastboot-rescue.sh', 'fcc-unlock.sh'):
        copy2(RES / name, helpers / name)
    (helpers / "fcc-unlock.sh").chmod(0o700)
    # This package only manages explicitly selected devices. Rescue is opt-in
    # because a bootloader does not expose the normal modem identity.
    rules = root / 'usr/lib/udev/rules.d'
    rules.mkdir(parents=True)
    (rules / '89-5gmodem-at-hints.rules').write_text(at_hints(
        helpers / 'modem/catalog.tsv', '/' + str(helpers.relative_to(root) / 'modem/at-role.sh')))
    (rules / '79-5gmodem-rescue.rules').write_text(''.join(
        'ACTION=="add", SUBSYSTEM=="usb", ENV{DEVTYPE}=="usb_device", '
        f'ATTR{{idVendor}}=="{key[:4]}", ATTR{{idProduct}}=="{key[5:]}", '
        'TEST=="/etc/5gmodem-direct/fastboot-rescue", TAG+="systemd", '
        'ENV{SYSTEMD_WANTS}+="5gmodem-rescue@%k.service"\n' for key in recovery_ids()))
    (units / '5gmodem-rescue@.service').write_text("""[Unit]
Description=5gmodem bootloader recovery on USB %i
ConditionPathExists=/etc/5gmodem-direct/fastboot-rescue

[Service]
Type=oneshot
RuntimeDirectory=5gmodem-rescue
RuntimeDirectoryPreserve=yes
ExecStart=/usr/lib/5gmodem-direct/luci-app-5gmodem/root/usr/share/5gmodem/fastboot-rescue.sh %i
NoNewPrivileges=yes
ProtectHome=yes
ProtectSystem=strict
TimeoutStartSec=75
""")
    (lib / 'fcc-unlock').symlink_to('luci-app-5gmodem/root/usr/share/5gmodem/fcc-unlock.sh')
    (root / 'etc/5gmodem-direct').mkdir(mode=0o700, parents=True)
    (root / 'usr/sbin').mkdir()
    control = root / 'DEBIAN'
    control.mkdir()
    (control / 'control').write_text("""Package: 5gmodem-direct
Version: 0.1.0~local7
Architecture: all
Maintainer: 5gmodem project <noreply@example.invalid>
Depends: python3 (>= 3.10), python3-gi, iproute2, libmbim-utils, libqmi-utils, modemmanager, systemd, udev
Recommends: busybox
Suggests: fastboot
Description: Optional direct MBIM and QMI owner for 5gmodem Web
 Only devices selected by a local administrator are managed.
""")

    def script(path, body):
        path.write_text('#!/bin/sh\nset -eu\n' + body + '\n')
        path.chmod(0o755)
    script(root / 'usr/sbin/5gmodem-direct',
           'exec /usr/bin/python3 -EsB /usr/lib/5gmodem-direct/desktop/linux/direct_service.py "$@"')
    script(control / 'postinst', """if [ -d /run/systemd/system ]; then
    systemctl daemon-reload
    if [ -n "${2:-}" ]; then systemctl try-restart '5gmodem-direct@*.service'; fi
fi""")
    script(control / 'prerm', """if [ "$1" = remove ] && [ -d /run/systemd/system ]; then
    for file in /etc/5gmodem-direct/*.json; do
        [ -f "$file" ] || continue
        key=${file##*/}
        systemctl disable --now "5gmodem-direct@${key%.json}.service"
    done
fi""")
    script(control / 'postrm', """if [ "$1" = remove ] || [ "$1" = purge ]; then
    for hook in /etc/ModemManager/fcc-unlock.d/*; do
        if [ "$(readlink "$hook" || true)" = /usr/lib/5gmodem-direct/fcc-unlock ]; then unlink "$hook"; fi
    done
fi
if [ "$1" = purge ]; then
    if [ -f /etc/5gmodem-direct/fastboot-rescue ]; then unlink /etc/5gmodem-direct/fastboot-rescue; fi
    for file in /etc/5gmodem-direct/*.json; do
        [ -f "$file" ] || continue
        key=${file##*/}
        if printf '%s\\n' "$key" | grep -Eq '^[0-9a-f]{64}\\.json$'; then unlink "$file"; fi
    done
    rmdir /etc/5gmodem-direct 2>/dev/null || true
fi
if [ -d /run/systemd/system ]; then systemctl daemon-reload; fi""")
    for path in root.rglob('*'):
        if not path.is_symlink():
            path.chmod(path.stat().st_mode & 0o755)
    run(['/usr/bin/python3', '-EsB', '-c', 'import ' + ','.join(MODULES)], cwd=dest, check=True)


if __name__ == '__main__':
    parser = ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    with TemporaryDirectory() as work:
        root = Path(work)
        root.chmod(0o755)
        stage(root)
        run(['dpkg-deb', '--root-owner-group', '--build', str(root), str(args.output)], check=True)
