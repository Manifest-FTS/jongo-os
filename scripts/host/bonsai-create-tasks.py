#!/usr/bin/env python3
"""Create follow-up tasks in a Bonsai project from a JSON task file.

Task file shape:
  {
    "project_id": 1568051,
    "tasks": [
      {"title": "...", "assignee": "arun", "priority": "high",
       "due_date": "2026-12-15", "description": "<p>HTML</p>"}
    ]
  }

`assignee` matches an active team member by exact email, or by a name/email
substring that must match exactly one member. Tasks whose title already exists
in the project are skipped, so re-running a file is safe.

Requires BONSAI_API_KEY (a bonsai_at_ token). Docs: https://docs.hellobonsai.com/api
"""
import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

API_BASE = "https://app.hellobonsai.com/public-api/v1"
TASK_FIELDS = ("title", "description", "priority", "due_date", "start_date",
               "time_estimate_in_minutes", "tag_ids", "task_status_id")


class BonsaiError(Exception):
    pass


def api(method, path, token, body=None, params=None):
    url = API_BASE + path
    if params:
        url += "?" + urllib.parse.urlencode(params)
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method, headers={
        "Authorization": f"Bearer {token}",
        "Accept": "application/json",
        "Content-Type": "application/json",
        "User-Agent": "jongo-ops-bonsai-tasks/1.0",
    })
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                return json.loads(resp.read() or b"{}")
        except urllib.error.HTTPError as exc:
            if exc.code == 429 and attempt < 2:
                time.sleep(int(exc.headers.get("Retry-After", "5")))
                continue
            raise BonsaiError(f"{method} {path} HTTP {exc.code}: {exc.read()[:500].decode(errors='replace')}")
    raise BonsaiError(f"{method} {path} rate limited")


def list_all(path, token, params=None):
    items, page = [], 1
    while True:
        query = dict(params or {}, **{"page[number]": page, "page[size]": 100})
        resp = api("GET", path, token, params=query)
        items.extend(resp.get("data", []))
        if not resp.get("meta", {}).get("pagination", {}).get("has_more"):
            return items
        page += 1


def resolve_assignee(query, members):
    if query is None or isinstance(query, int) or query == "me":
        return query
    active = [m for m in members if not m.get("deactivated_at")]
    q = str(query).strip().lower()
    exact = [m for m in active if (m.get("email") or "").lower() == q]
    if len(exact) == 1:
        return exact[0]["company_member_id"]
    hits = [m for m in active
            if q in (m.get("name") or "").lower() or q in (m.get("email") or "").lower()]
    if len(hits) != 1:
        names = ", ".join(m.get("name") or m.get("email") or "?" for m in hits) or "none"
        raise BonsaiError(f"assignee {query!r} must match exactly one active member (matched: {names})")
    return hits[0]["company_member_id"]


def build_requests(spec, members, existing_titles):
    project_id = spec["project_id"]
    seen = {t.strip().lower() for t in existing_titles}
    planned, skipped = [], []
    for task in spec["tasks"]:
        title = task["title"].strip()
        if title.lower() in seen:
            skipped.append(title)
            continue
        seen.add(title.lower())
        body = {k: task[k] for k in TASK_FIELDS if k in task}
        body["title"] = title
        body["project_id"] = project_id
        body["assignee_member_id"] = resolve_assignee(task.get("assignee"), members)
        planned.append({"task": body})
    return planned, skipped


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--tasks-file", required=True)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    token = os.environ.get("BONSAI_API_KEY")
    if not token:
        sys.exit("BONSAI_API_KEY is not set")
    with open(args.tasks_file, encoding="utf-8") as fh:
        spec = json.load(fh)

    try:
        members = list_all("/team_members", token)
        existing = list_all("/tasks", token, {"filter[project_id]": spec["project_id"]})
        planned, skipped = build_requests(spec, members, [t.get("title", "") for t in existing])
        created = []
        for req in planned:
            if args.dry_run:
                created.append({"title": req["task"]["title"], "assignee_member_id": req["task"]["assignee_member_id"]})
                continue
            data = api("POST", "/tasks", token, body=req)["data"]
            created.append({"title": data.get("title"), "uuid": data.get("uuid"),
                            "assignee_member_id": data.get("assignee_member_id")})
    except BonsaiError as exc:
        sys.exit(str(exc))

    print(json.dumps({"dryRun": args.dry_run, "created": created, "skippedExisting": skipped}, indent=1))


if __name__ == "__main__":
    main()
