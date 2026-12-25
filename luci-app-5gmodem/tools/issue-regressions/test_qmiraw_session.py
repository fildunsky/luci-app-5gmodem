"""Run the real netifd WDS setup in ash with no modem or host networking."""
import subprocess
import tempfile
import unittest

from test_runtime_audit import ROOT, function

PROTO = (ROOT / 'root/lib/netifd/proto/qmiraw.sh').read_text()
DIAL = (PROTO[:PROTO.index('proto_qmiraw_setup()')] + 'dial() {\n' +
        PROTO[PROTO.index('echo "Starting network'):])
MOCK = r"""
device=/dev/fake interface=mobile ifname=wwan9 dhcp=0 pdptype=ip
sleep() { :; }
fw3() { :; }
json_load() { data=$1; [ "$data" != broken ]; }
json_select() { family=$1; [ "$data" != wrong ]; }
json_get_var() {
    case "$family:$2" in
        ipv4:ip) value=192.0.2.2; [ "$data" != invalid ] || value=300.0.0.1 ;;
        ipv4:gateway) value=192.0.2.1 ;;
        ipv4:subnet) value=255.255.255.0 ;;
        ipv6:ip) value=2001:db8::2 ;;
        ipv6:gateway) value=fe80::1 ;;
        ipv6:ip-prefix-length) value=64 ;;
        *) value= ;;
    esac
    export "$1=$value"
}
for f in proto_init_update proto_set_keep proto_add_data json_add_string proto_close_data \
         proto_send_update proto_notify_error proto_add_ipv4_address proto_add_ipv4_route \
         proto_add_ipv6_address proto_add_ipv6_prefix proto_add_ipv6_route proto_add_dns_server \
         json_init proto_add_dynamic_defaults json_close_object ubus json_dump; do
    eval "$f() { echo $f \"\$*\" >>events; }"
done
uqmi() {
    echo "$*" >>events
    case "$*" in
        *--get-client-id*) if [ -f cid ]; then echo 8; else touch cid; echo 7; fi ;;
        *--start-network*) case "$*" in *wds,7*) echo 41 ;; *) echo 42 ;; esac ;;
        *--get-data-status*)
            if [ "$slow" = 1 ] && [ ! -f first ]; then touch first; return 1; fi
            echo "${status:-connected}" ;;
        *--get-current-settings*)
            case "$*" in *wds,8*) echo good; return ;; esac
            if [ "$slow" = 1 ] && [ ! -f second ]; then touch second; echo broken; return; fi
            echo "${settings:-good}" ;;
    esac
}
"""

class Session(unittest.TestCase):
    def dial(self, config, expected=0):
        with tempfile.TemporaryDirectory() as work:
            result = subprocess.run(['busybox', 'ash', '-c', 'INCLUDE_ONLY=1\n' + DIAL + MOCK +
                                     config + '\ndial\nrc=$?; cat events; exit "$rc"'],
                                    cwd=work, text=True, capture_output=True, timeout=5)
        self.assertEqual((result.returncode, result.stderr), (expected, ''), result.stdout)
        return result.stdout

    def test_slow_modem_never_redials_or_publishes_early(self):
        log = self.dial('slow=1')
        self.assertEqual(log.count('--start-network'), 1)
        self.assertEqual(log.count('--get-data-status'), 2)
        self.assertEqual(log.count('--get-current-settings'), 2)
        self.assertLess(log.rindex('--get-current-settings'), log.index('proto_init_update'))
        self.assertIn('proto_add_ipv4_route 192.0.2.1 32', log)
        self.assertIn('proto_add_ipv4_route 0.0.0.0 0 192.0.2.1', log)
        self.assertNotIn('--stop-network', log)

    def test_failed_setup_never_announces_up(self):
        for config in ('settings=invalid', 'settings=broken', 'settings=wrong', 'status=disconnected'):
            log = self.dial(config, 1)
            self.assertNotIn('proto_init_update', log)
            self.assertIn('CALL_FAILED', log)
            self.assertNotIn('0xffffffff', log)
            self.assertLess(log.index('wds,7 --stop-network 41'), log.index('wds,7 --release-client-id'))

    def test_partial_dual_stack_and_dhcp(self):
        log = self.dial('pdptype=ipv4v6 settings=invalid')
        self.assertIn('proto_add_ipv6_address 2001:db8::2 128', log)
        self.assertNotIn('proto_add_ipv4_address', log)
        self.assertNotIn('wds,8 --stop-network', log)
        self.assertNotIn('0xffffffff', log)
        self.assertNotIn('--get-current-settings', self.dial('dhcp=1'))
        self.assertNotIn('proto_add_ipv4_route 0.0.0.0', self.dial('defaultroute=0'))

    def test_report_reads_actual_mtu_and_errors(self):
        src = function('usb_link_counters', 'collect.sh').replace('/sys/class/net/', './')
        with tempfile.TemporaryDirectory() as work:
            out = subprocess.check_output(['busybox', 'ash', '-c', src + """
mkdir -p nic/qmi nic/statistics
echo Y >nic/qmi/raw_ip
echo 1380 >nic/mtu
echo 17 >nic/statistics/rx_over_errors
echo 19 >nic/statistics/rx_errors
mkdir -p mbim/device unrelated
touch mbim/device/bInterfaceNumber
echo 1500 >mbim/mtu
echo 1420 >unrelated/mtu
usb_link_counters
test "$(cat nic/mtu)" = 1380
"""], text=True, cwd=work)
        self.assertIn('mbim: mtu=1500', out)
        self.assertNotIn('unrelated', out)
        self.assertIn('mtu=1380 rx_errors=19 rx_over_errors=17', out)
