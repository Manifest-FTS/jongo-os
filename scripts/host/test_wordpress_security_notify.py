import importlib.util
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
                patch.object(notify.subprocess, "run", return_value=result) as run, \
                patch("builtins.print"):
            self.assertEqual(notify.main(), 2)
            self.assertEqual(run.call_count, 1)

    def test_missing_provider_acknowledgment_is_not_success(self):
        outputs = [
            subprocess.CompletedProcess([], 0, stdout="a" * 24 + "-123\n", stderr=""),
            subprocess.CompletedProcess([], 0, stdout="{}", stderr="")
        ]
        with patch("sys.argv", ["notify", "--service-uuid", "a" * 24]), \
                patch.object(notify.subprocess, "run", side_effect=outputs), \
                patch("builtins.print"):
            self.assertEqual(notify.main(), 2)


if __name__ == "__main__":
    unittest.main()
