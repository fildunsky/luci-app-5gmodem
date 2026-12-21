"""One NetworkManager dial path for Web, desktop and the system watchdog."""
from contextlib import contextmanager, nullcontext
import fcntl
import json
import os
import re
from subprocess import DEVNULL, run, TimeoutExpired
from tempfile import NamedTemporaryFile
from time import monotonic, sleep
from uuid import NAMESPACE_URL, uuid4, uuid5

from modem_snapshot import ENDPOINT, owner_snapshot
from radio_common import RES


def route_recovery(since, missing, now):
    """Only a continuous loss of all usable default routes warrants redial."""
    if not missing:
        return None, False
    if since is None or now < since:
        return now, False
    return since, now - since >= 90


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


def cellular_device(modem, runner=None, *, strict=False):
    cli = runner or nmcli
    port = modem.get("primary_port") or ""
    if not re.fullmatch(r"[a-zA-Z0-9_.-]{1,63}", port):
        raise NetworkError("ModemManager не сообщил основной порт.")
    fields = "GENERAL.TYPE,GENERAL.UDI,GENERAL.CON-PATH"
    info = cli("--escape", "no", "-g", fields + (",GENERAL.STATE" if strict else ""),
                 "device", "show", port).split("\n")
    if len(info) != (4 if strict else 3) or info[0] not in ("gsm", "cdma", "wwan"):
        raise NetworkError("NetworkManager не видит этот модем.")
    if (strict or info[1].startswith("/org/freedesktop/ModemManager1/")) and info[1] != modem["id"].removeprefix("mm:"):
        raise NetworkError("Модем сменился. Повторите действие.")
    active = info[2]
    if active not in ("", "--") and not re.fullmatch(r"/org/freedesktop/NetworkManager/ActiveConnection/[0-9]+", active):
        raise NetworkError("Не удалось определить активное подключение.")
    if strict and active.startswith("/") and not re.match(r"100\b", info[3]):
        raise NetworkError("Дождитесь окончания подключения.")
    modem["nm_type"] = info[0]
    profile = str(uuid5(NAMESPACE_URL, "5gmodem:almond-lcd:" + port))
    owner = cli("-g", "connection.uuid", "connection", "show", "apath", active) if active.startswith(
        "/org/freedesktop/NetworkManager/ActiveConnection/") else None
    if active.startswith("/") and not owner:
        raise NetworkError("Не удалось определить владельца подключения.")
    return port, active, profile, owner


@contextmanager
def radio_guard(directory, *, wait=False):
    """Keep the LCD redial loop out of a temporary radio change, even across processes."""
    with (directory / "radio.lock").open("a") as lock:
        # A normal LCD poll can include several seconds of reachability checks.
        # Only interactive operations wait. The watchdog must never queue a dial.
        deadline = monotonic() + 6 if wait else None
        while True:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if deadline is None or monotonic() >= deadline:
                    yield False
                    return
                sleep(0.1)
        yield True


@contextmanager
def paused_link(modem, *, connected=True):
    """Only pause our exact active NM connection. Never rebuild a saved profile."""
    dial = modem.get("dial")
    if dial and (dial.get("busy") or dial.get("external")):
        raise NetworkError("Подключение занято.")
    guard = radio_guard(ENDPOINT.parent, wait=True) if dial is not None else nullcontext(True)
    with guard as acquired:
        if not acquired:
            raise NetworkError("Подключение занято.")
        if not connected:
            yield
            return
        port, active, profile, owner = cellular_device(modem, strict=True)
        if not owner or owner != profile:
            raise NetworkError("Нельзя приостановить чужое или неактивное подключение.")
        # A timeout on 'down' can still mean that NM disconnected the link.
        try:
            nmcli("connection", "down", "apath", active, wait=15)
            if cellular_device(modem, strict=True)[3]:
                raise NetworkError("Подключение всё ещё активно.")
            yield
        finally:
            if not cellular_device(modem, strict=True)[3]:
                nmcli("connection", "up", "uuid", profile, "ifname", port, wait=30)


def check_settings(apn, metric):
    if not isinstance(apn, str) or not re.fullmatch(r"[a-zA-Z0-9_.-]{0,100}", apn.strip()):
        raise NetworkError("Некорректный APN.")
    if type(metric) is not int or not 1 <= metric <= 32767:
        raise NetworkError("Некорректная метрика маршрута.")
    return apn.strip()


def network_options(args, dual=True):
    """Same connection fields for direct MBIM and NetworkManager."""
    if (not isinstance(args, (list, tuple)) or len(args) != 3
            or args[0] not in (('ipv4', 'ipv4v6') if dual else ('ipv4',))
            or any(value not in ('0', '1') for value in args[1:])):
        raise NetworkError("Проверьте тип IP, DNS и роуминг.")
    return dict(ip_type=args[0], use_dns=args[1] == '1', allow_roaming=args[2] == '1')


