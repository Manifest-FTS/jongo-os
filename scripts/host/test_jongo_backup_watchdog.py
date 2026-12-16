import importlib
from datetime import datetime, timezone
import unittest

watchdog = importlib.import_module("jongo-backup-watchdog")
NOW = datetime(2026, 12, 16, 15, tzinfo=timezone.utc).timestamp()


class WatchdogTest(unittest.TestCase):
    def test_worker_stale_even_when_site_has_a_recent_snapshot(self):
        issues = watchdog.evaluate({
            "worker": "2026-12-16T13:30:00Z",
            "sites": [{"id": "site", "slug": "example", "eligible": True, "frequency": 24,
                       "last": "2026-12-16T14:00:00Z", "created": "2026-12-01T00:00:00Z"}],
        }, NOW)
        self.assertEqual(list(issues), ["worker"])

    def test_frequency_grace_thresholds_and_unknown_eligibility(self):
        def site(key, eligible, hours, last=None, created="2026-12-01T00:00:00Z"):
            return dict(id=key, slug=key, eligible=eligible, frequency=hours, last=last, created=created)

        issues = watchdog.evaluate({
            "worker": "2026-12-16T14:00:00Z",
            "sites": [
                site("multi-day", True, 48, "2026-12-15T07:00:00Z"),
                site("new", True, 24, created="2026-12-16T09:00:00Z"),
                site("unknown", None, 24),
                site("short", True, 6, "2026-12-16T07:00:00Z"),
                site("critical", True, 24, "2026-12-14T15:00:00Z"),
                site("never", True, 24),
                site("new-unknown", None, 24, created="2026-12-16T09:00:00Z"),
            ],
        }, NOW)
        self.assertEqual({key: value["level"] for key, value in issues.items()}, {
            "eligibility:unknown": 1, "backup:short": 1, "backup:critical": 2, "backup:never": 3,
        })

    def test_reminders_escalation_and_clear(self):
        current = {"same": {"level": 1}, "escalated": {"level": 2}, "reminder": {"level": 2}}
        prior = {"same": {"level": 1, "sent": NOW - 60},
                 "escalated": {"level": 1, "sent": NOW - 60},
                 "reminder": {"level": 2, "sent": NOW - 86400}}
        self.assertEqual(set(watchdog.pending(current, prior, NOW)), {"escalated", "reminder"})
        payload = watchdog.payload_for({}, {"worker": {"text": "old status"}}, {})
        self.assertEqual(payload["tone"], "success")
        self.assertIn("old status", payload["message"])
