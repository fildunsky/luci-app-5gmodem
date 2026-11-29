"""Run the shared, rate-limited LuCI map provider with desktop storage."""
import json
import os
from pathlib import Path
from shutil import which
from subprocess import run, SubprocessError

BACKEND = Path(__file__).resolve().parents[2] / "luci-app-5gmodem/root/usr/libexec/rpcd/5gmodem_maps"
TOOLS = Path(__file__).resolve().parent / "map-tools"


class Maps:
    def __init__(self, directory, luci_source):
        self.directory = Path(directory)
        default = Path(luci_source).resolve().parents[1] / "staging_dir/host"
        self.libubox = Path(os.environ.get("MODEM5G_LIBUBOX_HOST", default))
        self.jshn = self.libubox / "share/libubox/jshn.sh"
        if not self.jshn.is_file() and which("jshn"):
            self.jshn = Path("/usr/share/libubox/jshn.sh")

    def call(self, method, args=None):
        if method not in ("status", "login", "layers", "tile", "tiles"):
            return {"ok": False, "error": "invalid"}
        if not self.jshn.is_file():
            return {"ok": False, "error": "unavailable"}
        env = {**os.environ, "PATH": os.pathsep.join((str(TOOLS), str(self.libubox / "bin"), os.defpath)),
               "MODEM5G_MAP_JSHN": str(self.jshn), "MODEM5G_MAP_ACCOUNT_DIR": str(self.directory / "accounts"),
               "MODEM5G_MAP_RUNTIME_DIR": str(self.directory / "map-cache")}
        self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        try:
            result = run(["bash", str(BACKEND), "call", method], input=json.dumps(args or {}) + "\n",
                         capture_output=True, text=True, env=env, timeout=40)
            if result.returncode == 0:
                return json.loads(result.stdout)
        except (SubprocessError, OSError, ValueError):
            pass
        return {"ok": False, "error": "unavailable"}