def nm_options(modem, saved=None):
    if modem.get("nm_type") == "cdma":
        return {}
    return dict(ip_types=["ipv4", "ipv4v6"], **(saved or dict(
        ip_type="ipv4v6", use_dns=True, allow_roaming=False)))


def change_link(modem, device, connect, apn, metric, *, runner=None, label="5gmodem", options=None):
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
    if options and not cdma:
        ignore = "no" if options["use_dns"] else "yes"
        settings += ("ipv4.method", "auto", "ipv6.method", "auto" if options["ip_type"] == "ipv4v6" else "disabled",
                     "ipv6.may-fail", "yes", "ipv4.ignore-auto-dns", ignore, "ipv6.ignore-auto-dns", ignore,
                     "gsm.home-only", "no" if options["allow_roaming"] else "yes")
    profiles = cli("-g", "UUID", "connection", "show").splitlines()
    if profile in profiles:
        cli("connection", "modify", "uuid", profile, "connection.autoconnect", "no", *settings)
    else:
        cli("connection", "add", "save", "yes", "type", "cdma" if cdma else "gsm", "ifname", port,
              "con-name", label, "connection.uuid", profile,
              "connection.autoconnect", "no", *settings)
    cli("connection", "up", "uuid", profile, "ifname", port, wait=30)


def owner_request(modem, action, apn, metric, root, options=None):
    """Exclusive, short-lived submission to the same loop that decides redial."""
    enabled = action == "connect"
    if enabled:
        apn = check_settings(apn, metric)
    message = dict(id=modem["id"], port=modem["primary_port"], at=monotonic(),
                   enabled=enabled, apn=apn, metric=metric)
    if enabled and options:
        message["network"] = options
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
    if "network" in request:
        if modem.get("nm_type") == "cdma":
            raise NetworkError("Этот тип подключения не поддерживает параметры GSM.")
        config = dict(config, network=network_options(request["network"]))
    if ((modem.get("roaming") and not config.get("network", {}).get("allow_roaming"))
            or modem.get("sim_state") in ("absent", "locked")):
        raise NetworkError("Проверьте SIM-карту и роуминг.")
    apn = check_settings(request["apn"], request["metric"])
    return dict(config, enabled=True, apn=apn, metric=request["metric"])


def link_control(manager, selected, action, args):
    if action not in ("status", "connect", "disconnect") or not selected or selected.get("transport") != "mm":
        return {}
    apn, metric, options = "", 700, None
    if action == "connect":
        if len(args) not in (2, 5) or not re.fullmatch(r"[0-9]{1,5}", args[1]):
            raise NetworkError("Проверьте APN и метрику маршрута.")
        if len(args) == 5:
            options = network_options(args[2:])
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
        if options and options["ip_type"] not in managed.get("ip_types", []):
            raise NetworkError("Параметрами подключения управляет системная служба.")
        # Only the primary device is managed by the automatic dial loop.
        if action != "status":
            if managed["busy"] or managed.get("external") or managed.get("error_device"):
                raise NetworkError("Подключение занято.")
            owner_request(item, action, apn, metric, ENDPOINT.parent, args[2:])
            return {"pending": True}
        return dict(managed, automatic=True, suggested=automatic_apn(item))
    if item is items[0] and ENDPOINT.exists():
        raise NetworkError("Обновите системную службу 5gmodem.")
    device = cellular_device(item)
    _, _, profile, owner = device
    if options and item["nm_type"] == "cdma":
        raise NetworkError("Этот тип подключения не поддерживает параметры GSM.")
    if action == "status":
        extra = nm_options(item)
        if profile in nmcli("-g", "UUID", "connection", "show").splitlines():
            fields = "gsm.apn,ipv4.route-metric,ipv6.method,ipv4.ignore-auto-dns,gsm.home-only" if extra else "ipv4.route-metric"
            raw = nmcli("--escape", "no", "-g", fields, "connection", "show", "uuid", profile)
            if extra:
                values = raw.split("\n")
                if len(values) != 5:
                    raise NetworkError("Не удалось прочитать параметры подключения.")
                apn, value, v6, dns, home = values
                extra.update(ip_type="ipv4" if v6 in ("disabled", "ignore") else "ipv4v6",
                             use_dns=dns != "yes", allow_roaming=home == "no")
            else:
                value = raw
            if value.isdigit() and 1 <= int(value) <= 32767:
                metric = int(value)
            if apn == "--":
                apn = ""
        active = bool(owner or item["state"] == "connected")
        return dict(automatic=False, apn=apn, metric=metric, suggested=automatic_apn(item),
                    enabled=active, external=active and owner != profile,
                    busy=item["state"] in ("connecting", "disconnecting"), cdma=item["nm_type"] == "cdma", **extra)
    change_link(item, device, action == "connect", apn, metric, options=options)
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
