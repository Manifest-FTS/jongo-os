import importlib.util
from pathlib import Path
import unittest


spec = importlib.util.spec_from_file_location(
    "bonsai", Path(__file__).with_name("bonsai-create-tasks.py"))
bonsai = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bonsai)

MEMBERS = [
    {"company_member_id": 1, "name": "Kevin Williams", "email": "devkev@manifestfts.com", "deactivated_at": None},
    {"company_member_id": 2, "name": "Kevin Adams", "email": "kevin@kadamsphoto.com", "deactivated_at": None},
    {"company_member_id": 3, "name": "Arun", "email": "andjhait@gmail.com", "deactivated_at": None},
    {"company_member_id": 4, "name": "Arun Old", "email": "old@example.com", "deactivated_at": "2025-01-01T00:00:00Z"},
]


class ResolveAssigneeTests(unittest.TestCase):
    def test_unique_match_ignores_deactivated_members(self):
        self.assertEqual(bonsai.resolve_assignee("arun", MEMBERS), 3)

    def test_exact_email_wins_over_ambiguous_name(self):
        self.assertEqual(bonsai.resolve_assignee("devkev@manifestfts.com", MEMBERS), 1)

    def test_ambiguous_name_is_rejected(self):
        with self.assertRaises(bonsai.BonsaiError):
            bonsai.resolve_assignee("kevin", MEMBERS)


class BuildRequestsTests(unittest.TestCase):
    def test_existing_and_duplicate_titles_are_skipped(self):
        spec = {"project_id": 9, "tasks": [
            {"title": "Merge PR", "assignee": "arun", "priority": "high", "bogus": "x"},
            {"title": "Rotate keys ", "assignee": "devkev@manifestfts.com"},
            {"title": "merge pr", "assignee": "arun"},
        ]}
        planned, skipped = bonsai.build_requests(spec, MEMBERS, ["Rotate keys"])
        self.assertEqual(planned, [{"task": {"title": "Merge PR", "priority": "high",
                                             "project_id": 9, "assignee_member_id": 3}}])
        self.assertEqual(skipped, ["Rotate keys", "merge pr"])


if __name__ == "__main__":
    unittest.main()
