#!/usr/bin/env python3
"""Bridge (IP Passthrough) / NAT & USB Gadget profile controller for OpenStick."""
from __future__ import annotations

import fcntl
import ipaddress
import json
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys
import time
from typing import Any

CONF_DIR = Path("/etc/openstick-bridge")
CONF_PATH = CONF_DIR / "config.json"
RUN_DIR = Path("/run/openstick-bridge")
DNSMASQ_CONF = RUN_DIR / "dnsmasq.conf"
DNSMASQ_PID = RUN_DIR / "dnsmasq.pid"
DNSMASQ_LEASES = RUN_DIR / "dnsmasq.leases"
LOCK_PATH = RUN_DIR / "apply.lock"

DEFAULT_CONF = {
    "mode": "nat",            # "nat" or "bridge"
    "usb_profile": "openstick",  # "openstick" (18d1:d001) or "gadget" (1d6b:0104)
    "mgmt_ip": "192.168.5.1",
    "mgmt_cidr": "192.168.5.0/24",
    "ipv6_passthrough": True,
}

OPENSTICK_SCHEME_TEMPLATE = """attrs : 
{
    bcdUSB = 0x200;
    bDeviceClass = 0x0;
    bDeviceSubClass = 0x0;
    bDeviceProtocol = 0x0;
    bMaxPacketSize0 = 0x40;
    idVendor = 0x18D1;
    idProduct = 0xD001;
    bcdDevice = 0x1;
};
os_descs : 
{
    config_id = 2;
    use = 1;
    qw_sign = "MSFT100";
    b_vendor_code = 0xBC;
};
strings = ( 
    {
        lang = 0x409;
        manufacturer = "HandsomeMod";
        product = "HandsomeMod Device";
        serialnumber = "0123456789";
    } );
functions : 
{
    ecm_usb0 : 
    {
        instance = "usb0";
        type = "ecm";
        attrs : 
        {
            dev_addr = "8a:b1:27:16:8e:a7";
            host_addr = "2a:85:da:41:eb:f9";
            qmult = 5;
        };
        os_descs = ( );
    };
    rndis_usb1 : 
    {
        instance = "usb1";
        type = "rndis";
        attrs : 
        {
            dev_addr = "8a:b1:27:16:8e:a8";
            host_addr = "2a:85:da:41:eb:fa";
            qmult = 5;
        };
        os_descs = ( 
            {
                interface = "rndis";
                compatible_id = "RNDIS";
                sub_compatible_id = "5162001";
            } );
    };
};
configs = ( 
    {
        id = 1;
        name = "CDC-ECM";
        attrs : 
        {
            bmAttributes = 0x80;
            bMaxPower = 0x2;
        };
        strings = ( 
            {
                lang = 0x409;
                configuration = "CDC-ECM";
            } );
        functions = ( 
            {
                name = "ecm.usb0";
                function = "ecm_usb0";
            } );
    },
    {
        id = 2;
        name = "RNDIS";
        attrs : 
        {
            bmAttributes = 0x80;
            bMaxPower = 0x2;
        };
        strings = ( 
            {
                lang = 0x409;
                configuration = "RNDIS";
            } );
        functions = ( 
            {
                name = "rndis.usb1";
                function = "rndis_usb1";
            } );
    } );
"""


def run(args: list[str], stdin_text: str | None = None, timeout: float = 12.0) -> tuple[int, str, str]:
    proc = subprocess.run(
        args,
        input=stdin_text,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        timeout=timeout,
    )
    return proc.returncode, proc.stdout, proc.stderr


def load_config() -> dict[str, Any]:
    cfg = dict(DEFAULT_CONF)
    try:
        if CONF_PATH.is_file():
            loaded = json.loads(CONF_PATH.read_text())
            if isinstance(loaded, dict):
                cfg.update(loaded)
    except (OSError, ValueError):
        pass
    return cfg


def save_config(cfg: dict[str, Any]) -> None:
    CONF_DIR.mkdir(parents=True, exist_ok=True)
    tmp = CONF_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(cfg, indent=2) + "\n")
    tmp.replace(CONF_PATH)


def sysctl_set(key: str, val: str) -> None:
    path = Path("/proc/sys") / key.replace(".", "/")
    if path.exists():
        try:
            path.write_text(val + "\n")
        except OSError:
            pass


