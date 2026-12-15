"""Private, bounded retries for messages explicitly rejected by ModemManager."""
import json
from pathlib import Path
import re
from tempfile import NamedTemporaryFile
from time import time
from uuid import uuid4

from gi.repository import Gio, GLib

from modem import BUS_NAME, MESSAGING, MODEM, SMS
from sms_common import fingerprint, owner_key


MAX_AGE = 86400
MAX_TRIES = 10
INTERVAL = 60
# No generic failure, timeout, lost D-Bus reply or network timeout here.
# An unconfirmed Send may already have handed a message to the network.
TRANSIENT = {"Core.InProgress", "Core.Retry", "Core.WrongState", "Core.DeviceInUse",
             "MobileEquipment.SimBusy", "MobileEquipment.NoNetwork",
             "Message.SimBusy", "Message.NoNetwork"}


def snapshot_owner(modem):
    identity = modem.get("details", {}).get("identity", {})
    ident = modem.get("statistics_id")
    if not ident or ident == modem.get("id") or not (identity.get("iccid") or identity.get("imsi")):
        return None
    return owner_key(modem)


def live_owner(manager, objects, props):
    sim_path = props.get("Sim")
    if not props.get("DeviceIdentifier") or not sim_path or sim_path == "/":
        return None
    interface = BUS_NAME + ".Sim"
    sim = objects.get(sim_path, {}).get(interface, {})
    if not sim.get("SimIdentifier"):
        try:
            sim = {**sim, **manager.properties(sim_path, interface)}
        except GLib.Error:
            pass
    card = sim.get("SimIdentifier") or sim.get("Imsi")
    return fingerprint("mm:" + props["DeviceIdentifier"], card) if card else None


def submit(manager, path, row, messages):
    number, text = row["to"], row["text"]
    if not re.fullmatch(r"\+?[0-9]{1,20}", number) or not text.strip() or len(text) > 1600:
        raise ValueError("Проверьте номер и текст SMS.")
    draft = row.get("draft")
    if draft and draft in messages:
        props = manager.properties(draft, SMS)
        if props.get("Number") != number or props.get("Text") != text or props.get("State") not in (0, 1):
            raise ValueError("Состояние SMS изменилось.")
    else:
        draft = None
    try:
        if not draft:
            args = {"number": GLib.Variant("s", number), "text": GLib.Variant("s", text)}
            draft, = manager.call(path, MESSAGING, "Create", GLib.Variant("(a{sv})", (args,)))
            row["draft"] = draft
        manager.call(draft, SMS, "Send", timeout=45000)
    except GLib.Error as error:
        name = Gio.DBusError.get_remote_error(error) or ""
        # A multipart Send can fail after submitting some parts. Only the
        # initial Create is safe to retry for an arbitrarily long message.
        single = len(text.encode("utf-16-be")) <= 140 or (
            len(text) <= 160 and re.fullmatch(r"[\w .,?!-]+", text, re.ASCII))
        if (not draft or single) and name.removeprefix(BUS_NAME + ".Error.") in TRANSIENT:
            return False
        if draft:
            raise ValueError("Модем не подтвердил отправку SMS (unknown). Проверьте доставку перед повтором.") from error
        raise
    return True


class Outbox:
    def __init__(self, directory):
        self.directory = directory
        self.next_check = 0

    def save(self, path, row):
        self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        with NamedTemporaryFile(mode="w", dir=self.directory, delete=False) as out:
            tmp = Path(out.name)
            try:
                json.dump(row, out)
                out.flush()
                tmp.replace(path)
            finally:
                tmp.unlink(missing_ok=True)

    def send(self, manager, modem, objects, number, text):
        path = modem["id"].removeprefix("mm:")
        current = objects[path]
        owner = snapshot_owner(modem)
        if owner and live_owner(manager, objects, current[MODEM]) != owner:
            raise ValueError("Модем или SIM-карта сменились. Обновите список.")
        row = dict(to=number, text=text, tries=0, born=time())
        if submit(manager, path, row, current[MESSAGING].get("Messages", [])):
            return {}
        if not owner:
            raise ValueError("Модем занят. Для повтора нужно определить модем и SIM-карту.")
        row["due"] = row["born"] + INTERVAL
        self.save(self.directory / (owner + "-" + uuid4().hex + ".sms"), row)
        return {"queued": True}

    def entries(self, owner="*"):
        for path in self.directory.glob(owner + "-*.*"):
            if path.suffix not in (".sms", ".unknown"):
                continue
            try:
                row = json.loads(path.read_text())
                if (not isinstance(row, dict) or type(row.get("tries")) is not int
                        or not isinstance(row.get("to"), str) or not isinstance(row.get("text"), str)
                        or not isinstance(row.get("due"), (int, float))
                        or not isinstance(row.get("born"), (int, float))):
                    continue
                yield path, row
            except (OSError, ValueError):
                continue

    def listing(self, modem):
        owner = snapshot_owner(modem)
        return [{"to": row["to"], "tries": row["tries"],
                 "state": "queued" if file.suffix == ".sms" else "unknown"}
                for file, row in self.entries(owner)] if owner else []

    def due(self):
        if time() < self.next_check:
            return False
        self.next_check = time() + INTERVAL
        return self.directory.is_dir()

    @staticmethod
    def ready_modems(manager, objects, targets):
        ready = {}
        for path in targets:
            item = objects.get(path, {})
            props = item.get(MODEM, {})
            if MESSAGING in item and props.get("State") in (8, 11):
                owner = live_owner(manager, objects, props)
                if owner:
                    ready[owner] = path
        return ready

    def retry(self, manager, modems):
        """One successful send or at most two attempts per tick, independent of the UI tab."""
        now = time()
        work = []
        for path, row in self.entries():
            if now - row["born"] >= MAX_AGE or row["tries"] >= MAX_TRIES:
                path.unlink(missing_ok=True)
            elif path.suffix == ".sms" and row["due"] <= now:
                work.append((path, row))
        targets = {m["id"].removeprefix("mm:") for m in modems if m.get("transport") == "mm"}
        if not work or not targets:
            return
        objects = None
        attempts = 0
        for file, row in sorted(work, key=lambda pair: pair[1]["due"]):
            if objects is None:
                objects = manager.objects()
                ready = self.ready_modems(manager, objects, targets)
            target = ready.get(file.name.split("-", 1)[0])
            if not target:
                continue
            # Claim before Send. If the process dies or the reply is ambiguous,
            # no other worker will submit it again.
            claimed = file.with_suffix(".unknown")
            try:
                file.rename(claimed)
            except FileNotFoundError:
                continue
            attempts += 1
            try:
                sent = submit(manager, target, row, objects[target][MESSAGING].get("Messages", []))
            except (ValueError, GLib.Error):
                sent = None
            objects = None  # The first attempt may have blocked across a SIM change.
            if sent is True:
                claimed.unlink(missing_ok=True)
                return
            if sent is False:
                row.update(tries=row["tries"] + 1, due=time() + INTERVAL)
                if row["tries"] < MAX_TRIES:
                    self.save(file, row)
                claimed.unlink(missing_ok=True)
            if attempts >= 2:
                return
