"""Generate a Markdown index of physical modem rules, preserving variant guards."""
from pathlib import Path

CATALOG = Path(__file__).resolve().parents[1] / "root/usr/share/5gmodem/modem/catalog.tsv"


def rows(lines):
    for line in lines:
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        key, condition, properties = line.strip().split("\t")
        bus, ident = key.split("/")
        if bus == "vendor":
            continue
        fields = dict(item.split("=", 1) for item in properties.split())
        model = fields.get("label") or fields.get("generic_label") or fields.get("variants", "-")
        rules = ", ".join(f"{k}={fields[k]}" for k in ("metrics", "bands", "gps", "web", "band_access", "prefer") if k in fields)
        yield (bus.upper(), ident[:4] + ":" + ident[4:], condition, model.replace("_", " "), rules or "-")


if __name__ == "__main__":
    print("Physical profile rules. Matching rows combine in order. Device support depends on firmware and available ports.\n")
    print("| Bus | ID | Condition | Model | Rules |\n|---|---|---|---|---|")
    for row in rows(CATALOG.read_text(encoding="utf-8").splitlines()):
        print("| " + " | ".join(value.replace("|", r"\|") for value in row) + " |")