def stop_bridge_dnsmasq() -> None:
    if DNSMASQ_PID.is_file():
        try:
            pid = int(DNSMASQ_PID.read_text().strip())
            os.kill(pid, signal.SIGTERM)
            for _ in range(20):
                try:
                    os.kill(pid, 0)
                    time.sleep(0.05)
                except ProcessLookupError:
                    break
        except (OSError, ValueError):
            pass
        DNSMASQ_PID.unlink(missing_ok=True)


def apply_nft(rules: str) -> tuple[bool, str]:
    rc, _, err = run(["/usr/sbin/nft", "-f", "-"], stdin_text=rules, timeout=8)
    return (rc == 0), err.strip()


def delete_nft_table(name: str, family: str = "inet") -> None:
    run(["/usr/sbin/nft", "delete", "table", family, name], timeout=5)


def nm_usb_method() -> str:
    rc, out, _ = run(["nmcli", "-g", "ipv4.method", "connection", "show", "usb"], timeout=5)
    return out.strip() if rc == 0 else ""


def ensure_nm_usb(method: str, mgmt_ip: str) -> bool:
    """Return True if NM usb connection was reconfigured and re-applied."""
    cur = nm_usb_method()
    if method == "manual" and cur == "manual":
        # Check address is on usb0
        rc, out, _ = run(["ip", "-4", "-o", "addr", "show", "dev", "usb0"], timeout=4)
        if f"{mgmt_ip}/24" in out:
            return False
    elif method == "shared" and cur == "shared":
        return False

    if method == "manual":
        run(
            [
                "nmcli",
                "connection",
                "modify",
                "usb",
                "ipv4.method",
                "manual",
                "ipv4.addresses",
                f"{mgmt_ip}/24",
                "ipv4.never-default",
                "yes",
                "ipv6.method",
                "ignore",
            ],
            timeout=8,
        )
    else:
        run(
            [
                "nmcli",
                "connection",
                "modify",
                "usb",
                "ipv4.method",
                "shared",
                "ipv4.addresses",
                f"{mgmt_ip}/24",
                "ipv4.never-default",
                "no",
                "ipv6.method",
                "auto",
            ],
            timeout=8,
        )
    run(["nmcli", "connection", "up", "usb"], timeout=10)
    return True


def compute_dhcp_netmask(ip_str: str, prefix: int, gw_str: str) -> tuple[str, str]:
    """Return (netmask, dhcp_cidr) ensuring ip_str and gw_str share the subnet."""
    ip_obj = ipaddress.IPv4Address(ip_str)
    gw_obj = ipaddress.IPv4Address(gw_str)
    p = max(8, min(30, prefix))
    net = ipaddress.IPv4Network(f"{ip_obj}/{p}", strict=False)
    while gw_obj not in net and p > 8:
        p -= 1
        net = ipaddress.IPv4Network(f"{ip_obj}/{p}", strict=False)
    return str(net.netmask), f"{ip_obj}/{p}"


def bounce_usb0() -> None:
    subprocess.Popen(
        [
            "/bin/sh",
            "-c",
            "sleep 0.5; ip link set usb0 down; sleep 1; ip link set usb0 up; /usr/bin/python3 /opt/openstick-bridge/net_mode.py apply",
        ],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )


def apply_nat(cfg: dict[str, Any], bounce: bool = False) -> dict[str, Any]:
    stop_bridge_dnsmasq()
    delete_nft_table("aistick_bridge", "inet")
    delete_nft_table("aistick_bridge_nat", "ip")
    run(["ip", "-6", "addr", "flush", "dev", "usb0", "scope", "global"], timeout=4)

    # Guard wwan0 inbound SSH/HTTP even in NAT mode
    guard_nft = """table inet aistick_guard {
}
delete table inet aistick_guard
table inet aistick_guard {
    chain input {
        type filter hook input priority filter - 5; policy accept;
        iifname "wwan0" tcp dport { 22, 80 } drop
    }
}
"""
    apply_nft(guard_nft)

    changed = ensure_nm_usb("shared", cfg["mgmt_ip"])
    # Restore wwan0 address if previously flushed in bridge mode
    rc, out, _ = run(["ip", "-4", "-o", "addr", "show", "dev", "wwan0"], timeout=4)
    if rc == 0 and not out.strip():
        run(["nmcli", "connection", "up", "lte"], timeout=15)
    if bounce and not changed:
        bounce_usb0()
    return {"ok": True, "mode": "nat"}


