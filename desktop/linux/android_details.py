"""Additional telemetry for the USB Android provider."""

import json
from pathlib import Path
import re
from subprocess import PIPE, run
from time import monotonic

RES = Path(__file__).resolve().parents[2] / "luci-app-5gmodem/root/usr/share/5gmodem"
BANDS = [tuple(map(int, row.split())) for row in (RES / "lte-earfcn.tsv").read_text().splitlines()]
SIGNAL_KEYS = ("rsrp", "rsrq", "rssi", "sinr")
DEX_COMMAND = """d=$(mktemp -d /data/local/tmp/5gmodem-desktop.XXXXXX) || exit
trap 'rm -rf "$d"' EXIT
cat > "$d/cells.dex" && chmod 444 "$d/cells.dex" &&
CLASSPATH="$d/cells.dex" app_process /system/bin CellProbe """


def number(value):
    try:
        return float(value) if "." in str(value) else int(value)
    except (ValueError, TypeError):
        return None


def band(channel):
    return next((f"B{index}" for low, high, index in BANDS
                 if channel is not None and low <= channel <= high), None)


def fields(data, *keys):
    return "|".join("" if data.get(key) is None else str(data[key]).lower()
                    if isinstance(data[key], bool) else str(data[key]) for key in keys)


def cell_info(adb, data):
    sub = str(data.get("android_data_subscription", ""))
    if not re.fullmatch(r"[0-9]+", sub):
        return {}
    with (RES / "android-cells.dex").open("rb") as probe:
        output = run([*adb, "shell", "-T", DEX_COMMAND + sub],
                     stdin=probe, stdout=PIPE, stderr=PIPE, timeout=9)
    if output.returncode:
        return {}
    raw = json.loads(output.stdout)
    subscriptions = raw.get("subscriptions", [])
    if not subscriptions or str(subscriptions[0].get("sub_id")) != sub:
        return {}
    result = subscriptions[0]
    rows = ["META|" + fields(raw, "elapsed_ms") + "|" + fields(data, "pci", "earfcn"),
            "IDENTITY|" + fields(result, "imsi", "iccid", "imei"),
            "IMS|" + fields(result, "volte", "wfc")]
    for registration in result.get("registrations", []):
        if registration.get("transport") == 1 and registration.get("domain") in (2, 3):
            rows.append("SERVICE|" + fields(registration.get("identity") or {},
                                            "type", "ci", "cid", "tac", "lac", "pci", "earfcn"))
    for cell in result.get("cells", [])[:64]:
        identity = cell.get("identity") or {}
        bands = identity.get("bands") or [None]
        rows.append("|".join((
            "CELL", fields(cell, "registered", "timestamp_ns"),
            fields(identity, "type", "ci", "cid", "tac", "lac", "pci", "earfcn"),
            str(bands[0] or ""), fields(cell, "rssi", "rsrp", "rsrq", "sinr"),
            fields(identity, "nrarfcn", "nci"), fields(cell, "ss_rsrp", "ss_rsrq", "ss_sinr", "status"),
        )))
    parsed = run(["awk", "-f", RES / "android-cells.awk"], input="\n".join(rows) + "\n",
                 capture_output=True, text=True, timeout=3)
    return json.loads(parsed.stdout) if parsed.returncode == 0 else {}


