#!/usr/bin/env python3
"""ModemManager + QMI + Thermal controller for OpenStick Debian."""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import subprocess
import threading
import time
from typing import Any

QMI_DEV = "/dev/wwan0qmi0"
AT_DEV = "/dev/wwan0at0"
_CACHE_LOCK = threading.Lock()
_USSD_LOCK = threading.Lock()
_SIM_OP_LOCK = threading.Lock()
_QMI_CACHE: tuple[float, dict[str, Any]] = (0.0, {})
_SIM_CACHE: tuple[float, str, dict[str, Any]] = (0.0, "", {})


def run_cmd(args: list[str], timeout: float = 12.0) -> tuple[int, str, str]:
    proc = subprocess.run(
        args,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        timeout=timeout,
    )
    return proc.returncode, proc.stdout, proc.stderr


def find_modem_id() -> str | None:
    rc, out, _ = run_cmd(["mmcli", "-L", "-J"], timeout=5)
    if rc != 0:
        return None
    try:
        data = json.loads(out)
    except ValueError:
        return None
    for path in data.get("modem-list") or []:
        if isinstance(path, str) and "/" in path:
            idx = path.rsplit("/", 1)[-1].strip()
            if idx.isdigit():
                return idx
    return None


def mm_clean(val: Any) -> str:
    if val is None:
        return ""
    s = str(val).strip()
    return "" if s in ("--", "unknown", "none") else s


def mm_json(args: list[str], timeout: float = 8.0) -> dict[str, Any]:
    rc, out, _ = run_cmd(["mmcli", *args, "-J"], timeout=timeout)
    if rc != 0:
        return {}
    try:
        data = json.loads(out)
        return data if isinstance(data, dict) else {}
    except ValueError:
        return {}


def normalize_timestamp(raw: str) -> str:
    s = (raw or "").strip()
    if not s:
        return ""
    # mmcli outputs e.g. 2026-12-13T20:00:00+03 -> openstick-api.uc expects +03:00 or Z
    m = re.fullmatch(
        r"(\d{4}-\d{2}-\d{2})T(\d{2}:\d{2}:\d{2})(\.\d+)?(Z|[+-]\d{2}(?::?\d{2})?)",
        s,
    )
    if not m:
        return s
    date_part, time_part, frac, tz = m.groups()
    frac = frac or ""
    if tz != "Z":
        if re.fullmatch(r"[+-]\d{2}", tz):
            tz = tz + ":00"
        elif re.fullmatch(r"[+-]\d{4}", tz):
            tz = tz[:3] + ":" + tz[3:]
    return f"{date_part}T{time_part}{frac}{tz}"


def read_temperatures() -> list[dict[str, Any]]:
    mapping = {
        "modem-thermal": "Modem",
        "gpu-thermal": "GPU",
        "cpu0-1-thermal": "CPU cores 0-1",
        "cpu2-3-thermal": "CPU cores 2-3",
    }
    sensors: list[dict[str, Any]] = []
    for zone in sorted(Path("/sys/class/thermal").glob("thermal_zone*")):
        try:
            ztype = (zone / "type").read_text().strip()
            name = mapping.get(ztype)
            if not name:
                continue
            temp_mc = int((zone / "temp").read_text().strip())
            celsius = round(temp_mc / 1000.0, 1)
            if -50 <= celsius <= 150:
                sensors.append({"name": name, "celsius": celsius})
        except (OSError, ValueError):
            continue
    return sensors


