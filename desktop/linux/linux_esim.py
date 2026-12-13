"""Adapter for the shared eSIM view. Only a deliberate read can lease a modem."""
from collections import deque
import json
import os
from pathlib import Path
import re
from secrets import token_hex
import subprocess
from threading import Lock, Thread, Timer
from time import monotonic

from gi.repository import GLib

from features import routes
from modem import MODEM, ModemLease
from profile_catalog import control_type


def failure(message):
    return {"type": "lpa", "payload": {"code": -1, "message": message}}


def binary():
    for root in (Path(__file__).resolve().parents[2], Path.home() / ".local/lib/5gmodem"):
        path = root / "lpac/lpac"
        if path.is_file() and os.access(path, os.X_OK):
            return path
    return None


def transport(info):
    method = control_type(info)
    device = info.get("PrimaryPort", "")
    match = {"qmi": r"cdc-wdm[0-9]+", "mbim": r"cdc-wdm[0-9]+", "at": r"tty(?:USB|ACM)[0-9]+"}
    if method not in match or not re.fullmatch(match[method], device):
        raise ValueError("unsupported port")
    slot = info.get("PrimarySimSlot") or 0
    if len(info.get("SimSlots") or []) > 1 and not 1 <= slot <= len(info["SimSlots"]):
        raise ValueError("unknown SIM slot")
    key = "LPAC_APDU_" + method.upper()
    env = {"LPAC_APDU": method, key + "_DEVICE": "/dev/" + device, "LPAC_HTTP": "curl"}
    if method != "at":
        env[key + "_UIM_SLOT"] = str(slot or 1)
    if method == "mbim":
        env.update(LPAC_APDU_MBIM_USE_PROXY="1", LPAC_APDU_MBIM_SKIP_SLOT_MAPPING="1")
    return device, env


def identity(name):
    node = Path("/dev") / name
    port = (Path("/sys/class") / ("tty" if name.startswith("tty") else "usbmisc") / name).resolve(strict=True)
    usb = next((p / "devnum" for p in port.parents if (p / "devnum").is_file()), None)
    if usb is None or not node.is_char_device():
        raise ValueError("missing USB device")
    return port, usb.read_text().strip(), node.stat().st_ino


