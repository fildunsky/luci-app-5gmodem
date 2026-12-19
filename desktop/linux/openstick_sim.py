"""Per-modem SIM hot-insert/hot-swap watcher and refresh for OpenStick."""
from __future__ import annotations

import json
from pathlib import Path
import re
import subprocess
import threading
import time
from typing import Any

_LOCKS_GUARD = threading.Lock()
_MODEM_LOCKS: dict[str, threading.Lock] = {}


def _modem_lock(modem_id: str) -> threading.Lock:
    with _LOCKS_GUARD:
        lock = _MODEM_LOCKS.get(modem_id)
        if lock is None:
            lock = threading.Lock()
            _MODEM_LOCKS[modem_id] = lock
        return lock


def _run(args: list[str], timeout: float = 12.0) -> tuple[int, str, str]:
    try:
        proc = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
        return proc.returncode, proc.stdout or "", proc.stderr or ""
    except (OSError, subprocess.TimeoutExpired) as exc:
        return 1, "", str(exc)


def _mm_clean(val: Any) -> str:
    if val is None:
        return ""
    s = str(val).strip()
    return "" if s in ("--", "unknown", "none") else s


def _mm_json(args: list[str], timeout: float = 6.0) -> dict[str, Any]:
    rc, out, _ = _run(["mmcli", "-J", *args], timeout=timeout)
    if rc != 0 or not out:
        return {}
    try:
        data = json.loads(out)
        return data if isinstance(data, dict) else {}
    except json.JSONDecodeError:
        return {}


def modem_index(modem_id: str) -> str:
    path = modem_id.removeprefix("mm:").strip()
    if re.fullmatch(r"/org/freedesktop/ModemManager1/Modem/\d+", path):
        return path.rsplit("/", 1)[-1]
    if path.isdigit():
        return path
    return ""


def qmi_device(primary_port: str) -> str:
    name = (primary_port or "").strip()
    if not re.fullmatch(r"(?:cdc-wdm[0-9]+|wwan[0-9]+qmi[0-9]+)", name):
        return ""
    return f"/dev/{name}"


def resolve_slot(mid: str, hint: Any = None) -> int:
    try:
        slot = int(hint)
        if slot >= 1:
            return slot
    except (TypeError, ValueError):
        pass
    if mid:
        mdata = _mm_json(["-m", mid], timeout=6.0)
        generic = (mdata.get("modem") or {}).get("generic") or {}
        raw = generic.get("primary-sim-slot")
        try:
            slot = int(raw)
            if slot >= 1:
                return slot
        except (TypeError, ValueError):
            pass
    return 1


def resolve_connection(target: dict[str, Any]) -> str:
    conn = str(target.get("connection") or "").strip()
    if conn:
        return conn
    port = str(target.get("primary_port") or "").strip()
    if not port:
        return ""
    rc, out, _ = _run(["nmcli", "-t", "-f", "UUID,DEVICE", "connection", "show", "--active"], timeout=5.0)
    if rc != 0 or not out:
        return ""
    for line in out.splitlines():
        uuid, _, dev = line.partition(":")
        if dev.strip() == port and uuid.strip():
            return uuid.strip()
    return ""


def target_from_modem(modem: dict[str, Any]) -> dict[str, Any] | None:
    if not isinstance(modem, dict) or modem.get("transport") != "mm" or modem.get("control") != "qmi":
        return None
    modem_id = str(modem.get("id") or "")
    mid = modem_index(modem_id)
    primary_port = str(modem.get("primary_port") or "").strip()
    qmi_dev = qmi_device(primary_port)
    if not mid or not qmi_dev:
        return None
    conn = modem.get("connection") if isinstance(modem.get("connection"), dict) else {}
    return {
        "modem_id": modem_id,
        "modem_index": mid,
        "primary_port": primary_port,
        "qmi_dev": qmi_dev,
        "slot": resolve_slot(mid, modem.get("active_slot")),
        "connection": str(conn.get("uuid") or conn.get("id") or "").strip(),
    }


def read_uim_card_status(qmi_dev: str, slot: int = 1) -> tuple[str, str, str]:
    if not qmi_dev or not Path(qmi_dev).exists():
        return "error", "", ""
    rc, out, _ = _run(["qmicli", "-p", "-d", qmi_dev, "--uim-get-card-status"], timeout=4.0)
    if rc != 0 or not out:
        return "error", "", ""
    block = out
    m_slot = re.search(rf"Slot \[{slot}\]:(.*?)(?:\n\s*Slot \[|\Z)", out, re.S)
    if m_slot:
        block = m_slot.group(1)
    elif "Slot [" in out or slot != 1:
        return "error", "", ""
    card = ""
    app = ""
    m_c = re.search(r"Card state:\s*'([^']+)'", block)
    if m_c:
        card = m_c.group(1).strip().lower()
    m_a = re.search(r"Application state:\s*'([^']+)'", block)
    if m_a:
        app = m_a.group(1).strip().lower()
    return ("ok" if card else "error"), card, app