def read_qmi_radio() -> dict[str, Any]:
    global _QMI_CACHE
    now = time.monotonic()
    with _CACHE_LOCK:
        ts, cached = _QMI_CACHE
        if now - ts < 3.0 and cached:
            return dict(cached)

    info: dict[str, Any] = {}
    if not Path(QMI_DEV).exists():
        return info

    chunks: list[str] = []
    for action in ("--nas-get-signal-info", "--nas-get-rf-band-info", "--nas-get-cell-location-info"):
        rc, part, _ = run_cmd(["qmicli", "-d", QMI_DEV, "-p", action], timeout=4)
        if rc == 0 and part:
            chunks.append(part)
    out = "\n".join(chunks)
    if out:
        m = re.search(r"RSRP:\s*'(-?\d+(?:\.\d+)?)\s*dBm'", out)
        if m:
            info["rsrp"] = int(round(float(m.group(1))))
        m = re.search(r"RSRQ:\s*'(-?\d+(?:\.\d+)?)\s*dB'", out)
        if m:
            info["rsrq"] = int(round(float(m.group(1))))
        m = re.search(r"SNR:\s*'(-?\d+(?:\.\d+)?)\s*dB'", out)
        if m:
            info["sinr"] = round(float(m.group(1)), 1)
        m = re.search(r"RSSI:\s*'(-?\d+(?:\.\d+)?)\s*dBm'", out)
        if m:
            info["rssi"] = int(round(float(m.group(1))))
        m = re.search(r"RSCP:\s*'(-?\d+(?:\.\d+)?)\s*dBm'", out)
        if m:
            info["rscp"] = int(round(float(m.group(1))))
        m = re.search(r"ECIO:\s*'(-?\d+(?:\.\d+)?)\s*dB'", out)
        if m:
            info["ecio"] = round(float(m.group(1)), 1)

        m = re.search(r"Active Band Class:\s*'([^']+)'", out)
        if m:
            band_raw = m.group(1).strip()
            bm = re.search(r"eutran-(\d+)", band_raw, re.I)
            if bm:
                info["band"] = "B" + bm.group(1)
            else:
                um = re.search(r"utran-(\d+)", band_raw, re.I)
                info["band"] = ("B" + um.group(1)) if um else band_raw

        m = re.search(r"Active Channel:\s*'(\d+)'", out)
        if m:
            info["earfcn"] = int(m.group(1))

        m = re.search(r"Tracking Area Code:\s*'(\d+)'", out)
        if m:
            info["tac"] = int(m.group(1))
        m = re.search(r"Global Cell ID:\s*'(\d+)'", out)
        if m:
            cid = int(m.group(1))
            info["cid"] = cid
            if "band" in info and str(info["band"]).startswith("B"):
                info["enbid"] = cid >> 8
        m = re.search(r"Serving Cell ID:\s*'(\d+)'", out)
        if m:
            info["pci"] = int(m.group(1))
        m = re.search(r"LTE Timing Advance:\s*'(\d+)'", out)
        if m:
            ta = int(m.group(1))
            info["ta"] = ta
            info["bs_distance"] = ta * 150

        serv_pci = info.get("pci")
        neighbors: list[dict[str, Any]] = []
        sec = ""
        cur_earfcn: int | None = info.get("earfcn")
        cur_band: str = info.get("band") or ""
        cur_cell: dict[str, Any] | None = None

        def _flush_cell() -> None:
            nonlocal cur_cell
            if cur_cell and cur_cell.get("pci") is not None:
                cur_cell["serving"] = 1 if (sec == "intra" and serv_pci is not None and cur_cell["pci"] == serv_pci) else 0
                neighbors.append(cur_cell)
            cur_cell = None

        for raw_ln in out.splitlines():
            s = raw_ln.strip()
            if raw_ln.startswith("Intrafrequency LTE Info"):
                _flush_cell()
                sec = "intra"
                continue
            if raw_ln.startswith("Interfrequency LTE Info"):
                _flush_cell()
                sec = "inter"
                continue
            if raw_ln and not raw_ln[0].isspace():
                _flush_cell()
                sec = ""
                continue
            if not sec:
                continue
            em = re.search(r"EUTRA Absolute RF Channel Number:\s*'(\d+)'(?:\s*\(E-UTRA band\s*(\d+))?", s)
            if em:
                _flush_cell()
                cur_earfcn = int(em.group(1))
                cur_band = ("B" + em.group(2)) if em.group(2) else (info.get("band") or "")
                continue
            pm = re.match(r"Physical Cell ID:\s*'(\d+)'", s)
            if pm:
                _flush_cell()
                cur_cell = {
                    "pci": int(pm.group(1)),
                    "earfcn": cur_earfcn,
                    "band": cur_band,
                }
                continue
            if cur_cell is not None:
                for key in ("RSRQ", "RSRP", "RSSI"):
                    km = re.match(rf"{key}:\s*'(-?\d+(?:\.\d+)?)'", s)
                    if km:
                        cur_cell[key.lower()] = float(km.group(1))
        _flush_cell()
        if neighbors:
            info["neighbors"] = neighbors

    with _CACHE_LOCK:
        _QMI_CACHE = (now, dict(info))
    return info


