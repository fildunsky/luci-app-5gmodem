"""Run the BAM-DMUX netifd path with synthetic sysfs and WDS replies."""
import os
from pathlib import Path
import tempfile
import unittest

from test_runtime_audit import function, shell


DIAL = '\n'.join(function(name, 'bam-qmi.sh') for name in
                 ('bam_ip', 'bam_wds', 'bam_connect')) + r"""
net=wwan3 iface=mobile apn=example
bam_q() {
    echo "$*" >&2
    case "$*" in
        *--wda-get-data-format*) echo "Link layer protocol: '802-3'" ;;
        *--wda-set-data-format*) echo "Link layer protocol: '${FORMAT:-raw-ip}'" ;;
        *--wds-bind-data-port*) echo "CID: '7'"; [ -z "$FAIL_BIND" ] ;;
        *--client-cid=7*--wds-set-ip-family=4) return 0 ;;
        *--client-cid=7*--wds-start-network*) echo "Packet data handle: '23'" ;;
        *--client-cid=7*--wds-get-current-settings*)
            echo "    IPv4 address: ${IP:-192.0.2.3}"
            echo ' IPv4 primary DNS: 192.0.2.1'
            echo ' IPv4 secondary DNS: 0.0.0.0' ;;
        *) return 1 ;;
    esac
}
proto_init_update() { echo "link $*"; }
proto_add_ipv4_address() { echo "address $*"; }
proto_add_ipv4_route() { echo "route $*"; }
proto_add_dns_server() { echo "dns $*"; }
proto_send_update() { echo "up $*"; }
bam_connect
"""


