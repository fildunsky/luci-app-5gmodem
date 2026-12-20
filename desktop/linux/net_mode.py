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
import threading
import time
from typing import Any

_JOB_LOCK = threading.Lock()
_JOB_STATE: dict[str, Any] = {"state": "idle", "op": "", "target": "", "error": ""}


def get_job_status() -> dict[str, Any]:
    with _JOB_LOCK:
        return dict(_JOB_STATE)


def _set_job(state: str, op: str = "", target: str = "", error: str = "") -> None:
    with _JOB_LOCK:
        if state == "running" and _JOB_STATE["state"] == "running":
            raise ValueError("Network operation in progress")
        _JOB_STATE.update(state=state, op=op, target=target, error=error)


def start_mode_job(mode: str, target: dict[str, Any] | None = None) -> None:
    _set_job("running", op="mode", target=mode, error="")

    def _run() -> None:
        time.sleep(0.3)
        try:
            res = set_network_mode(mode, target=target)
            if res.get("ok"):
                _set_job("done", op="mode", target=mode, error="")
            else:
                _set_job("error", op="mode", target=mode, error=str(res.get("error") or "failed"))
        except Exception as exc:
            _set_job("error", op="mode", target=mode, error=str(exc))

    threading.Thread(target=_run, daemon=True).start()


def start_usb_profile_job(profile: str) -> None:
    _set_job("running", op="usb_profile", target=profile, error="")

    def _run() -> None:
        time.sleep(0.3)
        try:
            res = apply_usb_profile(profile, restart_service=True)
            if res.get("ok"):
                _set_job("done", op="usb_profile", target=profile, error="")
            else:
                _set_job("error", op="usb_profile", target=profile, error=str(res.get("error") or "failed"))
        except Exception as exc:
            _set_job("error", op="usb_profile", target=profile, error=str(exc))

    threading.Thread(target=_run, daemon=True).start()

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
    if CONF_PATH.is_file():
        loaded = json.loads(CONF_PATH.read_text())
        if not isinstance(loaded, dict):
            raise ValueError("Invalid network config")
        cfg.update(loaded)
    return cfg


def save_config(cfg: dict[str, Any]) -> None:
    CONF_DIR.mkdir(parents=True, exist_ok=True)
    tmp = CONF_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(cfg, indent=2) + "\n")
    tmp.replace(CONF_PATH)


def checked(args, timeout=8, stdin_text=None):
    rc, out, err = run(args, timeout=timeout, stdin_text=stdin_text)
    if rc:
        raise RuntimeError(err.strip() or f"Failed: {' '.join(args[:4])}")
    return out.strip()


def sysctl_set(key, val):
    checked(["sysctl", "-q", "-w", f"{key}={val}"])


def dns_pid():
    if not DNSMASQ_PID.is_file():
        return None
    pid = int(DNSMASQ_PID.read_text().strip())
    if pid <= 1:
        raise ValueError("Invalid dnsmasq PID")
    try:
        args = Path(f"/proc/{pid}/cmdline").read_bytes().split(b"\0")
    except FileNotFoundError:
        return None
    if os.fsencode(f"--pid-file={DNSMASQ_PID}") not in args:
        raise RuntimeError("Unexpected dnsmasq owner")
    return pid


