import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


class ReportScannerTests(unittest.TestCase):
    def run_scanner(self, code, delivery_code=0, stale=False):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            tools = {
                "clamscan": """#!/usr/bin/env python3
import os,sys,datetime
if '--version' in sys.argv:
    day=datetime.datetime.now(datetime.timezone.utc)
    if os.environ['TEST_STALE']=='true':day-=datetime.timedelta(days=3)
    print('ClamAV 1.5.5/28208/'+day.strftime('%a %b %d %H:%M:%S %Y'))
    sys.exit(0)
code=int(os.environ['TEST_SCAN_EXIT'])
if code==2:
    print('Cannot read scan database',file=sys.stderr)
else:
    if code==1:print('/tmp/a"b: c.php: Test.Signature FOUND')
    print('Scanned files: 1')
sys.exit(code)
""",
                "curl": """#!/usr/bin/env python3
import os,sys
from pathlib import Path
args=sys.argv[1:]
Path(os.environ['TEST_DELIVERY']).write_text(args[args.index('--data-binary')+1])
print('{"success":true}')
sys.exit(int(os.environ['TEST_DELIVERY_EXIT']))
"""
            }
            for name, text in tools.items():
                path = root / name
                path.write_text(text)
                path.chmod(0o755)
            env = {**os.environ, "PATH": str(root) + os.pathsep + os.environ["PATH"],
                   "JONGO_OS_API_URL": "https://example.test", "SCANNER_HMAC_SECRET": "test-only",
                   "TEST_SCAN_EXIT": str(code), "TEST_DELIVERY_EXIT": str(delivery_code),
                   "TEST_STALE": "true" if stale else "false",
                   "TEST_DELIVERY": str(root / "delivery.json")}
            result = subprocess.run(
                ["bash", str(Path(__file__).with_name("jongo-lmd-scanner.sh")),
                 "--site-id", "site-test", "--target-dir", str(root)],
                env=env, capture_output=True, text=True, timeout=30)
            payload = json.loads((root / "delivery.json").read_text())
            return result, payload

    def test_scanner_errors_are_reported_failed(self):
        result, payload = self.run_scanner(2)
        self.assertEqual(result.returncode, 2)
        self.assertEqual(payload["status"], "FAILED")
        self.assertIn("Cannot read scan database", payload["errorDetails"])

    def test_finding_paths_are_json_escaped_and_keep_colons(self):
        result, payload = self.run_scanner(1)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(payload["status"], "COMPLETED")
        self.assertEqual(payload["findings"][0]["path"], '/tmp/a"b: c.php')

    def test_report_delivery_failure_does_not_print_success(self):
        result, _ = self.run_scanner(0, delivery_code=22)
        self.assertEqual(result.returncode, 22)
        self.assertNotIn("Scan reported", result.stdout)

    def test_stale_definitions_are_reported_failed(self):
        result, payload = self.run_scanner(0, stale=True)
        self.assertEqual(result.returncode, 2)
        self.assertEqual(payload["status"], "FAILED")
        self.assertIn("stale", payload["errorDetails"])


if __name__ == "__main__":
    unittest.main()