def _mm_clean(val: Any) -> str:
    if val is None:
        return ""
    s = str(val).strip()
    return "" if s in ("--", "unknown", "none") else s


def _mm_json(args: list[str], timeout: float = 8.0) -> dict[str, Any]:
    rc, out, _ = run(["mmcli", "-J", *args], timeout=timeout)
    if rc != 0 or not out:
        return {}
    try:
        data = json.loads(out)
        return data if isinstance(data, dict) else {}
    except json.JSONDecodeError:
        return {}


def _find_modem_id() -> str | None:
    rc, out, _ = run(["mmcli", "-L", "-J"], timeout=5.0)
    if rc == 0 and out:
        try:
            items = json.loads(out).get("modem-list") or []
            if items:
                return str(items[0]).rsplit("/", 1)[-1]
        except (json.JSONDecodeError, ValueError):
            pass
    rc, out, _ = run(["mmcli", "-L"], timeout=5.0)
    if rc == 0:
        m = re.search(r"/Modem/(\d+)", out)
        if m:
            return m.group(1)
    return None


def get_bearer_info(bearer_path: str | None = None) -> dict[str, Any]:
    if not bearer_path:
        mid = _find_modem_id()
        if not mid:
            return {}
        mdata = _mm_json(["-m", mid])
        bearers = ((mdata.get("modem") or {}).get("generic") or {}).get("bearers") or []
        if not bearers:
            return {}
        bearer_path = bearers[0]
    bid = str(bearer_path).rsplit("/", 1)[-1]
    if not bid.isdigit():
        return {}
    raw = _mm_json(["-b", bid])
    b = raw.get("bearer") or {}
    if not isinstance(b, dict):
        return {}
    status = b.get("status") or {}
    props = b.get("properties") or {}
    stats = b.get("stats") or {}
    v4 = b.get("ipv4-config") or {}
    v6 = b.get("ipv6-config") or {}
    return {
        "id": bid,
        "path": str(bearer_path),
        "connected": _mm_clean(status.get("connected")).lower() == "yes",
        "interface": _mm_clean(status.get("interface")) or "wwan0",
        "apn": _mm_clean(props.get("apn")),
        "ip_type": _mm_clean(props.get("ip-type")),
        "start_date": _mm_clean(stats.get("start-date")),
        "duration": int(stats["duration"]) if str(stats.get("duration", "")).isdigit() else 0,
        "rx_bytes": int(stats["bytes-rx"]) if str(stats.get("bytes-rx", "")).isdigit() else 0,
        "tx_bytes": int(stats["bytes-tx"]) if str(stats.get("bytes-tx", "")).isdigit() else 0,
        "ipv4": {
            "address": _mm_clean(v4.get("address")),
            "prefix": int(v4["prefix"]) if str(v4.get("prefix", "")).isdigit() else 30,
            "gateway": _mm_clean(v4.get("gateway")),
            "dns": [_mm_clean(d) for d in (v4.get("dns") or []) if _mm_clean(d)],
        },
        "ipv6": {
            "address": _mm_clean(v6.get("address")),
            "prefix": int(v6["prefix"]) if str(v6.get("prefix", "")).isdigit() else 64,
            "gateway": _mm_clean(v6.get("gateway")),
            "dns": [_mm_clean(d) for d in (v6.get("dns") or []) if _mm_clean(d)],
        },
    }


def active_bridge_gateway() -> str:
    if not CONF_PATH.is_file() or load_config().get("mode") != "bridge":
        return ""
    if DNSMASQ_CONF.is_file():
        try:
            for line in DNSMASQ_CONF.read_text().splitlines():
                if line.startswith("dhcp-option=option:router,"):
                    return line.split(",", 1)[1].strip()
        except OSError:
            pass
    return ""


def active_bridge_peer() -> str:
    if not CONF_PATH.is_file() or load_config().get("mode") != "bridge":
        return ""
    if DNSMASQ_CONF.is_file():
        try:
            for line in DNSMASQ_CONF.read_text().splitlines():
                if line.startswith("dhcp-range=") and "slaac" not in line:
                    return line.split("=", 1)[1].split(",", 1)[0].strip()
        except OSError:
            pass
    return ""


def usb0_stats(dev: str = "usb0") -> dict[str, int]:
    def _read(name: str) -> int:
        try:
            return int(Path(f"/sys/class/net/{dev}/statistics/{name}").read_text().strip())
        except (OSError, ValueError):
            return 0
    return {"rx_bytes": _read("rx_bytes"), "tx_bytes": _read("tx_bytes")}