def stop_bridge_dnsmasq():
    pid = dns_pid()
    if pid:
        try:
            os.kill(pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
        for _ in range(40):
            if not DNSMASQ_PID.exists() or not Path(f"/proc/{pid}").exists():
                break
            time.sleep(.05)
        else:
            raise RuntimeError("dnsmasq did not stop")
    DNSMASQ_PID.unlink(missing_ok=True)


def start_dns():
    checked(["/usr/sbin/dnsmasq", f"--conf-file={DNSMASQ_CONF}", f"--pid-file={DNSMASQ_PID}"])
    if not dns_pid():
        raise RuntimeError("dnsmasq did not start")


def apply_nft(rules):
    checked(["nft", "-f", "-"], stdin_text=rules)


NM_FIELDS = ("ipv4.method", "ipv4.addresses", "ipv4.never-default", "ipv6.method")
LEGACY_TABLES = ("inet aistick_guard", "inet aistick_bridge", "ip aistick_bridge_nat")
TABLES = ("inet openstick_guard", "inet openstick_bridge", "ip openstick_bridge_nat") + LEGACY_TABLES


def _cleanup_legacy(snap):
    # Include migration in the same nft batch. The rollback snapshot owns both generations.
    return "".join(f"delete table {name}\n" for name in LEGACY_TABLES if snap["tables"].get(name))


def nm_state(dev):
    uuid = checked(["nmcli", "-g", "GENERAL.CON-UUID", "device", "show", dev])
    if not re.fullmatch(r"[a-fA-F0-9-]{36}", uuid):
        raise RuntimeError(f"No active NetworkManager profile on {dev}")
    values = {k: checked(["nmcli", "-e", "no", "-g", k, "connection", "show", "uuid", uuid])
              for k in NM_FIELDS}
    return {"uuid": uuid, "values": values}


def nm_set(dev, uuid, values):
    fields = [part for pair in values.items() for part in pair]
    checked(["nmcli", "connection", "modify", "--temporary", "uuid", uuid, *fields])
    checked(["nmcli", "--wait", "12", "connection", "up", "uuid", uuid, "ifname", dev], timeout=15)


def ensure_nm_usb(snap, method, mgmt_ip):
    before = snap["nm"]
    desired = dict(zip(NM_FIELDS, [method, f"{mgmt_ip}/24", "yes", "ignore" if method == "manual" else "auto"]))
    if desired != before["values"]:
        nm_set(snap["usb_iface"], before["uuid"], desired)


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


def _check_tools(tools: tuple[str, ...]) -> str:
    for tool in tools:
        if tool.startswith("/"):
            if not Path(tool).exists():
                return f"Missing required tool: {tool}"
        elif not shutil.which(tool):
            return f"Missing required tool: {tool}"
    return ""


def addresses(dev, af):
    rows = json.loads(checked(["ip", af, "-j", "addr", "show", "dev", dev, "scope", "global"]))
    return sorted(f"{a['local']}/{a['prefixlen']}" for row in rows for a in row["addr_info"] if "local" in a)


def routes(dev, af):
    rows = checked(["ip", af, "-o", "route", "show", "dev", dev]).splitlines()
    # Connected routes follow the address. Expiring routes cannot be replayed safely.
    return sorted(line.strip() for line in rows if ("proto kernel" not in line or line.startswith("default ")) and "expires " not in line)


def _snapshot_state(wwan, usb, keys):
    tables = {}
    names = checked(["nft", "list", "tables"]).splitlines()
    for table in TABLES:
        tables[table] = checked(["nft", "list", "table", *table.split()]) if "table " + table in names else ""
    return dict(wwan_iface=wwan, usb_iface=usb, nm=nm_state(usb),
                links=[dict(dev=d, af=af, addresses=addresses(d, af), routes=routes(d, af))
                       for d in (usb, wwan) for af in ("-4", "-6")],
                sysctls={key: checked(["sysctl", "-n", key]) for key in keys},
                tables=tables, dns_running=bool(dns_pid()),
                dnsmasq_conf=DNSMASQ_CONF.read_text() if DNSMASQ_CONF.is_file() else None,
                leases=DNSMASQ_LEASES.read_text() if DNSMASQ_LEASES.is_file() else None)


def restore_link(link):
    dev, af = link["dev"], link["af"]
    current = addresses(dev, af)
    for cidr in set(current) - set(link["addresses"]):
        checked(["ip", af, "addr", "del", cidr, "dev", dev])
    for cidr in set(link["addresses"]) - set(current):
        checked(["ip", af, "addr", "replace", cidr, "dev", dev])
    current = routes(dev, af)
    for line in set(current) - set(link["routes"]):
        checked(["ip", af, "route", "del", *line.split(), "dev", dev])
    # Gateway host routes precede routes via that gateway.
    for line in sorted(set(link["routes"]) - set(current), key=lambda r: " via " in r):
        checked(["ip", af, "route", "replace", *line.split(), "dev", dev])


def _restore_state(snap):
    # A failed restore step must not prevent restoration of the other components.
    errors = []

    def attempt(fn, *args):
        try:
            fn(*args)
        except Exception as exc:
            errors.append(str(exc))

    def restore_nm():
        usb, old = snap["usb_iface"], snap["nm"]
        try:
            cur = nm_state(usb)
        except RuntimeError:
            cur = None
        if cur != old:
            nm_set(usb, old["uuid"], old["values"])

    attempt(stop_bridge_dnsmasq)
    attempt(restore_nm)
    for link in snap["links"]:
        attempt(restore_link, link)
    for key, val in snap["sysctls"].items():
        attempt(sysctl_set, key, val)
    rules = "".join(f"table {name} {{}}\ndelete table {name}\n{body}\n"
                    for name, body in snap["tables"].items())
    attempt(apply_nft, rules)
    for path, data in ((DNSMASQ_CONF, snap["dnsmasq_conf"]), (DNSMASQ_LEASES, snap["leases"])):
        if data is None:
            attempt(path.unlink, True)
        else:
            attempt(path.write_text, data)
    if snap["dns_running"]:
        attempt(start_dns)
    if errors:
        raise RuntimeError("Incomplete rollback: " + "; ".join(errors))


def _resolve_wwan_connection(cfg: dict[str, Any], wwan_iface: str) -> str:
    rc, out, _ = run(["nmcli", "-t", "-f", "UUID,DEVICE", "connection", "show", "--active"], timeout=5)
    if rc == 0 and out:
        for line in out.splitlines():
            uuid, _, dev = line.partition(":")
            uuid, dev = uuid.strip(), dev.strip()
            if not uuid or not dev:
                continue
            if dev == wwan_iface:
                return uuid
            rc_ip, ip_if, _ = run(["nmcli", "-g", "GENERAL.IP-IFACE", "device", "show", dev], timeout=3)
            if rc_ip == 0 and ip_if.strip() == wwan_iface:
                return uuid
    return ""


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


def _find_modem_id(modem_id: str = "") -> str | None:
    if modem_id:
        path = modem_id.removeprefix("mm:").strip()
        if re.fullmatch(r"/org/freedesktop/ModemManager1/Modem/\d+", path):
            return path.rsplit("/", 1)[-1]
        if path.isdigit():
            return path
        return None
    rc, out, _ = run(["mmcli", "-L", "-J"], timeout=5.0)
    if rc == 0 and out:
        try:
            items = json.loads(out).get("modem-list") or []
            if len(items) == 1:
                return str(items[0]).rsplit("/", 1)[-1]
            return None
        except (json.JSONDecodeError, ValueError):
            pass
    return None


def get_bearer_info(bearer_path: str | None = None, modem_id: str = "") -> dict[str, Any]:
    candidates: list[str] = []
    if bearer_path:
        candidates = [str(bearer_path)]
    else:
        mid = _find_modem_id(modem_id)
        if not mid:
            return {}
        mdata = _mm_json(["-m", mid])
        bearers = ((mdata.get("modem") or {}).get("generic") or {}).get("bearers") or []
        candidates = [str(b) for b in bearers]
    for candidate in candidates:
        bid = candidate.rsplit("/", 1)[-1]
        if not bid.isdigit():
            continue
        raw = _mm_json(["-b", bid])
        b = raw.get("bearer") or {}
        if not isinstance(b, dict):
            continue
        status = b.get("status") or {}
        if _mm_clean(status.get("connected")).lower() != "yes":
            continue
        props = b.get("properties") or {}
        stats = b.get("stats") or {}
        v4 = b.get("ipv4-config") or {}
        v6 = b.get("ipv6-config") or {}
        return {
            "id": bid,
            "path": candidate,
            "connected": True,
            "interface": _mm_clean(status.get("interface")),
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
    return {}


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


def _metric(lines):
    # iproute2 omits metric zero. Do not lose that preference or invent a second default.
    metrics = [int(m[1]) if (m := re.search(r"\bmetric (\d+)", line)) else 0
               for line in lines if line.startswith("default ")]
    return ["metric", str(min(metrics))] if metrics and min(metrics) else []


def _default_metric(snap, af):
    for link in snap["links"]:
        if link["dev"] == snap["wwan_iface"] and link["af"] == af:
            return _metric(link["routes"])
    return []


def _bridge(cfg, snap, bearer):
    wwan_iface, usb_iface = snap["wwan_iface"], snap["usb_iface"]
    v4, v6 = bearer["ipv4"], bearer.get("ipv6", {})
    v4_addr, v4_gw = v4["address"], v4["gateway"]
    v4_prefix, v4_dns = v4.get("prefix", 30), v4.get("dns", [])
    snat_srcs = cfg["mgmt_ip"]
    nft_rules = _cleanup_legacy(snap) + f"""table inet openstick_bridge {{
}}
delete table inet openstick_bridge
table ip openstick_bridge_nat {{
}}
delete table ip openstick_bridge_nat
table inet openstick_bridge {{
    chain input {{
        type filter hook input priority filter; policy accept;
        iifname "{wwan_iface}" tcp dport {{ 22, 80 }} drop
    }}

    chain forward {{
        type filter hook forward priority filter; policy accept;
        iifname "{usb_iface}" oifname "{wwan_iface}" accept
        iifname "{wwan_iface}" oifname "{usb_iface}" accept
    }}
}}
table ip openstick_bridge_nat {{
    chain prerouting {{
        type nat hook prerouting priority dstnat; policy accept;
        iifname "{usb_iface}" ip daddr {v4_gw} tcp dport 80 dnat to {cfg['mgmt_ip']}:80
    }}

    chain postrouting {{
        type nat hook postrouting priority srcnat; policy accept;
        iifname "{usb_iface}" oifname "{wwan_iface}" accept
        oifname "{wwan_iface}" ip saddr {{ {snat_srcs} }} snat to {v4_addr}
    }}
}}
"""
    checked(["nft", "--check", "-f", "-"], stdin_text=nft_rules, timeout=6)

    mgmt_ip = cfg["mgmt_ip"]
    mgmt_cidr = cfg["mgmt_cidr"]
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
            while str(v6_usb_ip) in (v6_addr, v6_gw):
                v6_usb_ip += 1
            v6_start = v6_net.network_address + 0x100
            v6_end = v6_net.network_address + 0x1FF
            if v6_prefix != 64:
                raise ValueError("SLAAC requires a /64")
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
        f"interface={usb_iface}",
        "except-interface=lo",
        "bind-interfaces",
        "port=53",
        "no-resolv",
        "no-hosts",
        *(f"server={d}" for d in (v4_dns[:2] or ["77.88.8.8", "1.1.1.1"])),
        "dhcp-authoritative",
        f"shared-network={usb_iface},{v4_addr}",
        f"dhcp-leasefile={DNSMASQ_LEASES}",
        f"dhcp-range={v4_addr},{v4_addr},{netmask},300s",
        f"dhcp-option=option:router,{v4_gw}",
        f"dhcp-option=option:dns-server,{dns_str}",
        f"dhcp-option=121,{mgmt_cidr},0.0.0.0,0.0.0.0/0,{v4_gw}",
        f"dhcp-option=249,{mgmt_cidr},0.0.0.0,0.0.0.0/0,{v4_gw}",
        *v6_ra_lines,
    ]
    new_conf = "\n".join(conf_lines) + "\n"
    staged = RUN_DIR / "candidate.conf"
    staged.write_text(new_conf)
    checked(["/usr/sbin/dnsmasq", "--test", f"--conf-file={staged}"])
    ensure_nm_usb(snap, "manual", mgmt_ip)
    for key in snap["sysctls"]:
        sysctl_set(key, "0" if key.endswith(".rp_filter") else "1")
    if v6_net:
        checked(["ip", "-6", "addr", "replace", f"{v6_usb_ip}/{v6_prefix}", "dev", usb_iface])
    stop_bridge_dnsmasq()
    staged.replace(DNSMASQ_CONF)
    DNSMASQ_LEASES.write_text("")
    start_dns()
    apply_nft(nft_rules)

    for addr in addresses(wwan_iface, "-4"):
        if addr.split("/")[0] == v4_addr:
            checked(["ip", "-4", "addr", "del", addr, "dev", wwan_iface])
    for cmd in (
        ["ip", "-4", "route", "replace", f"{v4_gw}/32", "dev", wwan_iface],
        ["ip", "-4", "route", "replace", "default", "via", v4_gw, "dev", wwan_iface, "src", mgmt_ip, *_default_metric(snap, "-4")],
        ["ip", "-4", "route", "replace", f"{v4_addr}/32", "dev", usb_iface],
    ):
        checked(cmd)

    if v6_net:
        for addr in addresses(wwan_iface, "-6"):
            if addr.split("/")[0] == v6_addr and addr != f"{v6_addr}/128":
                checked(["ip", "-6", "addr", "del", addr, "dev", wwan_iface])
        checked(["ip", "-6", "addr", "replace", f"{v6_addr}/128", "dev", wwan_iface])
        checked(["ip", "-6", "route", "replace", f"{v6_gw}/128", "dev", wwan_iface])
        checked(["ip", "-6", "route", "replace", "default", "via", v6_gw, "dev", wwan_iface, "src", v6_addr, *_default_metric(snap, "-6")])
        checked(["ip", "-6", "route", "replace", str(v6_net), "dev", usb_iface, "metric", "100"])


def _preflight(cfg, target):
    missing = _check_tools(("ip", "nft", "nmcli", "sysctl", "mmcli", "/usr/sbin/dnsmasq"))
    if missing:
        raise RuntimeError(missing)
    usb = cfg.get("usb_iface", "usb0")
    bearer = get_bearer_info(modem_id=(target or {}).get("modem_id", ""))
    wwan = bearer.get("interface")
    v4 = bearer.get("ipv4", {})
    if not bearer.get("connected") or not wwan or not v4.get("address") or not v4.get("gateway"):
        raise ValueError("Cellular bearer not ready")
    if wwan == usb:
        raise ValueError("USB and cellular interface must differ")
    for dev in (usb, wwan):
        if not re.fullmatch(r"[a-zA-Z0-9_-]{1,15}", dev):
            raise ValueError(f"Invalid interface: {dev}")
        checked(["ip", "link", "show", "dev", dev])
    for af in ("-4", "-6"):
        for route in checked(["ip", af, "route", "show", "default"]).splitlines():
            if f" dev {wwan} " not in f" {route} " or "nexthop" in route:
                raise ValueError("Another uplink owns a default route")
    mgmt = ipaddress.IPv4Interface(cfg["mgmt_ip"] + "/24")
    if not mgmt.ip.is_private or str(mgmt.network) != cfg["mgmt_cidr"]:
        raise ValueError("Expected a private USB management subnet (/24)")
    if any(ipaddress.IPv4Address(v4[k]) in mgmt.network for k in ("address", "gateway")):
        raise ValueError("USB and mobile address ranges overlap")
    if str(mgmt) not in addresses(usb, "-4"):
        raise ValueError("USB management address does not match the active link")
    return bearer, wwan, usb


def _nat(cfg, snap):
    wwan = snap["wwan_iface"]
    rules = _cleanup_legacy(snap) + f"""table inet openstick_bridge {{}}
delete table inet openstick_bridge
table ip openstick_bridge_nat {{}}
delete table ip openstick_bridge_nat
table inet openstick_guard {{}}
delete table inet openstick_guard
table inet openstick_guard {{
    chain input {{
        type filter hook input priority filter - 5; policy accept;
        iifname "{wwan}" tcp dport {{ 22, 80 }} drop
    }}
}}
"""
    checked(["nft", "--check", "-f", "-"], stdin_text=rules)
    stop_bridge_dnsmasq()
    ensure_nm_usb(snap, "shared", cfg["mgmt_ip"])
    apply_nft(rules)
    DNSMASQ_CONF.unlink(missing_ok=True)
    DNSMASQ_LEASES.unlink(missing_ok=True)


def _renewed_link(link, old, conf, management):
    # A running bridge adds a source-specific default and a gateway host route.
    # Preserve a new NetworkManager default and its metric when already present.
    v6 = link["af"] == "-6"
    previous = old.get("carrier6" if v6 else "carrier")
    source = previous if v6 else management
    lines = link["routes"]
    stale = [r for r in lines if r.startswith("default ") and f" src {source} " in f" {r} "]
    gateways = {r.split()[2] for r in stale if r.startswith("default via ")}
    previous_gateway = old.get("gateway6" if v6 else "gateway")
    if previous_gateway:
        gateways.add(previous_gateway)
    kept = [r for r in lines if r not in stale and
            not (r.split()[0].split("/")[0] in gateways and
                 (r.endswith(" scope link") or (v6 and " via " not in r)))]
    cidrs = [a for a in link["addresses"] if a.split("/")[0] != previous]
    carrier, gateway = conf.get("address"), conf.get("gateway")
    if carrier and gateway:
        cidr = f"{carrier}/{conf['prefix']}"
        if not any(a.split("/")[0] == carrier for a in cidrs):
            cidrs.append(cidr)
        if not any(r.startswith("default ") for r in kept):
            metric = _default_metric(old, link["af"])
            gw = ipaddress.ip_address(gateway)
            if gw not in ipaddress.ip_interface(cidr).network and not gw.is_link_local:
                kept.append(gateway + (" metric 1024 pref medium" if v6 else " scope link"))
            kept.append(" ".join(["default", "via", gateway, *metric]))
    return dict(link, addresses=cidrs, routes=kept)


def _renew_base(old, snap, bearer, management, changed):
    wwan = snap["wwan_iface"]
    links = [link for link in old["links"] if link["dev"] == snap["usb_iface"]]
    for link in snap["links"]:
        if link["dev"] != wwan:
            continue
        af = link["af"]
        if af in changed:
            link = _renewed_link(link, old, bearer.get("ipv" + af[-1], {}), management)
        else:
            link = next((v for v in old["links"] if v["dev"] == wwan and v["af"] == af), link)
        links.append(link)
    return dict(old, links=links, wwan_iface=wwan,
                sysctls={k: old["sysctls"].get(k, v) for k, v in snap["sysctls"].items()})


def _transition(cfg, target, persist):
    mode = cfg["mode"]
    if mode not in ("nat", "bridge"):
        raise ValueError("Invalid mode")
    bearer, wwan, usb = _preflight(cfg, target)
    keys = [f"net.ipv4.conf.{usb}.proxy_arp", "net.ipv4.conf.all.rp_filter",
            f"net.ipv4.conf.{usb}.rp_filter", f"net.ipv4.conf.{wwan}.rp_filter"]
    v6_enabled = bool(cfg.get("ipv6_passthrough") and bearer.get("ipv6", {}).get("gateway"))
    if v6_enabled:
        keys.append("net.ipv6.conf.all.forwarding")
    for dev in (wwan, usb):
        keys.append(f"net.ipv4.conf.{dev}.forwarding")
        if v6_enabled:
            keys.extend([f"net.ipv6.conf.{dev}.forwarding", f"net.ipv6.conf.{dev}.proxy_ndp"])
    base = RUN_DIR / "before-bridge.json"
    old_raw = base.read_text() if base.is_file() else None
    old = json.loads(old_raw) if old_raw is not None else None
    active_keys = set(keys)
    if old:
        keys.extend(k for k in old["sysctls"] if k not in keys and
                    (old["wwan_iface"] == wwan or f".{old['wwan_iface']}." not in k))
    snap = _snapshot_state(wwan, usb, keys)
    v4 = bearer["ipv4"]
    carrier = v4["address"]
    if old and (old["usb_iface"], old["nm"]["uuid"]) != (usb, snap["nm"]["uuid"]):
        raise ValueError("USB profile changed since bridge activation")
    v6 = bearer.get("ipv6") or {}
    changed = set()
    if old:
        if (old["wwan_iface"] != wwan or old["carrier"] != carrier or
                old.get("gateway", v4["gateway"]) != v4["gateway"]):
            changed.add("-4")
        if (old["wwan_iface"] != wwan or old.get("carrier6", v6.get("address")) != v6.get("address")
                or old.get("gateway6", v6.get("gateway")) != v6.get("gateway")):
            changed.add("-6")
    if mode == "bridge" and (not old or "-4" in changed) and not any(
            a.split("/")[0] == carrier for a in addresses(wwan, "-4")):
        raise ValueError("Bearer address does not match the cellular interface")
    baseline = _renew_base(old, snap, bearer, cfg["mgmt_ip"], changed) if changed else old
    try:
        if mode == "bridge":
            if changed:
                for link in baseline["links"]:
                    if link not in snap["links"]:
                        restore_link(link)
            if not old or changed:
                saved = dict(baseline or snap, carrier=carrier, gateway=v4["gateway"],
                             carrier6=v6.get("address"), gateway6=v6.get("gateway"))
                tmp = base.with_suffix(".tmp")
                tmp.write_text(json.dumps(saved))
                tmp.replace(base)
            for key in set(keys) - active_keys:
                sysctl_set(key, old["sysctls"][key])
            _bridge(cfg, dict(snap, links=(baseline or snap)["links"],
                              sysctls={k: v for k, v in snap["sysctls"].items() if k in active_keys}), bearer)
        else:
            if baseline:
                _restore_state(baseline)
            _nat(cfg, _snapshot_state(wwan, usb, keys) if old else snap)
            if not baseline and not any(a.split("/")[0] == carrier for a in addresses(wwan, "-4")):
                checked(["ip", "-4", "addr", "replace", f"{carrier}/{v4['prefix']}", "dev", wwan])
                checked(["ip", "-4", "route", "replace", f"{v4['gateway']}/32", "dev", wwan])
                checked(["ip", "-4", "route", "replace", "default", "via", v4["gateway"], "dev", wwan,
                         *_default_metric(snap, "-4")])
            base.unlink(missing_ok=True)
        if persist:
            save_config(cfg)
    except Exception as exc:
        errors = []
        try:
            _restore_state(snap)
        except Exception as rollback:
            errors.append(str(rollback))
        try:
            if old_raw is None:
                base.unlink(missing_ok=True)
            elif not base.exists() or base.read_text() != old_raw:
                tmp = base.with_suffix(".tmp")
                tmp.write_text(old_raw)
                tmp.replace(base)
        except OSError as rollback:
            errors.append(str(rollback))
        if errors:
            raise RuntimeError(f"{exc}. Incomplete rollback: " + "; ".join(errors)) from exc
        raise
    return {"ok": True, "mode": mode}


def apply_current(bounce=False, target=None, *, mode=None):
    try:
        RUN_DIR.mkdir(parents=True, exist_ok=True)
        with open(LOCK_PATH, "w") as lf:
            fcntl.flock(lf, fcntl.LOCK_EX | fcntl.LOCK_NB)
            cfg = load_config()
            if mode is not None:
                cfg["mode"] = mode
            return _transition(cfg, target, mode is not None)
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


def set_network_mode(mode, target=None):
    return apply_current(target=target, mode=mode)


GADGET_UNIT = Path("/etc/systemd/system/usb-gadget.service")
TEMPLATES = Path("/etc/gt/templates")


def _switch_gadget(profile, cfg, restart):
    if profile not in ("openstick", "gadget"):
        raise ValueError("Invalid usb_profile")
    if not GADGET_UNIT.is_file() or not re.search(
            r"^ExecStart=/usr/bin/gt load (?:openstick|dual)\.scheme dual\s*$",
            GADGET_UNIT.read_text(), re.M):
        raise ValueError("Unsupported USB gadget service")
    if not (TEMPLATES / "dual.scheme").is_file() or _check_tools(("/usr/bin/gt", "systemctl")):
        raise ValueError("Missing USB gadget tools or template")
    usb = cfg.get("usb_iface", "usb0")
    if usb != "usb0":
        raise ValueError("Gadget switching requires usb0")
    if restart:
        _preflight(cfg, None)
        uuid = nm_state(usb)["uuid"]
    template = TEMPLATES / "openstick.scheme"
    if not template.exists():
        template.write_text(OPENSTICK_SCHEME_TEMPLATE)
    scheme = "openstick.scheme" if profile == "openstick" else "dual.scheme"
    override = GADGET_UNIT.with_name(GADGET_UNIT.name + ".d") / "50-5gmodem.conf"
    override.parent.mkdir(exist_ok=True)
    old = override.read_bytes() if override.exists() else None
    tmp = override.with_suffix(".tmp")

    def activate():
        checked(["systemctl", "daemon-reload"])
        if restart:
            checked(["systemctl", "restart", "usb-gadget.service"], timeout=20)
            for _ in range(40):
                if Path("/sys/class/net", usb).exists():
                    break
                time.sleep(.25)
            checked(["nmcli", "connection", "up", "uuid", uuid, "ifname", usb], timeout=20)
            _transition(cfg, None, False)

    tmp.write_text(f"[Service]\nExecStart=\nExecStart=/usr/bin/gt load {scheme} dual\n")
    tmp.replace(override)
    try:
        activate()
        save_config(dict(cfg, usb_profile=profile))
    except Exception as exc:
        if old is None:
            override.unlink()
        else:
            tmp.write_bytes(old)
            tmp.replace(override)
        try:
            activate()
        except Exception as rollback:
            raise RuntimeError(f"{exc}. Incomplete gadget rollback: {rollback}") from exc
        raise
    return {"ok": True, "usb_profile": profile}


def apply_usb_profile(profile: str, restart_service: bool = True) -> dict[str, Any]:
    try:
        RUN_DIR.mkdir(parents=True, exist_ok=True)
        with open(LOCK_PATH, "w") as lf:
            fcntl.flock(lf, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return _switch_gadget(profile, load_config(), restart_service)
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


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
