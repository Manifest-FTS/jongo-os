import importlib.util
import json
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch


spec = importlib.util.spec_from_file_location(
    "notify", Path(__file__).with_name("wordpress-security-notify.py"))
notify = importlib.util.module_from_spec(spec)
spec.loader.exec_module(notify)


class NotifyTests(unittest.TestCase):
    def test_no_running_app_fails_without_sending(self):
        result = subprocess.CompletedProcess([], 0, stdout="", stderr="")
        with patch("sys.argv", ["notify", "--service-uuid", "a" * 24]), \
                patch.object(notify, "last_record", return_value=None), \
                patch.object(notify.subprocess, "run", return_value=result) as run, \
                patch("builtins.print"):
            self.assertEqual(notify.main(), 2)
            self.assertEqual(run.call_count, 1)

    def test_missing_acknowledgment_is_not_success(self):
        outputs = [
            subprocess.CompletedProcess([], 0, stdout="a" * 24 + "-123\n", stderr=""),
            subprocess.CompletedProcess([], 0, stdout="{}", stderr="")
        ]
        with patch("sys.argv", ["notify", "--service-uuid", "a" * 24]), \
                patch.object(notify, "last_record", return_value=None), \
                patch.object(notify.subprocess, "run", side_effect=outputs), \
                patch("builtins.print"):
            self.assertEqual(notify.main(), 2)

    def test_sends_through_jongo_admin_flow_without_hardcoded_recipients(self):
        outputs = [
            subprocess.CompletedProcess([], 0, stdout="a" * 24 + "-123\n", stderr=""),
            subprocess.CompletedProcess([], 0, stdout='{"accepted": true, "delivery": "jongo_admin_alert"}', stderr="")
        ]
        with patch("sys.argv", ["notify", "--service-uuid", "a" * 24]), \
                patch.object(notify, "last_record", return_value=None), \
                patch.object(notify.subprocess, "run", side_effect=outputs) as run, \
                patch("builtins.print"):
            self.assertEqual(notify.main(), 0)
        command = run.call_args_list[1].args[0]
        self.assertEqual(command[:6], ["docker", "exec", "-i", "-w", "/app", "a" * 24 + "-123"])
        self.assertIn("/api/internal/security/admin-alert", notify.NODE_SCRIPT)
        self.assertNotIn("@manifestfts.com", notify.NODE_SCRIPT)
        self.assertEqual(json.loads(run.call_args_list[1].kwargs["input"])["tone"], "warning")

    def test_scan_alert_is_metadata_only_and_counts_rules_per_site(self):
        ioc = {"status": "INDICATORS_FOUND", "timestamp": "t", "sites": [
            {"volume": "m7qt76abc_wordpress-files", "filesScanned": 10, "errors": [], "findings": [
                {"path": "wp-content/x.php", "rule": "small-cookie-loader", "line": 1},
                {"path": "wp-content/y.php", "rule": "small-cookie-loader", "line": 1}]},
            {"volume": "a11fc6abc_wordpress-files", "filesScanned": 5, "errors": [], "findings": []}]}
        av = {"status": "NO_INDICATORS", "timestamp": "t", "filesScanned": 15, "errors": [], "sites": []}
        payload = notify.build_scan_alert(ioc, av)
        self.assertEqual(payload["tone"], "danger")
        self.assertIn("2 indicator", payload["subject"])
        self.assertIn("small-cookie-loader x2", payload["message"])
        self.assertEqual(payload["rows"][0]["value"], "m7qt76")
        self.assertNotIn("wp-content/x.php", json.dumps(payload))

    def test_missing_scan_records_are_reported_as_failure(self):
        payload = notify.build_scan_alert(None, None)
        self.assertIn("failed", payload["subject"])
        self.assertIn("MISSING", payload["message"])


if __name__ == "__main__":
    unittest.main()
