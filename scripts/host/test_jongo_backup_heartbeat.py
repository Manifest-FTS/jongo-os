import importlib
import io
import unittest
import urllib.error
import urllib.parse

heartbeat = importlib.import_module("jongo-backup-heartbeat")
BASE = "https://deadman.example.test/api/push/secret-token"


class Response:
    def __init__(self, status=200, body='{"ok":true}'):
        self.status = status
        self._body = io.BytesIO(body.encode())

    def read(self, size):
        return self._body.read(size)

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class HeartbeatTest(unittest.TestCase):
    def test_success_is_up_and_every_failure_is_down(self):
        self.assertEqual(heartbeat.status_for({"SERVICE_RESULT": "success"})[0], "up")
        for env in ({"SERVICE_RESULT": "exit-code", "EXIT_CODE": "exited", "EXIT_STATUS": "2"},
                    {"SERVICE_RESULT": "timeout", "EXIT_CODE": "killed", "EXIT_STATUS": "TERM"},
                    {"SERVICE_RESULT": "signal"}, {}):
            status, message = heartbeat.status_for(env)
            self.assertEqual(status, "down")
            self.assertIn("failed", message)
        self.assertIn("status=2", heartbeat.status_for({"SERVICE_RESULT": "exit-code", "EXIT_STATUS": "2"})[1])

    def test_push_url_keeps_token_path_and_rejects_non_https(self):
        url = heartbeat.push_url(BASE + "?status=up&msg=old", "down", "x" * 500)
        parts = urllib.parse.urlsplit(url)
        query = urllib.parse.parse_qs(parts.query, keep_blank_values=True)
        self.assertEqual(parts.path, "/api/push/secret-token")
        self.assertEqual(query["status"], ["down"])
        self.assertEqual(len(query["msg"][0]), 200)
        for bad in ("http://deadman.example.test/api/push/t", "https://deadman.example.test/other", "nonsense"):
            with self.assertRaises(ValueError):
                heartbeat.push_url(bad, "up", "ok")

    def test_push_retries_and_reports_without_token(self):
        calls = []

        def flaky(request, timeout):
            calls.append(request.full_url)
            if len(calls) == 1:
                raise urllib.error.URLError("down")
            return Response()

        self.assertEqual(heartbeat.push(BASE, opener=flaky, delay=0), (True, "accepted"))
        self.assertEqual(len(calls), 2)

        ok, detail = heartbeat.push(BASE, opener=lambda r, timeout: Response(body='{"ok":false}'), delay=0)
        self.assertFalse(ok)
        self.assertNotIn("secret-token", detail)

    def test_main_never_fails_the_unit_and_never_prints_the_token(self):
        import contextlib
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertEqual(heartbeat.main({}), 0)
            self.assertEqual(heartbeat.main({"JONGO_BACKUP_KUMA_PUSH_URL": "http://insecure/api/push/secret-token"}), 0)
        self.assertNotIn("secret-token", err.getvalue())


if __name__ == "__main__":
    unittest.main()