def parse_modes(generic: dict[str, Any]) -> tuple[str, list[str]]:
    supported_raw = generic.get("supported-modes") or []
    avail = set()
    for item in supported_raw:
        allowed = item.get("allowed") if isinstance(item, dict) else []
        if isinstance(allowed, list):
            for m in allowed:
                avail.add(str(m).lower())

    available: list[str] = []
    if {"2g", "3g", "4g"}.intersection(avail):
        available.append("auto")
    for k in ("2g", "3g", "4g"):
        if k in avail:
            available.append(k)
    if not available:
        available = ["auto", "2g", "3g", "4g"]

    curr = generic.get("current-modes") or {}
    curr_allowed = curr.get("allowed") if isinstance(curr, dict) else []
    if not isinstance(curr_allowed, list):
        curr_allowed = []
    curr_set = {str(x).lower() for x in curr_allowed}
    if len(curr_set) > 1:
        mode = "auto"
    elif "4g" in curr_set:
        mode = "4g"
    elif "3g" in curr_set:
        mode = "3g"
    elif "2g" in curr_set:
        mode = "2g"
    else:
        mode = "auto"
    return mode, available


def map_technology(tech_list: Any) -> str:
    if isinstance(tech_list, list):
        joined = " ".join(str(x).lower() for x in tech_list)
    else:
        joined = str(tech_list or "").lower()
    if "lte" in joined:
        return "lte"
    if any(x in joined for x in ("hspa", "hsupa", "hsdpa")):
        return "hspa"
    if "umts" in joined or "3g" in joined:
        return "umts"
    if "edge" in joined:
        return "edge"
    if "gprs" in joined:
        return "gprs"
    if "gsm" in joined or "2g" in joined:
        return "gsm"
    return ""


def get_bearer_info(bearer_path: str | None = None) -> dict[str, Any]:
    if not bearer_path:
        mid = find_modem_id()
        if not mid:
            return {}
        mdata = mm_json(["-m", mid])
        bearers = ((mdata.get("modem") or {}).get("generic") or {}).get("bearers") or []
        if not bearers:
            return {}
        bearer_path = bearers[0]
    bid = str(bearer_path).rsplit("/", 1)[-1]
    if not bid.isdigit():
        return {}
    raw = mm_json(["-b", bid])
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
        "connected": mm_clean(status.get("connected")).lower() == "yes",
        "interface": mm_clean(status.get("interface")) or "wwan0",
        "apn": mm_clean(props.get("apn")),
        "ip_type": mm_clean(props.get("ip-type")),
        "start_date": mm_clean(stats.get("start-date")),
        "duration": int(stats["duration"]) if str(stats.get("duration", "")).isdigit() else 0,
        "rx_bytes": int(stats["bytes-rx"]) if str(stats.get("bytes-rx", "")).isdigit() else 0,
        "tx_bytes": int(stats["bytes-tx"]) if str(stats.get("bytes-tx", "")).isdigit() else 0,
        "ipv4": {
            "address": mm_clean(v4.get("address")),
            "prefix": int(v4["prefix"]) if str(v4.get("prefix", "")).isdigit() else 30,
            "gateway": mm_clean(v4.get("gateway")),
            "dns": [mm_clean(d) for d in (v4.get("dns") or []) if mm_clean(d)],
        },
        "ipv6": {
            "address": mm_clean(v6.get("address")),
            "prefix": int(v6["prefix"]) if str(v6.get("prefix", "")).isdigit() else 64,
            "gateway": mm_clean(v6.get("gateway")),
            "dns": [mm_clean(d) for d in (v6.get("dns") or []) if mm_clean(d)],
        },
    }


