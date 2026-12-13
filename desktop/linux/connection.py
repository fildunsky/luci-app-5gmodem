"""One NetworkManager dial path for Web, desktop and the system watchdog."""
import json
import os
import re
from subprocess import DEVNULL, run, TimeoutExpired
from tempfile import NamedTemporaryFile
from time import monotonic, sleep
from uuid import NAMESPACE_URL, uuid4, uuid5

from modem_snapshot import ENDPOINT, owner_snapshot
from radio_common import RES


class NetworkError(RuntimeError):
    pass


class DialError(NetworkError):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def automatic_apn(modem, directory=RES):
    plmn = modem.get("home_plmn") or (None if modem.get("roaming") else modem.get("operator_code"))
    if not plmn or not re.fullmatch(r"[0-9]{5,6}", plmn):
        return ""
    try:
        for line in (directory / "apn.list").read_text().splitlines():
            fields = line.split(":")
            if len(fields) == 3 and fields[:2] == ["plmn", f"{plmn[:3]}-{plmn[3:]}"]:
                return fields[2]
        rows = (directory / "providers.tsv").read_text().splitlines()
    except OSError:
        return ""
    candidates = []
    for line in rows:
        fields = line.split("\t")
        if len(fields) >= 8 and fields[0] == plmn and all(value in ("", "-", "*") for value in fields[1:3]):
            priority = int(fields[7]) if fields[7].isdigit() else 100
            candidates.append((priority, fields[6]))
    return min(candidates, default=(0, ""))[1]


def nmcli(*args, wait=5):
    try:
        result = run(["nmcli", "--wait", str(wait), *args], text=True, capture_output=True,
                     env={**os.environ, "LC_ALL": "C"}, stdin=DEVNULL, timeout=wait + 3)
    except (OSError, TimeoutExpired) as error:
        raise NetworkError("NetworkManager недоступен.") from error
    if result.returncode:
        raise NetworkError(result.stderr.strip() or "Ошибка NetworkManager.")
    return result.stdout.removesuffix("\n")


def cellular_device(modem, runner=None):
    cli = runner or nmcli
    port = modem.get("primary_port") or ""
    if not re.fullmatch(r"[a-zA-Z0-9_.-]{1,63}", port):
        raise NetworkError("ModemManager не сообщил основной порт.")
    info = cli("--escape", "no", "-g", "GENERAL.TYPE,GENERAL.UDI,GENERAL.CON-PATH",
                 "device", "show", port).split("\n")
    if len(info) != 3 or info[0] not in ("gsm", "cdma", "wwan"):
        raise NetworkError("NetworkManager не видит этот модем.")
    if info[1].startswith("/org/freedesktop/ModemManager1/") and info[1] != modem["id"].removeprefix("mm:"):
        raise NetworkError("Модем сменился. Повторите действие.")
    active = info[2]
    if active not in ("", "--") and not re.fullmatch(r"/org/freedesktop/NetworkManager/ActiveConnection/[0-9]+", active):
        raise NetworkError("Не удалось определить активное подключение.")
    modem["nm_type"] = info[0]
    profile = str(uuid5(NAMESPACE_URL, "5gmodem:almond-lcd:" + port))
    owner = cli("-g", "connection.uuid", "connection", "show", "apath", active) if active.startswith(
        "/org/freedesktop/NetworkManager/ActiveConnection/") else None
    if active.startswith("/") and not owner:
        raise NetworkError("Не удалось определить владельца подключения.")
    return port, active, profile, owner


def check_settings(apn, metric):
    if not isinstance(apn, str) or not re.fullmatch(r"[a-zA-Z0-9_.-]{0,100}", apn.strip()):
        raise NetworkError("Некорректный APN.")
    if type(metric) is not int or not 1 <= metric <= 32767:
        raise NetworkError("Некорректная метрика маршрута.")
    return apn.strip()


def change_link(modem, device, connect, apn, metric, *, runner=None, label="5gmodem"):
    cli = runner or nmcli
    port, active, profile, owner = device
    if not connect:
        if owner != profile:
            raise NetworkError("Активное подключение создано вне 5gmodem.")
        cli("connection", "modify", "uuid", profile, "connection.autoconnect", "no")
        cli("connection", "down", "apath", active, wait=15)
        return
    if owner or modem["state"] in ("connected", "connecting", "disconnecting"):
        raise NetworkError("На модеме уже используется подключение.")
    if modem["sim_state"] in ("absent", "locked"):
        raise NetworkError("Вставьте или разблокируйте SIM-карту.")
    apn = check_settings(apn, metric) or automatic_apn(modem)
    cdma = modem.get("nm_type") == "cdma"
    settings = (() if cdma else ("gsm.apn", apn, "gsm.auto-config", "no" if apn else "yes")) + (
        "ipv4.route-metric", str(metric), "ipv6.route-metric", str(metric))
    profiles = cli("-g", "UUID", "connection", "show").splitlines()
    if profile in profiles:
        cli("connection", "modify", "uuid", profile, "connection.autoconnect", "no", *settings)
    else:
        cli("connection", "add", "save", "yes", "type", "cdma" if cdma else "gsm", "ifname", port,
              "con-name", label, "connection.uuid", profile,
              "connection.autoconnect", "no", *settings)
    cli("connection", "up", "uuid", profile, "ifname", port, wait=30)