class Lease(ModemLease):
    """The dedicated D-Bus connection also releases the inhibition if Web exits."""
    def __init__(self, manager, modem):
        path = modem["id"].removeprefix("mm:")
        info = manager.properties(path, MODEM)
        self.port, self.env = transport(info)
        if self.port != modem.get("primary_port") or not info.get("Device"):
            raise ValueError("changed modem")
        self.device = identity(self.port)
        self.nic = {name for name, kind in info["Ports"] if kind == 2}
        super().__init__(manager, path, info["Device"])

    def run(self, args, progress):
        if not self.active() or self.device != identity(self.port):
            raise ValueError("disconnected")
        exe = binary()
        if not exe:
            raise ValueError("nolpac")
        env = dict(self.env, LD_LIBRARY_PATH=str(exe.parent / "lib"), PATH=os.defpath)
        with subprocess.Popen([str(exe), *args], cwd=exe.parent, env=env, stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as child:
            timeout = Timer(600 if args[:2] == ["profile", "download"] else 60, child.kill)
            timeout.daemon = True
            timeout.start()
            result = None
            try:
                for line in child.stdout:
                    try:
                        obj = json.loads(line)
                    except ValueError:
                        continue
                    if not isinstance(obj, dict):
                        continue
                    if obj.get("type") == "progress":
                        progress.append(json.dumps(obj, separators=(",", ":")))
                    if obj.get("type") == "lpa" and isinstance(obj.get("payload"), dict):
                        result = obj
                if child.wait() and result and result["payload"].get("code") == 0:
                    result = None
            finally:
                timeout.cancel()
            return result or failure("lpac failed")


class Esim:
    def __init__(self):
        self.lock = Lock()
        self.timer = self.lease = self.token = self.target = None
        self.progress = deque(maxlen=80)
        self.download = None
        self.profiles = set()
        self.notifications = set()

    def _release(self):
        if self.timer:
            self.timer.cancel()
        if self.lease:
            self.lease.close()
        self.timer = self.lease = self.token = self.target = None
        self.profiles.clear()
        self.notifications.clear()
        self.download = None
        self.progress.clear()

    def close(self):
        with self.lock:
            self._release()

    def _arm(self):
        if self.timer:
            self.timer.cancel()
        deadline = self.deadline = monotonic() + 90

        def expire():
            with self.lock:
                if self.lease and self.deadline == deadline:
                    self._release()

        self.timer = Timer(90, expire)
        self.timer.daemon = True
        self.timer.start()

    def _run(self, *args):
        return self.lease.run(list(args), self.progress)

    def _download(self, code):
        # The worker owns the lock until lpac exits. Progress stays readable.
        try:
            self.download = self._run("profile", "download", "-a", code)
        except (ValueError, OSError, GLib.Error):
            self.download = failure("lpac failed")
        finally:
            self._arm()
            self.lock.release()

    def handle(self, manager, modem, target, args):
        action, *rest = args
        if action in ("status-cached", "status-probe"):
            if not modem or modem.get("transport") != "mm" or modem.get("control") not in ("at", "mbim", "qmi"):
                return dict(available=0, active=0, reason="unsupported" if modem else "nomodem")
            if not binary():
                return dict(available=0, active=0, reason="nolpac")
            return dict(available=1, active=1, takeover=1)
        if not target:
            return failure("no modem")
        if action != "begin":
            if not self.token or self.target != target or not rest or rest.pop() != "lease=" + self.token:
                return failure("expired")
            if action == "download-status":
                return self.download or failure("no download")
            if action == "progress":
                return "\n".join(tuple(self.progress))
        if not self.lock.acquire(blocking=False):
            return failure("busy")
        worker = False
        try:
            if action == "begin":
                if self.lease or not binary() or not modem or modem.get("transport") != "mm":
                    return failure("busy")
                self.lease = Lease(manager, modem)
                self.target, self.token = target, token_hex(16)
                return {"lease": self.token}
            if not self.lease or args[-1] != "lease=" + self.token:
                return failure("expired")
            if action == "reapply":
                self._release()
                return {}
            if action in ("dump-cached", "recheck"):
                return {}
            if action == "dump":
                chip = self._run("chip", "info")
                profiles = self._run("profile", "list")
                self.profiles = records(profiles, ("iccid", "isdpAid"))
                return dict(chip=chip, profiles=profiles)
            if action == "notifications":
                result = self._run("notification", "list")
                self.notifications = records(result, ("seqNumber",))
                return result
            if action in ("enable", "disable", "delete") and len(rest) == 1 and rest[0] in self.profiles:
                if re.fullmatch(r"[0-9]{18,22}|[a-fA-F0-9]{32}", rest[0]):
                    self.profiles.clear()
                    return self._run("profile", action, rest[0])
            if action == "notif" and len(rest) == 2 and rest[1].isdigit() and rest[1] in self.notifications:
                if rest[0] in ("process", "remove"):
                    self.notifications.discard(rest[1])
                    return self._run("notification", *(["process", "-r"] if rest[0] == "process" else ["remove"]), rest[1])
            if action == "flush":
                return self._run("notification", "process", "-a", "-r")
            if action in ("netcheck", "download-bg"):
                names = {row["name"] for row in routes()}
                if action == "netcheck":
                    return dict(net=int(bool(names)), sole=int(not (names - self.lease.nic)))
                if not names - self.lease.nic or len(rest) != 1 or len(rest[0]) > 2048 or not re.fullmatch(
                        r"(?i)(?:LPA:)?1\$[a-z0-9.-]+\$[^\s]+", rest[0]):
                    self.download = failure("invalid code or no uplink")
                else:
                    self.progress.clear()
                    self.download = {"dlstate": "running"}
                    Thread(target=self._download, args=(rest[0],), daemon=True).start()
                    worker = True
                return self.download
            return failure("invalid operation")
        except (ValueError, OSError, GLib.Error):
            self._release()
            return failure("modem unavailable")
        finally:
            if not worker:
                if self.lease:
                    self._arm()
                self.lock.release()


def records(result, keys):
    payload = result["payload"]
    rows = payload.get("data")
    if payload.get("code") != 0 or not isinstance(rows, list):
        return set()
    return {str(row[key]) for row in rows if isinstance(row, dict) for key in keys if row.get(key) is not None}