def get_sim_info(sim_path: str | None) -> dict[str, Any]:
    global _SIM_CACHE
    if not sim_path or "/" not in str(sim_path):
        return {"sim_state": "absent"}
    sid = str(sim_path).rsplit("/", 1)[-1].strip()
    if not sid.isdigit():
        return {"sim_state": "absent"}
    now = time.monotonic()
    with _CACHE_LOCK:
        ts, cached_sid, cached_data = _SIM_CACHE
        if cached_sid == sid and now - ts < 30.0 and cached_data:
            return dict(cached_data)
    raw = mm_json(["-i", sid], timeout=5)
    props = (raw.get("sim") or {}).get("properties") or {}
    if not isinstance(props, dict) or not props:
        return {}
    active = mm_clean(props.get("active")).lower() == "yes"
    data = {
        "sim_state": "ready" if active else "absent",
        "imsi": mm_clean(props.get("imsi")),
        "iccid": mm_clean(props.get("iccid")),
        "home_code": mm_clean(props.get("operator-code")),
        "home_operator": mm_clean(props.get("operator-name")),
    }
    with _CACHE_LOCK:
        _SIM_CACHE = (now, sid, dict(data))
    return data


def get_status() -> dict[str, Any]:
    mid = find_modem_id()
    temps = read_temperatures()
    if not mid:
        return {
            "modem": {"present": False},
            "temperatures": temps,
            "qmi": {},
        }

    mdata = mm_json(["-m", mid])
    modem = mdata.get("modem") or {}
    generic = modem.get("generic") or {}
    tgpp = modem.get("3gpp") or {}

    state = mm_clean(generic.get("state")).lower()
    connected = state == "connected"
    reg = mm_clean(tgpp.get("registration-state")).lower()
    if reg not in ("home", "roaming", "searching", "idle", "denied"):
        reg = "home" if connected else "idle"

    sig_obj = generic.get("signal-quality") or {}
    sig_val = sig_obj.get("value")
    try:
        signal = int(float(sig_val))
    except (TypeError, ValueError):
        signal = None

    mode, available = parse_modes(generic)
    technology = map_technology(generic.get("access-technologies"))
    operator = mm_clean(tgpp.get("operator-name")) or mm_clean(tgpp.get("operator-code"))
    own_nums = generic.get("own-numbers") or []
    phone = mm_clean(own_nums[0]) if own_nums else ""
    imei = mm_clean(tgpp.get("imei")) or mm_clean(generic.get("equipment-identifier"))

    supported_bands = [mm_clean(b) for b in (generic.get("supported-bands") or []) if mm_clean(b)]
    current_bands = [mm_clean(b) for b in (generic.get("current-bands") or []) if mm_clean(b)]

    bearers = generic.get("bearers") or []
    bearer = get_bearer_info(bearers[0]) if bearers else {}
    qmi = read_qmi_radio()
    sim_info = get_sim_info(generic.get("sim"))
    firmware = re.sub(r"\s{2,}", " ", mm_clean(generic.get("revision"))).strip()

    return {
        "modem": {
            "present": True,
            "id": mid,
            "connected": connected,
            "state": state or ("connected" if connected else "disconnected"),
            "registration": reg,
            "technology": technology,
            "mode": mode,
            "available": available,
            "signal": signal,
            "operator": operator,
            "operator_code": mm_clean(tgpp.get("operator-code")),
            "imei": imei,
            "phone": phone,
            "firmware": firmware,
            "imsi": sim_info.get("imsi", ""),
            "iccid": sim_info.get("iccid", ""),
            "sim_state": sim_info.get("sim_state", ""),
            "home_operator": sim_info.get("home_operator", ""),
            "home_code": sim_info.get("home_code", ""),
            "supported_bands": supported_bands,
            "current_bands": current_bands,
        },
        "bearer": bearer,
        "temperatures": temps,
        "qmi": qmi,
    }


def set_radio_mode(mode: str) -> tuple[bool, str]:
    mid = find_modem_id()
    if not mid:
        return False, "No modem found"
    mapping = {
        "auto": ["--set-allowed-modes=2g|3g|4g", "--set-preferred-mode=4g"],
        "4g": ["--set-allowed-modes=4g"],
        "3g": ["--set-allowed-modes=3g"],
        "2g": ["--set-allowed-modes=2g"],
    }
    args = mapping.get(mode)
    if not args:
        return False, f"Unsupported mode: {mode}"
    rc, out, err = run_cmd(["mmcli", "-m", mid, *args], timeout=20)
    return (rc == 0), (err or out).strip()


def set_bands(bands: list[str]) -> tuple[bool, str]:
    mid = find_modem_id()
    if not mid:
        return False, "No modem found"
    clean = [b.strip() for b in bands if re.fullmatch(r"[a-z0-9-]+", b.strip())]
    if not clean:
        return False, "No valid bands selected"
    rc, out, err = run_cmd(["mmcli", "-m", mid, f"--set-current-bands={'|'.join(clean)}"], timeout=20)
    return (rc == 0), (err or out).strip()