def apply_bridge(cfg: dict[str, Any], bounce: bool = False) -> dict[str, Any]:
    RUN_DIR.mkdir(parents=True, exist_ok=True)
    bearer = get_bearer_info()
    v4 = bearer.get("ipv4") or {}
    v6 = bearer.get("ipv6") or {}
    v4_addr = v4.get("address") or ""
    v4_gw = v4.get("gateway") or ""
    v4_prefix = int(v4.get("prefix") or 30)
    v4_dns = v4.get("dns") or []

    if not bearer.get("connected") or not v4_addr or not v4_gw:
        # Fallback: keep management IP reachable until bearer comes up
        ensure_nm_usb("manual", cfg["mgmt_ip"])
        return {"ok": False, "mode": "bridge", "error": "Cellular bearer not ready"}

    delete_nft_table("aistick_guard")
    ensure_nm_usb("manual", cfg["mgmt_ip"])

    # Ensure sysctls for IP Passthrough + NDP Proxy
    sysctl_set("net.ipv4.ip_forward", "1")
    sysctl_set("net.ipv4.conf.usb0.proxy_arp", "1")
    sysctl_set("net.ipv4.conf.all.rp_filter", "0")
    sysctl_set("net.ipv4.conf.default.rp_filter", "0")
    sysctl_set("net.ipv4.conf.usb0.rp_filter", "0")
    sysctl_set("net.ipv4.conf.wwan0.rp_filter", "0")
    sysctl_set("net.ipv6.conf.all.forwarding", "1")
    sysctl_set("net.ipv6.conf.wwan0.proxy_ndp", "1")
    sysctl_set("net.ipv6.conf.usb0.proxy_ndp", "1")

    mgmt_ip = cfg["mgmt_ip"]
    mgmt_cidr = cfg["mgmt_cidr"]

    # Ensure mgmt_ip/24 stays on usb0
    rc, out, _ = run(["ip", "-4", "-o", "addr", "show", "dev", "usb0"], timeout=4)
    if f"{mgmt_ip}/24" not in out:
        run(["ip", "-4", "addr", "add", f"{mgmt_ip}/24", "dev", "usb0"], timeout=5)

    # Build dnsmasq config first before altering wwan0
    netmask, _ = compute_dhcp_netmask(v4_addr, v4_prefix, v4_gw)
    dns_str = ",".join(v4_dns[:2]) if v4_dns else mgmt_ip
    v6_addr = v6.get("address") or ""
    v6_gw = v6.get("gateway") or ""
    v6_prefix = int(v6.get("prefix") or 64)
    v6_dns = v6.get("dns") or []
    v6_ra_lines: list[str] = []
    v6_net = None

    if cfg.get("ipv6_passthrough", True) and v6_addr and v6_gw:
        try:
            v6_net = ipaddress.IPv6Network(f"{v6_addr}/{v6_prefix}", strict=False)
            v6_usb_ip = v6_net.network_address + 1
            if str(v6_usb_ip) == v6_addr:
                v6_usb_ip = v6_net.network_address + 2
            v6_start = v6_net.network_address + 0x100
            v6_end = v6_net.network_address + 0x1FF
            run(["ip", "-6", "addr", "replace", f"{v6_usb_ip}/{v6_prefix}", "dev", "usb0"], timeout=4)
            v6_ra_lines = [
                "enable-ra",
                f"dhcp-range={v6_start},{v6_end},slaac,{v6_prefix},300s",
            ]
            if v6_dns:
                v6_dns_fmt = ",".join(f"[{d}]" for d in v6_dns[:2])
                v6_ra_lines.append(f"dhcp-option=option6:dns-server,{v6_dns_fmt}")
        except ValueError:
            v6_net = None
            v6_ra_lines = []

    conf_lines = [
        "interface=usb0",
        "except-interface=lo",
        "bind-interfaces",
        "port=53",
        "no-resolv",
        "no-hosts",
        *(f"server={d}" for d in (v4_dns[:2] or ["77.88.8.8", "1.1.1.1"])),
        "dhcp-authoritative",
        f"shared-network=usb0,{v4_addr}",
        f"dhcp-leasefile={DNSMASQ_LEASES}",
        f"dhcp-range={v4_addr},{v4_addr},{netmask},300s",
        f"dhcp-option=option:router,{v4_gw}",
        f"dhcp-option=option:dns-server,{dns_str}",
        # RFC 3442 classless static routes: keep 192.168.5.0/24 on-link + default via carrier gw
        f"dhcp-option=121,{mgmt_cidr},0.0.0.0,0.0.0.0/0,{v4_gw}",
        f"dhcp-option=249,{mgmt_cidr},0.0.0.0,0.0.0.0/0,{v4_gw}",
        *v6_ra_lines,
    ]
    new_conf = "\n".join(conf_lines) + "\n"
    old_conf = DNSMASQ_CONF.read_text() if DNSMASQ_CONF.is_file() else ""
    cur_ifidx = ""
    try:
        cur_ifidx = Path("/sys/class/net/usb0/ifindex").read_text().strip()
    except OSError:
        pass
    ifidx_file = RUN_DIR / "usb0.ifindex"
    old_ifidx = ifidx_file.read_text().strip() if ifidx_file.is_file() else ""
    dnsmasq_running = False
    if DNSMASQ_PID.is_file():
        try:
            os.kill(int(DNSMASQ_PID.read_text().strip()), 0)
            dnsmasq_running = True
        except (OSError, ValueError):
            dnsmasq_running = False

    if new_conf != old_conf or cur_ifidx != old_ifidx or not dnsmasq_running:
        stop_bridge_dnsmasq()
        DNSMASQ_CONF.write_text(new_conf)
        DNSMASQ_LEASES.write_text("")
        if cur_ifidx:
            ifidx_file.write_text(cur_ifidx)
        rc_t, _, err_t = run(["/usr/sbin/dnsmasq", "--test", f"--conf-file={DNSMASQ_CONF}"], timeout=5)
        if rc_t != 0:
            return {"ok": False, "mode": "bridge", "error": f"dnsmasq config invalid: {err_t.strip()}"}
        proc_d = subprocess.Popen(
            [
                "/usr/sbin/dnsmasq",
                f"--conf-file={DNSMASQ_CONF}",
                f"--pid-file={DNSMASQ_PID}",
            ],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        time.sleep(0.3)
        if proc_d.poll() not in (None, 0):
            return {"ok": False, "mode": "bridge", "error": f"dnsmasq exited with {proc_d.returncode}"}

    # Flush carrier IPv4 from wwan0 so stick does not intercept inbound packets for OpenWrt
    run(["ip", "-4", "addr", "flush", "dev", "wwan0"], timeout=5)
    run(["ip", "-4", "route", "replace", f"{v4_gw}/32", "dev", "wwan0"], timeout=5)
    run(["ip", "-4", "route", "replace", "default", "via", v4_gw, "dev", "wwan0", "src", mgmt_ip], timeout=5)
    run(["ip", "-4", "route", "replace", f"{v4_addr}/32", "dev", "usb0"], timeout=5)

    # IPv6 passthrough setup (keep stick's own v6_addr/128 on wwan0, route /64 prefix to usb0)
    if v6_net is not None:
        rc6, out6, _ = run(["ip", "-6", "-o", "addr", "show", "dev", "wwan0", "scope", "global"], timeout=4)
        for line in out6.splitlines():
            parts = line.split()
            if "inet6" in parts:
                idx = parts.index("inet6")
                cur_cidr = parts[idx + 1]
                if cur_cidr != f"{v6_addr}/128":
                    run(["ip", "-6", "addr", "del", cur_cidr, "dev", "wwan0"], timeout=4)
        run(["ip", "-6", "addr", "replace", f"{v6_addr}/128", "dev", "wwan0"], timeout=4)
        run(["ip", "-6", "route", "del", str(v6_net), "dev", "wwan0"], timeout=4)
        run(["ip", "-6", "route", "replace", f"{v6_gw}/128", "dev", "wwan0"], timeout=4)
        run(["ip", "-6", "route", "replace", "default", "via", v6_gw, "dev", "wwan0", "src", v6_addr], timeout=4)
        run(["ip", "-6", "route", "replace", str(v6_net), "dev", "usb0", "metric", "100"], timeout=4)

    # nftables rules: no NAT for usb0, SNAT for stick & wlan0, dnat gw:80 -> mgmt_ip:80
    nft_rules = f"""table inet aistick_bridge {{
}}
delete table inet aistick_bridge
table ip aistick_bridge_nat {{
}}
delete table ip aistick_bridge_nat
table inet aistick_bridge {{
    chain input {{
        type filter hook input priority filter; policy accept;
        iifname "wwan0" tcp dport {{ 22, 80 }} drop
    }}

    chain forward {{
        type filter hook forward priority filter; policy accept;
        iifname "usb0" oifname "wwan0" accept
        iifname "wwan0" oifname "usb0" accept
        iifname "wlan0" oifname "wwan0" accept
        iifname "wwan0" oifname "wlan0" ct state established,related accept
    }}
}}
table ip aistick_bridge_nat {{
    chain prerouting {{
        type nat hook prerouting priority dstnat; policy accept;
        iifname "usb0" ip daddr {v4_gw} tcp dport 80 dnat to {mgmt_ip}:80
    }}

    chain postrouting {{
        type nat hook postrouting priority srcnat; policy accept;
        iifname "usb0" oifname "wwan0" accept
        oifname "wwan0" ip saddr {{ {mgmt_ip}, 192.168.4.0/24 }} snat to {v4_addr}
    }}
}}
"""
    ok_nft, err_nft = apply_nft(nft_rules)
    if not ok_nft:
        return {"ok": False, "mode": "bridge", "error": f"nft failed: {err_nft}"}

    if bounce:
        bounce_usb0()
    return {
        "ok": True,
        "mode": "bridge",
        "ipv4": v4,
        "ipv6": v6,
    }


def apply_current(bounce: bool = False) -> dict[str, Any]:
    RUN_DIR.mkdir(parents=True, exist_ok=True)
    with open(LOCK_PATH, "w") as lf:
        fcntl.flock(lf, fcntl.LOCK_EX)
        cfg = load_config()
        if cfg.get("mode") == "bridge":
            return apply_bridge(cfg, bounce=bounce)
        return apply_nat(cfg, bounce=bounce)


def set_network_mode(mode: str) -> dict[str, Any]:
    if mode not in ("bridge", "nat"):
        return {"ok": False, "error": "Invalid mode"}
    cfg = load_config()
    changed = cfg.get("mode") != mode
    cfg["mode"] = mode
    save_config(cfg)
    return apply_current(bounce=changed)


def apply_usb_profile(profile: str, restart_service: bool = True) -> dict[str, Any]:
    if profile not in ("openstick", "gadget"):
        return {"ok": False, "error": "Invalid usb_profile"}
    tpl_dir = Path("/etc/gt/templates")
    openstick_tpl = tpl_dir / "openstick.scheme"
    if not openstick_tpl.is_file():
        openstick_tpl.write_text(OPENSTICK_SCHEME_TEMPLATE)

    scheme = "openstick.scheme" if profile == "openstick" else "dual.scheme"
    unit_path = Path("/etc/systemd/system/usb-gadget.service")
    unit_text = f"""[Unit]
Description=Load USB gadget scheme
Requires=sys-kernel-config.mount
After=sys-kernel-config.mount

[Service]
ExecStartPre=/usr/sbin/modprobe libcomposite
ExecStart=/usr/bin/gt load {scheme} dual
RemainAfterExit=yes
ExecStop=/usr/bin/gt rm -rf dual
Type=simple

[Install]
WantedBy=usb-gadget.target
"""
    unit_path.write_text(unit_text)
    run(["systemctl", "daemon-reload"], timeout=8)

    cfg = load_config()
    cfg["usb_profile"] = profile
    save_config(cfg)

    if restart_service:
        stop_bridge_dnsmasq()
        run(["systemctl", "restart", "usb-gadget.service"], timeout=15)
        for _ in range(20):
            if Path("/sys/class/net/usb0").exists():
                break
            time.sleep(0.25)
        run(["nmcli", "connection", "up", "usb"], timeout=10)
        apply_current(bounce=False)
    return {"ok": True, "usb_profile": profile}


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "apply"
    if cmd == "apply":
        print(json.dumps(apply_current(bounce=("--bounce" in sys.argv))))
    elif cmd == "mode" and len(sys.argv) > 2:
        print(json.dumps(set_network_mode(sys.argv[2])))
    elif cmd == "usb" and len(sys.argv) > 2:
        print(json.dumps(apply_usb_profile(sys.argv[2], restart_service=("--no-restart" not in sys.argv))))
    else:
        print("Usage: net_mode.py [apply [--bounce] | mode <bridge|nat> | usb <openstick|gadget>]", file=sys.stderr)
        sys.exit(2)
