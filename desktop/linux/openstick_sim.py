"""SIM hot-insert / hot-swap watcher and manual SIM refresh for OpenStick."""
from __future__ import annotations

import json
from pathlib import Path
import re
import subprocess
import threading
import time
from typing import Any

QMI_DEV = "/dev/wwan0qmi0"
_SIM_OP_LOCK = threading.Lock()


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


def _find_modem_id() -> str | None:
    rc, out, _ = _run(["mmcli", "-L", "-J"], timeout=5.0)
    if rc == 0 and out:
        try:
            items = json.loads(out).get("modem-list") or []
            if items:
                return str(items[0]).rsplit("/", 1)[-1]
        except (json.JSONDecodeError, ValueError):
            pass
    rc, out, _ = _run(["mmcli", "-L"], timeout=5.0)
    if rc == 0:
        m = re.search(r"/Modem/(\d+)", out)
        if m:
            return m.group(1)
    return None


def read_uim_card_status() -> tuple[str, str]:
    if not Path(QMI_DEV).exists():
        return "", ""
    rc, out, _ = _run(["qmicli", "-p", "-d", QMI_DEV, "--uim-get-card-status"], timeout=4.0)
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
    rc, out, _ = _run(
        ["qmicli", "-p", "-d", QMI_DEV, "--uim-read-transparent=0x3F00,0x2FE2"],
        timeout=4.0,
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
    _run(["qmicli", "-p", "-d", QMI_DEV, "--uim-sim-power-off=1"], timeout=5.0)
    time.sleep(0.6)
    rc, _, _ = _run(["qmicli", "-p", "-d", QMI_DEV, "--uim-sim-power-on=1"], timeout=5.0)
    time.sleep(1.5)
    return rc == 0


def _bring_up_lte_and_apply(apply_fn: Any) -> None:
    deadline = time.monotonic() + 28.0
    tried_up = False
    while time.monotonic() < deadline:
        mid = _find_modem_id()
        if mid:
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
            if state == "registered" and not tried_up:
                tried_up = True
                _run(["nmcli", "connection", "up", "lte"], timeout=15.0)
            elif state == "failed":
                return
        time.sleep(1.5)


def reinit_modem_for_sim(power_cycle: bool = True, apply_fn: Any = None, sync_wait: bool = False) -> tuple[bool, str]:
    with _SIM_OP_LOCK:
        if power_cycle:
            power_cycle_uim()
        rc, out, err = _run(["systemctl", "restart", "ModemManager"], timeout=20.0)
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
    time.sleep(12.0)
    known_present: bool | None = None
    known_iccid = ""
    miss_streak = 0

    while True:
        time.sleep(6.0)
        if _SIM_OP_LOCK.locked() or not Path(QMI_DEV).exists():
            continue
        try:
            mid = _find_modem_id()
            mm_state = ""
            fail_reason = ""
            sim_path = ""
            if mid:
                mdata = _mm_json(["-m", mid], timeout=6.0)
                generic = (mdata.get("modem") or {}).get("generic") or {}
                mm_state = _mm_clean(generic.get("state")).lower()
                fail_reason = _mm_clean(generic.get("state-failed-reason")).lower()
                sim_path = _mm_clean(generic.get("sim"))

            if mm_state in ("initializing", "enabling", "disabling"):
                miss_streak = 0
                continue

            no_sim_in_mm = (
                (not mid)
                or (mm_state == "failed" and "sim" in fail_reason)
                or (mm_state == "failed" and not sim_path)
                or (not sim_path and mm_state != "locked")
            )
            if no_sim_in_mm:
                miss_streak = 0
                card, _ = read_uim_card_status()
                if card != "present":
                    with _SIM_OP_LOCK:
                        power_cycle_uim()
                    card, _ = read_uim_card_status()
                ok_ic, live_ic = read_live_sim_iccid()
                if card == "present" or ok_ic:
                    print(f"[sim-hotplug] SIM detected (card={card}), restarting ModemManager", flush=True)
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

            miss_streak += 1
            if miss_streak >= 2:
                print("[sim-hotplug] Active SIM stopped responding, reinitializing ModemManager", flush=True)
                reinit_modem_for_sim(power_cycle=True, apply_fn=apply_fn, sync_wait=True)
                ok2, ic2 = read_live_sim_iccid()
                known_present = ok2
                known_iccid = ic2 if ok2 else ""
                miss_streak = 0
        except Exception as exc:
            print(f"[sim-hotplug] watcher error: {exc}", flush=True)