def owner_request(modem, action, apn, metric, root):
    """Exclusive, short-lived submission to the same loop that decides redial."""
    enabled = action == "connect"
    if enabled:
        apn = check_settings(apn, metric)
    message = dict(id=modem["id"], port=modem["primary_port"], at=monotonic(),
                   enabled=enabled, apn=apn, metric=metric)
    try:
        with NamedTemporaryFile(dir=root, mode="w") as out:
            json.dump(message, out)
            out.flush()
            os.link(out.name, root / "connection.json")
    except FileExistsError as error:
        raise NetworkError("Дождитесь завершения предыдущей операции.") from error


def apply_request(modem, request, config):
    """Reject actions that waited across a device change or a stalled service."""
    if (not modem or request.get("id") != modem["id"] or request.get("port") != modem["primary_port"]
            or not 0 <= monotonic() - request["at"] < 20):
        raise NetworkError("Модем сменился. Повторите действие.")
    if modem.get("connection_owner") == "other":
        raise NetworkError("Активное подключение создано вне 5gmodem.")
    if request["enabled"] is False:
        return dict(config, enabled=False)
    if request["enabled"] is not True or modem.get("connection_owner") or modem.get("state") in (
            "connected", "disconnecting", "connecting"):
        raise NetworkError("На модеме уже используется подключение.")
    if modem.get("roaming") or modem.get("sim_state") in ("absent", "locked"):
        raise NetworkError("Проверьте SIM-карту и роуминг.")
    apn = check_settings(request["apn"], request["metric"])
    return dict(config, enabled=True, apn=apn, metric=request["metric"])


def link_control(manager, selected, action, args):
    if action not in ("status", "connect", "disconnect") or not selected or selected.get("transport") != "mm":
        return {}
    apn, metric = "", 700
    if action == "connect":
        if len(args) != 2 or not re.fullmatch(r"[0-9]{1,5}", args[1]):
            raise NetworkError("Проверьте APN и метрику маршрута.")
        apn, metric = args[0], int(args[1])
        apn = check_settings(apn, metric)
    elif args:
        raise NetworkError("Лишние параметры.")
    items = owner_snapshot()
    if items is None:
        if ENDPOINT.exists() or ENDPOINT.with_name("state.json").exists():
            raise NetworkError("Нет связи с системной службой 5gmodem.")
        items = manager.read()
    item = next((m for m in items if m["id"] == selected["id"]), None)
    if not item or not item.get("primary_port") or item["primary_port"] != selected.get("primary_port"):
        raise NetworkError("Модем сменился. Повторите действие.")
    managed = item.get("dial")
    if managed is not None:
        # Only the primary device is managed by the automatic dial loop.
        if action != "status":
            if managed["busy"] or managed.get("external") or managed.get("error_device"):
                raise NetworkError("Подключение занято.")
            owner_request(item, action, apn, metric, ENDPOINT.parent)
            return {"pending": True}
        return dict(managed, automatic=True, suggested=automatic_apn(item))
    if item is items[0] and ENDPOINT.exists():
        raise NetworkError("Обновите системную службу 5gmodem.")
    device = cellular_device(item)
    _, _, profile, owner = device
    if action == "status":
        if profile in nmcli("-g", "UUID", "connection", "show").splitlines():
            raw = nmcli("--escape", "no", "-g", "gsm.apn,ipv4.route-metric", "connection", "show", "uuid", profile)
            apn, _, value = raw.partition("\n")
            if value.isdigit() and 1 <= int(value) <= 32767:
                metric = int(value)
            if apn == "--":
                apn = ""
        active = bool(owner or item["state"] == "connected")
        return dict(automatic=False, apn=apn, metric=metric, suggested=automatic_apn(item),
                    enabled=active, external=active and owner != profile,
                    busy=item["state"] in ("connecting", "disconnecting"), cdma=item["nm_type"] == "cdma")
    change_link(item, device, action == "connect", apn, metric)
    return {"pending": False}


def owner_priority(item, order, root=None):
    """Submit to the only process allowed to persist and restore route order."""
    root = root or ENDPOINT.parent
    ticket = uuid4().hex
    start = monotonic()
    with NamedTemporaryFile(dir=root, mode="w") as out:
        json.dump(dict(order=order, at=start, ticket=ticket, id=item["id"]), out)
        out.flush()
        os.link(out.name, root / "priority.json")
    while monotonic() - start < 14:
        try:
            result = json.loads((root / "priority-result.json").read_text())
        except FileNotFoundError:
            result = {}
        if result.get("ticket") == ticket:
            if result["error"]:
                raise ValueError(result["error"])
            return
        sleep(0.12)
    raise ValueError("Сторож не подтвердил смену маршрута.")