def read_live_sim_iccid(qmi_dev: str) -> tuple[str, str]:
    if not qmi_dev or not Path(qmi_dev).exists():
        return "error", ""
    rc, out, err = _run(
        ["qmicli", "-p", "-d", qmi_dev, "--uim-read-transparent=0x3F00,0x2FE2"],
        timeout=4.0,
    )
    if rc != 0 or not out:
        combined = (err or out).lower()
        if "absent" in combined or "not inserted" in combined or "no card" in combined:
            return "absent", ""
        return "error", ""
    if "SW1: '0x90'" not in out or "SW2: '0x00'" not in out:
        return "error", ""
    m = re.search(r"Read result:\s*\n\s*([0-9A-Fa-f:]+)", out)
    if not m:
        return "error", ""
    hx = m.group(1).strip().upper()
    if not re.fullmatch(r"(?:[A-F0-9]{2}:){9}[A-F0-9]{2}", hx) or not hx.replace(":", "").strip("F"):
        return "error", ""
    return "ok", hx


def power_cycle_uim(qmi_dev: str, slot: int) -> tuple[bool, str]:
    if not qmi_dev or not Path(qmi_dev).exists():
        return False, "QMI device unavailable"
    if slot < 1:
        return False, "Invalid SIM slot"
    rc_off, out_off, err_off = _run(["qmicli", "-p", "-d", qmi_dev, f"--uim-sim-power-off={slot}"], timeout=5.0)
    if rc_off != 0:
        msg = (err_off or out_off).strip().lower()
        if "already" not in msg and "powered down" not in msg and "no effect" not in msg:
            return False, (err_off or out_off).strip() or "Failed to power off SIM slot"
    time.sleep(0.6)
    rc_on, out_on, err_on = _run(["qmicli", "-p", "-d", qmi_dev, f"--uim-sim-power-on={slot}"], timeout=5.0)
    if rc_on != 0:
        return False, (err_on or out_on).strip() or "Failed to power on SIM slot"
    time.sleep(1.5)
    return True, ""


def classify_sim_state(generic: dict[str, Any]) -> str:
    mm_state = _mm_clean(generic.get("state")).lower()
    fail_reason = _mm_clean(generic.get("state-failed-reason")).lower()
    sim_path = _mm_clean(generic.get("sim"))
    unlock_required = _mm_clean(generic.get("unlock-required")).lower()
    if mm_state in ("initializing", "enabling", "disabling"):
        return "busy"
    if mm_state == "locked" or unlock_required not in ("", "none"):
        return "locked"
    if mm_state == "connected":
        return "active"
    if (mm_state == "failed" and "sim" in fail_reason) or (mm_state == "failed" and not sim_path) or not sim_path:
        return "absent"
    return "active"


def _bring_up_connection(mid: str, connection: str, apply_fn: Any) -> None:
    deadline = time.monotonic() + 28.0
    tried_up = False
    while time.monotonic() < deadline:
        mdata = _mm_json(["-m", mid], timeout=6.0)
        generic = (mdata.get("modem") or {}).get("generic") or {}
        state = _mm_clean(generic.get("state")).lower()
        if state == "connected":
            time.sleep(0.5)
            if apply_fn is not None:
                try:
                    apply_fn(bounce=True)
                except Exception:
                    pass
            return
        if state == "registered" and connection and not tried_up:
            tried_up = True
            _run(["nmcli", "connection", "up", connection], timeout=15.0)
        elif state in ("failed", "locked"):
            return
        time.sleep(1.5)


def _same_port_slot(generic, target):
    slot = _mm_clean(generic.get("primary-sim-slot"))
    return (bool(generic) and generic.get("primary-port") == target.get("primary_port")
            and (slot or "1") == str(target["slot"]))


def reinit_modem_for_sim(
    target: dict[str, Any],
    power_cycle: bool = True,
    apply_fn: Any = None,
    sync_wait: bool = False,
) -> tuple[bool, str]:
    modem_id = str(target.get("modem_id") or "")
    mid = str(target.get("modem_index") or modem_index(modem_id))
    qmi_dev = str(target.get("qmi_dev") or qmi_device(str(target.get("primary_port") or "")))
    slot = int(target.get("slot") or 1)
    if not mid or not qmi_dev:
        return False, "Modem target incomplete"
    connection = resolve_connection(target)
    with _modem_lock(modem_id or mid):
        live = (_mm_json(["-m", mid]).get("modem") or {}).get("generic") or {}
        if (not _same_port_slot(live, target)
                or classify_sim_state(live) in ("busy", "locked")):
            return False, "Modem or SIM slot changed or unavailable"
        if power_cycle:
            ok_pwr, err_pwr = power_cycle_uim(qmi_dev, slot)
            if not ok_pwr:
                return False, err_pwr
        rc, out, err = _run(["mmcli", "-m", mid, "--reset"], timeout=20.0)
    if rc != 0:
        return False, (err or out).strip() or "Failed to reset modem"
    if sync_wait:
        _bring_up_connection(mid, connection, apply_fn)
    elif apply_fn is not None or connection:
        threading.Thread(
            target=_bring_up_connection,
            args=(mid, connection, apply_fn),
            daemon=True,
        ).start()
    return True, ""