def device_details(data):
    neighbors = data.get("neighbors", [])
    primary = next((cell for cell in neighbors if cell.get("serving") == "1"), {})
    ear = number(data.get("earfcn") or primary.get("earfcn"))
    cell = {
        "band": f"B{primary['band']}" if primary.get("band") else band(ear),
        "channel": ear, "pci": number(data.get("pci") or primary.get("pci")),
        "id": number(data.get("cid_dec")), "id_hex": data.get("cid_hex"),
        "tac": number(data.get("tac_dec") or data.get("lac_dec")),
        "tac_hex": data.get("tac_hex") or data.get("lac_hex"),
        "enb": number(data.get("enbid")), "bandwidth": number(data.get("bandwidth")),
        "distance": number(data.get("bs_distance")), "ta": number(data.get("ta")),
        "cqi": number(data.get("cqi")),
    }
    carriers = []
    for i in range(1, 5):
        prefix = f"s{i}"
        if data.get(prefix + "state") != "activated":
            continue
        label, _, width = str(data.get(prefix + "band") or "").partition(" @")
        channel = number(data.get(prefix + "earfcn"))
        pci = number(data.get(prefix + "pci"))
        carrier = {"band": label or band(channel), "channel": channel, "pci": pci,
                   "bandwidth": number(width.removesuffix("MHz")), "rat": "lte"}
        for key in SIGNAL_KEYS:
            value = number(data.get(prefix + key))
            if value is not None:
                carrier[key] = value
        carriers.append(carrier)
    if data.get("nr_pci"):
        nr = {"band": data.get("nr_band"), "channel": number(data.get("nr_arfcn")),
              "pci": number(data["nr_pci"]), "rat": "nr", **{
                  key: number(data.get("nr_" + key)) for key in ("rsrp", "rsrq", "sinr")
              }}
        if data.get("mode") == "NR":
            cell.update(nr)
        elif data.get("mode") == "LTE":
            carriers.append(nr)
    return {
        "firmware": data.get("firmware"), "phone": data.get("phone"),
        "upstream": data.get("android_upstream"),
        "identity": {key: data[key] for key in ("imei", "imsi", "iccid") if data.get(key)},
        "active_slot": number(data.get("android_slot")),
        "slots": [int(sim["slot"]) for sim in data.get("android_sims", []) if sim.get("slot", "").isdigit()],
        "battery": {key: data[key] for key in (
            "battery", "battery_charging", "battery_voltage", "battery_health", "thermal_status"
        ) if key in data},
        "temperatures": {key: number(value) for key, _, value in (
            item.partition("=") for item in data.get("temps", "").split()
        ) if key and number(value) is not None},
        "cell": cell, "carriers": carriers, "neighbors": neighbors,
        "aggregation_count": number(data.get("android_ca_carriers")),
        "aggregation_bandwidth": number(data.get("android_ca_bandwidth")),
        "plmn": "".join((data.get("operator_mcc", ""), data.get("operator_mnc", ""))),
        "volte": data.get("volte"), "wfc": data.get("android_wfc"),
    }


def usb_network(port):
    if not re.fullmatch(r"[0-9]+-[0-9.]+", port):
        return {}
    parent = (Path("/sys/bus/usb/devices") / port).resolve()
    for entry in Path("/sys/class/net").iterdir():
        physical = (entry / "device").resolve()
        if parent not in physical.parents:
            continue
        network = interface_network(entry.name)
        if network:
            return network
    return {}


def interface_network(name):
    if not re.fullmatch(r"[a-zA-Z0-9_.:@-]{1,15}", name):
        return {}
    result = run(["ip", "-j", "address", "show", "dev", name],
                 capture_output=True, timeout=3, check=True)
    entries = json.loads(result.stdout)
    addresses = {item["family"]: item["local"] for entry in entries
                 for item in entry.get("addr_info", []) if item["scope"] == "global"}
    if not addresses:
        return {}
    output = {"interface": name, "ipv4": addresses.get("inet"), "ipv6": addresses.get("inet6")}
    for key in ("rx_bytes", "tx_bytes"):
        output[key] = int((Path("/sys/class/net") / name / "statistics" / key).read_text())
    return output


def connection_path(interface):
    state = run(["nmcli", "-g", "GENERAL.STATE,GENERAL.CON-PATH", "device", "show", interface],
                capture_output=True, text=True, timeout=3)
    values = state.stdout.splitlines()
    if len(values) != 2 or not values[0].startswith("100 "):
        return None
    return values[1] if values[1].startswith("/org/freedesktop/NetworkManager/ActiveConnection/") else None


def activation_time(interface):
    event = run(["journalctl", "-b", "-u", "NetworkManager", "--grep",
                 rf"device \({re.escape(interface)}\): state change: .* -> activated ", "-n", "1",
                 "--no-pager", "-o", "json"], capture_output=True, timeout=3)
    if event.stdout:
        timestamp = int(json.loads(event.stdout)["__MONOTONIC_TIMESTAMP"]) / 1000000
        if 0 < timestamp <= monotonic():
            return timestamp
    return None
