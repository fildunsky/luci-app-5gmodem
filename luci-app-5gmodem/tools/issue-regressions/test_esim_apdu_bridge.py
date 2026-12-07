import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


BRIDGE = Path(__file__).resolve().parents[2] / "root/usr/share/5gmodem/esim-apdu-bridge.sh"


class EsimApduBridgeTest(unittest.TestCase):
    def test_cgla_responses(self):
        requests = "".join(
            json.dumps({"type": "apdu", "payload": {"func": func, "param": param}},
                       separators=(",", ":")) + "\n"
            for func, param in (("logic_channel_open", "0000"), ("transmit", "00A40000"))
        )
        for first, retry, expected in (
            ('+CGLA: 4,"6115"', "", "6115"),
            (" +CGLA: 4, 6115 ", "", "6115"),
            ("+CGLA: 8,Bf3e9000", "", "Bf3e9000"),
            ("+CGLA: 4,6115error", "+CGLA: 4,9000", "9000"),
            ('+CGLA: 4,"6115', "", None),
            ("+CGLA: 5,61150", "+CGLA: 2,90", None),
        ):
            with self.subTest(first=first, retry=retry), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                bridge = root / BRIDGE.name
                bridge.write_text(BRIDGE.read_text().replace("/tmp/5gmodem", str(root)))
                for name, body in {
                    "jsonfilter": """read -r line
case "$2:$line" in
    @.payload.func:*logic_channel_open*) echo logic_channel_open ;;
    @.payload.func:*) echo transmit ;;
    @.payload.param:*logic_channel_open*) echo 0000 ;;
    @.payload.param:*) echo 00A40000 ;;
esac
""",
                    "sms_tool": """case "$4" in
    AT+CCHO=*) printf '+CCHO: 1\\r\\n' ;;
    'AT+CGLA=1,8,"00A40000"')
        if [ -e "$TEST_CALL" ]; then
            printf '%s\\r\\n' "$TEST_RETRY"
        else
            : > "$TEST_CALL"
            printf '%s\\r\\n' "$TEST_FIRST"
        fi ;;
esac
""",
                    "sleep": "exit 0",
                }.items():
                    tool = root / name
                    tool.write_text("#!/bin/sh\n" + body)
                    tool.chmod(0o755)
                result = subprocess.run(
                    ["sh", str(bridge), "/dev/null", str(root / "result")],
                    input=requests, text=True, capture_output=True, check=True,
                    env={**os.environ, "PATH": f"{root}:{os.environ['PATH']}",
                         "TEST_CALL": str(root / "called"), "TEST_FIRST": first, "TEST_RETRY": retry},
                )
                opened, transmitted = map(json.loads, result.stdout.splitlines())
                self.assertEqual(opened["payload"], {"ecode": 1})
                self.assertEqual(
                    transmitted["payload"],
                    {"ecode": 0, "data": expected} if expected else {"ecode": -1},
                )


if __name__ == "__main__":
    unittest.main()