def refresh_sim(target: dict[str, Any], apply_fn: Any = None) -> tuple[bool, dict[str, Any]]:
    ok, msg = reinit_modem_for_sim(target, power_cycle=True, apply_fn=apply_fn, sync_wait=False)
    return ok, {"ok": ok, "error": "" if ok else msg}


def sim_hotplug_step(
    target: dict[str, Any],
    state: dict[str, Any],
    apply_fn: Any = None,
    max_absent_retries: int = 3,
) -> None:
    modem_id = str(target.get("modem_id") or "")
    mid = str(target.get("modem_index") or modem_index(modem_id))
    qmi_dev = str(target.get("qmi_dev") or qmi_device(str(target.get("primary_port") or "")))
    slot = int(target.get("slot") or 1)
    if not mid or not qmi_dev or not Path(qmi_dev).exists():
        return
    if _modem_lock(modem_id or mid).locked():
        return

    mdata = _mm_json(["-m", mid], timeout=6.0)
    generic = (mdata.get("modem") or {}).get("generic") or {}
    if not _same_port_slot(generic, target):
        return
    kind = classify_sim_state(generic)
    if kind in ("busy", "locked"):
        return

    if kind == "absent":
        attempts = int(state.get("absent_attempts") or 0)
        st_card, card, _ = read_uim_card_status(qmi_dev, slot)
        if st_card != "ok":
            return
        # Limit only power cycles. Keep passive detection alive after the limit.
        if card == "absent":
            state.update(known_present=False, known_iccid="", detected="")
            if attempts >= max_absent_retries:
                return
            state["absent_attempts"] = attempts + 1
            with _modem_lock(modem_id or mid):
                ok_pwr, _ = power_cycle_uim(qmi_dev, slot)
            if not ok_pwr:
                return
            st_card, card, _ = read_uim_card_status(qmi_dev, slot)
            if st_card != "ok":
                return
        if card == "present":
            ic_status, live_ic = read_live_sim_iccid(qmi_dev)
            if ic_status == "ok" and state.get("detected") != live_ic:
                state["detected"] = live_ic
                print("[sim-hotplug] SIM detected, reinitializing modem", flush=True)
                ok, _ = reinit_modem_for_sim(target, power_cycle=False, apply_fn=apply_fn, sync_wait=True)
                if ok:
                    state["absent_attempts"] = 0
                    state["known_present"] = True
                    state["known_iccid"] = live_ic
        else:
            state["known_present"] = False
            state["known_iccid"] = ""
        return

    state.update(absent_attempts=0, detected="")
    ic_status, live_ic = read_live_sim_iccid(qmi_dev)
    if ic_status == "ok":
        known_iccid = str(state.get("known_iccid") or "")
        if not state.get("known_present") or not known_iccid:
            state["known_present"] = True
            state["known_iccid"] = live_ic
        elif live_ic != known_iccid:
            print("[sim-hotplug] SIM card changed, reinitializing modem", flush=True)
            ok, _ = reinit_modem_for_sim(target, power_cycle=True, apply_fn=apply_fn, sync_wait=True)
            if ok:
                ic2_status, ic2 = read_live_sim_iccid(qmi_dev)
                state["known_present"] = ic2_status == "ok"
                state["known_iccid"] = ic2 if ic2_status == "ok" else ""
        return

    if ic_status == "absent" and state.get("known_present") is not False:
        status, card, _ = read_uim_card_status(qmi_dev, slot)
        if status != "ok" or card != "absent":
            return
        print("[sim-hotplug] Active SIM removed, reinitializing modem", flush=True)
        reinit_modem_for_sim(target, power_cycle=True, apply_fn=apply_fn, sync_wait=True)
        ic2_status, ic2 = read_live_sim_iccid(qmi_dev)
        state["known_present"] = ic2_status == "ok"
        state["known_iccid"] = ic2 if ic2_status == "ok" else ""


def sim_hotplug_loop(
    target_fn: Any,
    apply_fn: Any = None,
    max_absent_retries: int = 3,
    poll_interval: float = 6.0,
    startup_delay: float = 12.0,
) -> None:
    time.sleep(startup_delay)
    states: dict[tuple[str, int], dict[str, Any]] = {}
    while True:
        time.sleep(poll_interval)
        try:
            target = target_fn() if callable(target_fn) else None
            if not target:
                continue
            key = (target["qmi_dev"], target["slot"])
            state = states.setdefault(key, {"known_present": None, "known_iccid": "", "absent_attempts": 0})
            sim_hotplug_step(target, state, apply_fn=apply_fn, max_absent_retries=max_absent_retries)
        except Exception as exc:
            print(f"[sim-hotplug] watcher error: {exc}", flush=True)
