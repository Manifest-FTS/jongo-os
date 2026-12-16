#!/usr/bin/env python3
"""Alert Jongo admins when scheduled full-site backups stop completing."""

import argparse
from datetime import datetime
import importlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time

NOTIFY = importlib.import_module("wordpress-security-notify")
STATE = Path("/var/lib/jongo-backup-watchdog/alerts.json")
HOUR = 3600

QUERY = r"""
const { PrismaClient } = require("@prisma/client");
const db = new PrismaClient();
(async () => {
  const [worker] = await db.$queryRaw`
    SELECT max(completed_on) AS last FROM (
      SELECT completed_on FROM pgboss.job WHERE name='backup-reconcile' AND state='completed'
      UNION ALL
      SELECT completed_on FROM pgboss.archive WHERE name='backup-reconcile' AND state='completed'
    ) completed
  `;
  const defaultOn = !["false", "0", "off", "no"].includes(
    (process.env.JONGO_SCHEDULED_BACKUPS || "").trim().toLowerCase()
  );
  const sites = await db.$queryRaw`
    SELECT s.id, s.slug, s."backupEligible" AS eligible, s."createdAt" AS created,
      s."backupFrequencyHours" AS frequency,
      max(b."completedAt") AS last
    FROM "Site" s LEFT JOIN "SiteBackup" b ON b."siteId" = s.id
      AND b.trigger='scheduled' AND b.status='success' AND b."resticSnapshotId" IS NOT NULL
      AND b."resourceUuid"=s."coolifyServiceUuid"
    WHERE s."deletedAt" IS NULL AND NOT s."isStagingResource"
      AND nullif(btrim(s."coolifyServiceUuid"), '') IS NOT NULL
      AND coalesce(s."backupScheduleEnabled", ${defaultOn})
      AND s."backupEligible" IS DISTINCT FROM false
    GROUP BY s.id
    ORDER BY s.slug
  `;
  console.log(JSON.stringify({worker: worker.last, sites}));
})().catch(error => {
  console.error("Could not read the backup catalogue or worker history:", error.code || error.name);
  process.exitCode = 1;
}).finally(() => db.$disconnect());
"""


def collect(container):
    result = subprocess.run(
        ["docker", "exec", "-w", "/app", container, "node", "-e", QUERY],
        check=True, stdout=subprocess.PIPE, text=True, timeout=45,
    )
    return json.loads(result.stdout)


def age(now, value):
    return (now - datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()) / HOUR


def evaluate(snapshot, now):
    issues = {}
    worker = snapshot["worker"]
    if not worker or age(now, worker) >= 1.5:
        issues["worker"] = {"level": 2, "text": f"No successful scheduler pass in 90 minutes (last: {worker or 'none'})."}
    for site in snapshot["sites"]:
        elapsed = age(now, site["last"] or site["created"])
        if site["eligible"] is None:
            if age(now, site["created"]) >= 24:
                issues[f'eligibility:{site["id"]}'] = {
                    "level": 1, "text": f'{site["slug"]}: backup eligibility is unknown.'
                }
            continue
        interval = site["frequency"] if site["frequency"] > 0 else 24
        if elapsed >= interval + 2:
            level = 3 if elapsed >= interval + 48 else 2 if elapsed >= interval + 24 else 1
            issues[f'backup:{site["id"]}'] = {
                "level": level, "text": f'{site["slug"]}: last scheduled full backup: '
                f'{site["last"] or "none"} (every {interval}h).',
            }
    return issues


def pending(current, prior, now):
    return {
        key: issue for key, issue in current.items()
        if key not in prior or issue["level"] > prior[key]["level"] or now - prior[key]["sent"] >= 24 * HOUR
    }


def payload_for(changes, cleared, current):
    level = max((issue["level"] for issue in current.values()), default=0)
    lines = [f"**Outstanding:** {len(current)}; **new, escalated or due for reminder:** {len(changes)}."]
    lines.extend(f'- {issue["text"]}' for issue in changes.values())
    if cleared:
        lines.append("**No longer flagged:**")
        lines.extend(f'- {issue["text"]}' for issue in cleared.values())
    if current:
        lines.append("Check the scheduler and latest successful scheduled snapshots. Manual backups and "
                     "Coolify database dumps do not reset this full-site backup alert.")
    return {
        "subject": "Jongo scheduled backup health needs attention" if level else "Jongo backup health alerts cleared",
        "message": "\n".join(lines)[:19500],
        "tone": "danger" if level >= 2 else "warning" if level else "success",
        "badgeLabel": "Hosting Health",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--service-uuid", default=os.environ.get("JONGO_SERVICE_UUID"))
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    if not args.service_uuid:
        parser.error("JONGO_SERVICE_UUID is required")
    now = time.time()
    try:
        container = NOTIFY.find_container(args.service_uuid)
        try:
            prior = json.loads(STATE.read_text(encoding="utf-8"))
        except FileNotFoundError:
            prior = {}
        probe_failed = False
        try:
            current = evaluate(collect(container), now)
        except (ValueError, KeyError, subprocess.SubprocessError) as error:
            print(f"Backup watchdog could not collect health: {error}", file=sys.stderr)
            probe_failed = True
            current = {**prior, "probe": {"level": 2, "text": "The host watchdog could not read backup health."}}
        changes = current if args.dry_run else pending(current, prior, now)
        cleared = {key: issue for key, issue in prior.items() if key not in current}
        if args.dry_run:
            print(json.dumps(payload_for(changes, cleared, current)))
        elif changes or cleared:
            result = NOTIFY.send(container, payload_for(changes, cleared, current))
            print(json.dumps(result), flush=True)
            if result.get("emailSentCount", 0) < 1:
                raise ValueError("No admin emails were accepted; will retry")
            state = {key: {**issue, "sent": now if key in changes else prior[key]["sent"]}
                     for key, issue in current.items()}
            tmp = STATE.with_suffix(".tmp")
            tmp.write_text(json.dumps(state), encoding="utf-8")
            tmp.replace(STATE)
        print(f"Backup watchdog: {len(current)} outstanding issue(s)", file=sys.stderr)
        return 2 if probe_failed else 0
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print(f"Backup watchdog failed: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