def list_sms(direction: str = "in") -> list[dict[str, Any]]:
    mid = find_modem_id()
    if not mid:
        return []
    raw = mm_json(["-m", mid, "--messaging-list-sms"], timeout=10)
    paths = raw.get("modem.messaging.sms")
    if not isinstance(paths, list):
        paths = ((raw.get("modem") or {}).get("messaging") or {}).get("sms") or []
    result: list[dict[str, Any]] = []
    for p in paths:
        sid = str(p).rsplit("/", 1)[-1].strip()
        if not sid.isdigit():
            continue
        sraw = mm_json(["-s", sid], timeout=6)
        sms = sraw.get("sms") or {}
        props = sms.get("properties") or {}
        content = sms.get("content") or {}
        pdu = mm_clean(props.get("pdu-type")).lower()
        is_out = pdu == "submit"
        if (direction == "out") != is_out:
            continue
        ts = normalize_timestamp(mm_clean(props.get("timestamp")))
        result.append(
            {
                "id": sid,
                "number": mm_clean(content.get("number")),
                "text": str(content.get("text") or ""),
                "time": ts,
                "state": mm_clean(props.get("state")),
            }
        )
    result.sort(key=lambda item: item.get("time") or "", reverse=True)
    return result


def send_sms(number: str, text: str) -> tuple[bool, str]:
    mid = find_modem_id()
    if not mid:
        return False, "No modem found"
    if not re.fullmatch(r"[0-9+*#]{1,24}", number):
        return False, "Invalid phone number"
    if not text or len(text) > 8192:
        return False, "Invalid message text"
    safe_text = text.replace("\\", "\\\\").replace("'", "\\'")
    rc, out, err = run_cmd(
        ["mmcli", "-m", mid, f"--messaging-create-sms=text='{safe_text}',number='{number}'"],
        timeout=15,
    )
    if rc != 0:
        return False, (err or out).strip()
    m = re.search(r"/org/freedesktop/ModemManager1/SMS/(\d+)", out)
    if not m:
        return False, "Created SMS ID not found"
    sid = m.group(1)
    rc2, out2, err2 = run_cmd(["mmcli", "-s", sid, "--send"], timeout=40)
    if rc2 != 0:
        return False, (err2 or out2).strip()
    return True, sid


def delete_sms(sms_id: str) -> tuple[bool, str]:
    mid = find_modem_id()
    if not mid:
        return False, "No modem found"
    if not str(sms_id).isdigit():
        return False, "Invalid SMS ID"
    rc, out, err = run_cmd(["mmcli", "-m", mid, f"--messaging-delete-sms={sms_id}"], timeout=12)
    return (rc == 0), (err or out).strip()


