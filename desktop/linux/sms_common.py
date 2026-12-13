"""Private SMS metadata used by both Linux interfaces, never public telemetry."""
from hashlib import sha256
import json
from pathlib import Path
from tempfile import NamedTemporaryFile
from uuid import uuid4

from modem_snapshot import ENDPOINT


def fingerprint(*values):
    return sha256(json.dumps(values, ensure_ascii=False).encode()).hexdigest()


def owner_key(modem):
    identity = modem.get("details", {}).get("identity", {})
    return fingerprint(modem["statistics_id"], identity.get("iccid") or identity.get("imsi"))


def shared_inbox(modem, root=None):
    """Use the watcher's inbox only for the exact modem and SIM in its private snapshot."""
    root = root or ENDPOINT.parent
    data = json.loads((root / "sms.json").read_text())
    rows = data.get("messages")
    if data.get("source") != fingerprint(modem["id"], owner_key(modem)) or not isinstance(rows, list):
        raise ValueError("Inbox is refreshing")
    unseen = set(data["unread"])
    return [dict(id=m["id"], number=m["sender"], time=m["time"], text=m["text"],
                 key=m["key"], outgoing=False, unseen=m["key"] in unseen) for m in rows]


def request_seen(row, root=None):
    # Publish atomically. The LCD owner checks both object path and fingerprint.
    queue = (root or ENDPOINT.parent) / "sms-requests"
    with NamedTemporaryFile(dir=queue, mode="w", delete=False) as out:
        path = Path(out.name)
        try:
            json.dump(dict(action="seen", id=row["id"], key=row["key"]), out)
            out.flush()
            path.replace(queue / (uuid4().hex + ".json"))
        finally:
            path.unlink(missing_ok=True)


def decorate_inbox(features, modem, rows, mark=()):
    """MM has no read flag. In standalone mode retain only hashes, scoped to this SIM."""
    owner = owner_key(modem)
    incoming = [m for m in rows if not m["outgoing"]]
    for m in incoming:
        m["key"] = fingerprint(owner, m["number"], m["time"], m["text"])
    filename = "sms-seen-" + owner + ".json"
    try:
        stored = json.loads((features.directory / filename).read_text())
    except (FileNotFoundError, ValueError):
        stored = None
    existing = {m["key"] for m in incoming}
    seen = (set(stored) & existing if isinstance(stored, list)
            else {m["key"] for m in incoming if not m.get("unread")})
    seen.update(existing.intersection(mark))
    if sorted(seen) != stored:
        features.save(filename, sorted(seen))
    for m in incoming:
        m["unseen"] = m["key"] not in seen