class Bam(unittest.TestCase):
    def test_raw_before_bind_and_one_wds_client(self):
        r = shell(DIAL)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertLess(r.stderr.index('--wda-set-data-format=raw-ip'),
                        r.stderr.index('--wds-bind-data-port=a2-mux-rmnet0'))
        self.assertEqual(r.stderr.count('--client-cid=7 --client-no-release-cid'), 3)
        self.assertEqual(r.stdout.splitlines(), ['link wwan3 1', 'address 192.0.2.3 32',
                                                 'route 0.0.0.0 0', 'dns 192.0.2.1', 'up mobile'])

    def test_no_default_or_peer_dns(self):
        r = shell(DIAL, dict(os.environ, route='0', peer='0'))
        self.assertEqual(r.stdout.splitlines(), ['link wwan3 1', 'address 192.0.2.3 32', 'up mobile'])

    def test_no_false_up(self):
        for opts in (dict(FORMAT='802-3'), dict(FAIL_BIND='1'), dict(IP='0.0.0.0'),
                     dict(IP='300.1.1.1'), dict(IP='1.2')):
            with self.subTest(opts=opts):
                r = shell(DIAL, dict(os.environ, **opts))
                self.assertNotEqual(r.returncode, 0)
                self.assertEqual(r.stdout, '')
                if 'IP' not in opts:
                    self.assertNotIn('--wds-start-network', r.stderr)

    def test_never_select_foreign_or_ambiguous_netdev(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            node = root / 'soc.remoteproc'
            ctrl = root / 'class/wwan/null'
            ctrl.mkdir(parents=True)
            (node / 'wwan/wwan0').mkdir(parents=True)
            (ctrl / 'device').symlink_to(node / 'wwan/wwan0')
            src = function('bam_resolve', 'bam-qmi.sh').replace('/sys/', tmp + '/') + f"""
soc_modem_vidpid() {{ echo 05c6:8916; }}
soc_modem_node() {{ echo {node}; }}
dev=/dev/null
bam_resolve && echo "$net"
"""
            for i, parent, port, result in [(0, root / 'other', 0, ''), (1, node, 1, ''),
                                            (2, node, 0, 'wwan2'), (3, node, 0, '')]:
                d = root / f'class/net/wwan{i}'
                d.mkdir(parents=True)
                device = parent / f'd{i}'
                device.mkdir(parents=True)
                (device / 'driver').symlink_to(root / 'bam-dmux')
                (d / 'device').symlink_to(device)
                (d / 'type').write_text('519')
                (d / 'dev_port').write_text(str(port))
                self.assertEqual(shell(src).stdout.strip(), result)

    def test_radio_ready_after_cold_boot_no_unnecessary_power_commands(self):
        src = function('bam_ready', 'bam-qmi.sh') + r"""
sleep() { :; }
bam_q() {
    echo "$1" >&2
    case "$1" in
        --dms-get-operating-mode) echo "Mode: '$MODE'"; echo "HW restricted: '$HW'" ;;
        --dms-set-operating-mode=online) return 0 ;;
        --nas-get-serving-system) echo "PS: '$PS'" ;;
    esac
}
bam_ready
"""
        for mode, restricted, ps, ok, wakes in [
                ('shutting-down', 'no', 'attached', True, 1),
                ('online', 'no', 'attached', True, 0),
                ('online', 'no', 'detached', False, 0),
                ('low-power', 'yes', 'attached', False, 0),
                ('unknown', 'no', 'attached', False, 0)]:
            with self.subTest(mode=mode, ps=ps):
                r = shell(src, dict(os.environ, MODE=mode, HW=restricted, PS=ps))
                self.assertEqual(r.returncode == 0, ok)
                self.assertEqual(r.stderr.count('--dms-set-operating-mode=online'), wakes)
                self.assertLessEqual(r.stderr.count('--nas-get-serving-system'), 20)

    def test_only_matching_direct_profile_suppresses_at(self):
        src = '\n'.join(function(name, 'lib.sh') for name in
                        ('secname', 'bam_qmi_port', 'bg_at_off'))
        src = src.replace('[ -c "$dev" ]', '[ "$dev" = /dev/wwan0qmi0 ]') + r"""
soc_modem_vidpid() { echo "${SOC:-05c6:8916}"; }
soc_modem_node() { echo /sys/platform/4080000.remoteproc; }
readlink() { echo "/sys/platform/${OWNER:-4080000.remoteproc}/wwan/wwan0"; }
uci() {
    case "$3" in
      5gmodem.m_4080000_remoteproc.network) echo mobile ;;
      network.mobile.proto) echo "${PROTO:-qmiraw}" ;;
      network.mobile.modem_path) echo "${PATHID:-4080000.remoteproc}" ;;
      network.mobile.device) echo "${PORT:-/dev/wwan0qmi0}" ;;
    esac
}
bg_at_off 4080000.remoteproc
"""
        self.assertEqual(shell(src).returncode, 0)
        for opts in (dict(PROTO='modemmanager'), dict(PROTO='qmi'), dict(SOC='05c6:0000'),
                     dict(OWNER='other.remoteproc'), dict(PORT='/dev/cdc-wdm0'), dict(PATHID='1-1')):
            self.assertNotEqual(shell(src, dict(os.environ, **opts)).returncode, 0, opts)

    def test_netifd_dispatch(self):
        handler = (Path(__file__).resolve().parents[2] / 'root/lib/netifd/proto/qmiraw.sh').read_text()
        setup = handler.split('proto_qmiraw_setup() {', 1)[1].split('if [ -n "$devpath" ]', 1)[0]
        src = 'setup() {' + setup + r"""
echo legacy
}
json_get_vars() {
    device=$PORT
    modem_path=$PATHID
    pdptype=${PDP:-ipv4}
    auth=none
}
proto_run_command() { echo "run $*"; }
proto_notify_error() { echo "$2"; }
setup mobile
"""
        def run(port, path, pdp='ipv4'):
            return shell(src, dict(os.environ, PORT=port, PATHID=path, PDP=pdp)).stdout.strip()
        self.assertIn('bam-qmi.sh mobile /dev/wwan0qmi0 4080000.remoteproc',
                      run('/dev/wwan0qmi0', '4080000.remoteproc'))
        self.assertEqual(run('/dev/wwan0qmi0', '4080000.remoteproc', 'ipv4v6'), 'UNSUPPORTED_PROFILE')
        self.assertEqual(run('/dev/wwan0qmi0', '0000:01:00.0'), 'legacy')
        self.assertEqual(run('/dev/cdc-wdm0', '1-1'), 'legacy')
