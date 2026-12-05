"""Adapt ModemManager's inbox to the native Almond LCD SMS page."""

from datetime import datetime
from hashlib import sha256
import json

from gi.repository import GLib

from almond_backend import write_json
from modem import MESSAGING


def fingerprint(*values):
    return sha256(json.dumps(values, ensure_ascii=False).encode()).hexdigest()


def read_json(path, default):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return default


def local_time(timestamp):
    try:
        return datetime.fromisoformat(timestamp).astimezone().strftime("%Y-%m-%d %H:%M")
    except ValueError:
        return timestamp


class SmsInbox:
    def __init__(self, mm, runtime, seen_path):
        self.mm = mm
        self.snapshot = runtime / "sms.json"
        self.queue = runtime / "sms-requests"
        self.queue.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.seen_path = seen_path
        seen = read_json(seen_path, {})
        self.seen = seen if isinstance(seen, dict) else {}
        self.previous = None
        self.refresh = None

    def tick(self, modem):
        modem = modem or {}
        inbox = None if modem.get("inbox_error") else modem.get("inbox")
        rows = {}
        owner = None
        seen_changed = False
        if inbox is not None:
            identity = modem.get("details", {}).get("identity", {})
            owner = fingerprint(modem["statistics_id"], identity.get("iccid"))
            for record in inbox:
                sender, timestamp, text = (record[k] for k in ("sender", "timestamp", "text"))
                rows[record["id"]] = {
                    "id": record["id"], "key": fingerprint(owner, sender, timestamp, text),
                    "sender": sender, "time": local_time(timestamp), "text": text,
                }
            if not isinstance(self.seen.get(owner), list):
                # The standard ModemManager interface has no per-message read
                # flag. Treat the inbox already present on first use as read.
                self.seen[owner] = list(dict.fromkeys(row["key"] for row in rows.values()))
                seen_changed = True
        seen = self.seen.get(owner, [])
        error = ""
        for path in sorted(self.queue.glob("*.json")):
            command = read_json(path, {})
            if not isinstance(command, dict):
                path.unlink(missing_ok=True)
                continue
            action, message = command.get("action"), command.get("id")
            if action == "refresh":
                self.refresh = path.stem
                path.unlink(missing_ok=True)
                continue
            if modem.get("inbox_error"):
                continue
            row = rows.get(message) if isinstance(message, str) else None
            if action not in ("seen", "delete") or row is None or row["key"] != command.get("key"):
                if action == "delete":
                    error = "Сообщение уже недоступно."
            elif action == "seen":
                if row["key"] not in seen:
                    seen.append(row["key"])
                    seen_changed = True
            else:
                try:
                    self.mm.call(modem["id"].removeprefix("mm:"), MESSAGING, "Delete",
                                 GLib.Variant("(o)", (message,)))
                except GLib.Error:
                    error = "Не удалось удалить SMS."
                else:
                    del rows[message]
            path.unlink(missing_ok=True)

        if seen_changed:
            write_json(self.seen_path, self.seen, mode=0o600)
        unread = {key for key in (row["key"] for row in rows.values()) if key not in seen}
        snapshot = {
            "messages": None if inbox is None else sorted(rows.values(), key=lambda row: row["time"], reverse=True),
            "unread": sorted(unread),
            "refresh": self.refresh,
            "error": error,
        }
        if snapshot != self.previous:
            write_json(self.snapshot, snapshot, mode=0o600)
            self.previous = snapshot