def _at_write(cmd: bytes) -> None:
    fd = os.open(AT_DEV, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
    try:
        os.write(fd, cmd)
    finally:
        os.close(fd)


def _ussd_status(mid: str) -> tuple[str, str, str]:
    st = mm_json(["-m", mid, "--3gpp-ussd-status"], timeout=5)
    u = ((st.get("modem") or {}).get("3gpp") or {}).get("ussd") or {}
    if not isinstance(u, dict):
        return "", "", ""
    state = mm_clean(u.get("status")).lower()
    notif = mm_clean(u.get("network-notification"))
    req = mm_clean(u.get("network-request"))
    return state, "" if notif == "--" else notif, "" if req == "--" else req


def ussd(action: str, code: str = "") -> tuple[bool, dict[str, Any]]:
    mid = find_modem_id()
    if not mid:
        return False, {"reply": "", "actionRequired": False, "error": "No modem found"}
    if action == "cancel":
        with _USSD_LOCK:
            rc, _, _ = run_cmd(["mmcli", "-m", mid, "--3gpp-ussd-cancel"], timeout=10)
            if rc != 0:
                try:
                    _at_write(b"AT+CUSD=2\r")
                except OSError:
                    pass
        return True, {"reply": "", "actionRequired": False}
    if action not in ("initiate", "respond"):
        return False, {"reply": "", "actionRequired": False, "error": "Invalid USSD action"}
    if not re.fullmatch(r"[0-9*#+]{1,64}", code or ""):
        return False, {"reply": "", "actionRequired": False, "error": "Invalid USSD code"}

    # On MSM8916 QMI Voice, single-shot USSD (*100#) populates NetworkNotification
    # and then mmcli exits with 'Aborted: USSD terminated by network' when the network
    # closes the session. Interactive USSD (*111#) exits 0 with 'user-response'.
    with _USSD_LOCK:
        st0, _, _ = _ussd_status(mid)
        if action == "initiate" and st0 not in ("", "idle"):
            rc_c, _, _ = run_cmd(["mmcli", "-m", mid, "--3gpp-ussd-cancel"], timeout=8)
            if rc_c != 0:
                try:
                    _at_write(b"AT+CUSD=2\r")
                    time.sleep(0.3)
                except OSError:
                    pass

        flag = "--3gpp-ussd-initiate" if action == "initiate" else "--3gpp-ussd-respond"
        rc, out, err = run_cmd(["mmcli", "-m", mid, f"{flag}={code}"], timeout=35)
        if rc != 0 and action == "initiate" and "WrongState" in (err or out):
            run_cmd(["mmcli", "-m", mid, "--3gpp-ussd-cancel"], timeout=8)
            rc, out, err = run_cmd(["mmcli", "-m", mid, f"{flag}={code}"], timeout=35)
        st, notif, req = _ussd_status(mid)
        if rc == 0:
            reply = out.strip()
            m = re.search(r"(?:new reply from network|response|reply):\s*'?(.*?)'?\s*$", reply, re.S | re.I)
            if m:
                reply = m.group(1).strip()
            if not reply:
                reply = req if st == "user-response" else notif
            return True, {"reply": reply, "actionRequired": st == "user-response"}

        err_msg = (err or out).strip()
        if ("Aborted" in err_msg or "terminated by network" in err_msg) and notif:
            return True, {"reply": notif, "actionRequired": False}
        return False, {"reply": err_msg, "actionRequired": False}


def build_remote_tele() -> dict[str, Any]:
    st = get_status()
    m = st.get("modem") or {}
    if not m.get("present"):
        return {}
    q = st.get("qmi") or {}
    temps = st.get("temperatures") or []
    temp_pairs: dict[str, float] = {}
    for t in temps:
        n = str(t.get("name", ""))
        v = t.get("celsius")
        if v is None:
            continue
        if n == "Modem":
            temp_pairs["modem"] = v
        elif n == "GPU":
            temp_pairs["gpu"] = v
        elif "CPU" in n:
            temp_pairs["cpu"] = max(v, temp_pairs.get("cpu", -99.0))
    tech_map = {"lte": "4G", "hspa": "3G", "umts": "3G", "edge": "2G", "gprs": "2G", "gsm": "2G"}
    out: dict[str, Any] = {
        "model": "OpenStick MSM8916",
        "oper": m.get("operator") or "",
        "mode": tech_map.get(m.get("technology", ""), "4G"),
        "sig": m.get("signal") if m.get("signal") is not None else 0,
    }
    for k in ("band", "rsrp", "rsrq", "sinr"):
        if q.get(k) is not None:
            out[k] = q[k]
    if "modem" in temp_pairs:
        out["temp"] = temp_pairs["modem"]
    if temp_pairs:
        out["temps"] = " ".join(f"{k}={v}" for k, v in temp_pairs.items())
    if m.get("phone"):
        out["phone"] = m["phone"]
    return out


def get_gps() -> dict[str, Any]:
    mid = find_modem_id()
    if not mid:
        return {"supported": False, "enabled": False, "sources": [], "location": {}}
    st = mm_json(["-m", mid, "--location-status"], timeout=6)
    loc = (st.get("modem") or {}).get("location") or {}
    caps = [str(x).lower() for x in (loc.get("capabilities") or [])]
    enabled_list = [str(x).lower() for x in (loc.get("enabled") or [])]
    sources = [s for s in ("gps-nmea", "gps-raw") if s in caps]
    if not sources:
        return {"supported": False, "enabled": False, "sources": [], "location": {}}
    is_on = any(s in enabled_list for s in ("gps-nmea", "gps-raw"))
    location = mm_json(["-m", mid, "--location-get"], timeout=6) if is_on else {}
    return {
        "supported": True,
        "enabled": is_on,
        "sources": sources,
        "location": location,
    }


def set_gps(enable: bool) -> tuple[bool, dict[str, Any]]:
    mid = find_modem_id()
    if not mid:
        return False, {"ok": False, "enabled": False, "error": "No modem found"}
    st = mm_json(["-m", mid, "--location-status"], timeout=6)
    loc = (st.get("modem") or {}).get("location") or {}
    caps = [str(x).lower() for x in (loc.get("capabilities") or [])]
    sources = [s for s in ("gps-nmea", "gps-raw") if s in caps]
    if not sources:
        return False, {"ok": False, "enabled": False, "error": "GNSS not supported"}
    prefix = "--location-enable-" if enable else "--location-disable-"
    flags = [f"{prefix}{s}" for s in sources]
    rc, out, err = run_cmd(["mmcli", "-m", mid, *flags], timeout=10)
    if rc == 0 and enable:
        run_cmd(["mmcli", "-m", mid, "--location-set-gps-refresh-rate=2"], timeout=5)
        if Path(QMI_DEV).exists():
            run_cmd(
                ["qmicli", "-p", "-d", QMI_DEV, "--loc-set-nmea-types=gga|rmc|gsa|gsv|vtg"],
                timeout=4,
            )
    return (
        rc == 0,
        {
            "ok": rc == 0,
            "enabled": enable if rc == 0 else not enable,
            "error": "" if rc == 0 else (err or out).strip(),
        },
    )


def read_uim_card_status() -> tuple[str, str]:
    if not Path(QMI_DEV).exists():
        return "", ""
    rc, out, _ = run_cmd(["qmicli", "-p", "-d", QMI_DEV, "--uim-get-card-status"], timeout=4)
    if rc != 0 or not out:
        return "", ""
    card = ""
    app = ""
    m_c = re.search(r"Card state:\s*'([^']+)'", out)
    if m_c:
        card = m_c.group(1).strip().lower()
    m_a = re.search(r"Application state:\s*'([^']+)'", out)
    if m_a:
        app = m_a.group(1).strip().lower()
    return card, app


def read_live_sim_iccid() -> tuple[bool, str]:
    if not Path(QMI_DEV).exists():
        return False, ""
    rc, out, _ = run_cmd(
        ["qmicli", "-p", "-d", QMI_DEV, "--uim-read-transparent=0x3F00,0x2FE2"],
        timeout=4,
    )
    if rc != 0 or "SW1: '0x90'" not in out or "SW2: '0x00'" not in out:
        return False, ""
    m = re.search(r"Read result:\s*\n\s*([0-9A-Fa-f:]+)", out)
    if not m:
        return False, ""
    hx = m.group(1).strip().upper()
    if not hx or hx.replace(":", "").strip("F") == "":
        return False, ""
    return True, hx


def power_cycle_uim() -> bool:
    if not Path(QMI_DEV).exists():
        return False
    run_cmd(["qmicli", "-p", "-d", QMI_DEV, "--uim-sim-power-off=1"], timeout=5)
    time.sleep(0.6)
    rc, _, _ = run_cmd(["qmicli", "-p", "-d", QMI_DEV, "--uim-sim-power-on=1"], timeout=5)
    time.sleep(1.5)
    return rc == 0


def _clear_caches() -> None:
    global _QMI_CACHE, _SIM_CACHE
    with _CACHE_LOCK:
        _QMI_CACHE = (0.0, {})
        _SIM_CACHE = (0.0, "", {})


def _bring_up_lte_and_apply(apply_fn: Any) -> None:
    deadline = time.monotonic() + 28.0
    tried_up = False
    while time.monotonic() < deadline:
        mid = find_modem_id()
        if mid:
            mdata = mm_json(["-m", mid], timeout=6)
            generic = (mdata.get("modem") or {}).get("generic") or {}
            state = mm_clean(generic.get("state")).lower()
            if state == "connected":
                time.sleep(0.5)
                if apply_fn is not None:
                    try:
                        apply_fn(bounce=True)
                    except Exception:
                        pass
                return
            if state == "registered" and not tried_up:
                tried_up = True
                run_cmd(["nmcli", "connection", "up", "lte"], timeout=15)
            elif state == "failed":
                return
        time.sleep(1.5)


def reinit_modem_for_sim(power_cycle: bool = True, apply_fn: Any = None, sync_wait: bool = False) -> tuple[bool, str]:
    with _SIM_OP_LOCK:
        _clear_caches()
        if power_cycle:
            power_cycle_uim()
        rc, out, err = run_cmd(["systemctl", "restart", "ModemManager"], timeout=20)
        _clear_caches()
    if rc == 0:
        if sync_wait:
            _bring_up_lte_and_apply(apply_fn)
        elif apply_fn is not None:
            threading.Thread(target=_bring_up_lte_and_apply, args=(apply_fn,), daemon=True).start()
    return (rc == 0), (err or out).strip()


def refresh_sim(apply_fn: Any = None) -> tuple[bool, dict[str, Any]]:
    ok, msg = reinit_modem_for_sim(power_cycle=True, apply_fn=apply_fn, sync_wait=False)
    return ok, {"ok": ok, "error": "" if ok else msg}


def sim_hotplug_loop(apply_fn: Any = None) -> None:
    # Let initial ModemManager + NetworkManager startup settle cleanly.
    time.sleep(12.0)
    known_present: bool | None = None
    known_iccid = ""
    miss_streak = 0

    while True:
        time.sleep(6.0)
        if _USSD_LOCK.locked() or _SIM_OP_LOCK.locked() or not Path(QMI_DEV).exists():
            continue
        try:
            mid = find_modem_id()
            mm_state = ""
            fail_reason = ""
            sim_path = ""
            if mid:
                mdata = mm_json(["-m", mid], timeout=6)
                generic = (mdata.get("modem") or {}).get("generic") or {}
                mm_state = mm_clean(generic.get("state")).lower()
                fail_reason = mm_clean(generic.get("state-failed-reason")).lower()
                sim_path = mm_clean(generic.get("sim"))

            if mm_state in ("initializing", "enabling", "disabling"):
                miss_streak = 0
                continue

            no_sim_in_mm = (not mid) or (mm_state == "failed" and "sim" in fail_reason) or (mm_state == "failed" and not sim_path) or (not sim_path and mm_state != "locked")
            if no_sim_in_mm:
                miss_streak = 0
                card, _ = read_uim_card_status()
                if card != "present":
                    # Tray on OpenStick lacks a physical card-detect pin; cycle UIM power so a newly inserted card powers up.
                    with _SIM_OP_LOCK:
                        power_cycle_uim()
                    card, _ = read_uim_card_status()
                ok_ic, live_ic = read_live_sim_iccid()
                if card == "present" or ok_ic:
                    print(f"[sim-hotplug] SIM detected while modem uninitialized (card={card}), restarting ModemManager", flush=True)
                    ok, _ = reinit_modem_for_sim(power_cycle=False, apply_fn=apply_fn, sync_wait=True)
                    if ok:
                        _, live_ic2 = read_live_sim_iccid()
                        known_present = True
                        known_iccid = live_ic2 or live_ic
                else:
                    known_present = False
                    known_iccid = ""
                continue

            ok_ic, live_ic = read_live_sim_iccid()
            if ok_ic:
                miss_streak = 0
                if known_present is None or not known_iccid:
                    known_present = True
                    known_iccid = live_ic
                elif live_ic != known_iccid:
                    print(f"[sim-hotplug] SIM ICCID changed ({known_iccid} -> {live_ic}), reinitializing", flush=True)
                    ok, _ = reinit_modem_for_sim(power_cycle=True, apply_fn=apply_fn, sync_wait=True)
                    if ok:
                        ok2, ic2 = read_live_sim_iccid()
                        known_present = ok2
                        known_iccid = ic2 if ok2 else ""
                continue

            # EF_ICCID failed while MM had an active SIM: confirm twice before touching the active modem.
            miss_streak += 1
            if miss_streak >= 2:
                print("[sim-hotplug] Active SIM stopped responding, cycling UIM and restarting ModemManager", flush=True)
                reinit_modem_for_sim(power_cycle=True, apply_fn=apply_fn, sync_wait=True)
                ok2, ic2 = read_live_sim_iccid()
                known_present = ok2
                known_iccid = ic2 if ok2 else ""
                miss_streak = 0
        except Exception as exc:
            print(f"[sim-hotplug] watcher error: {exc}", flush=True)
