# Backup Read Model

## Purpose

Define the operator-facing fields Jongo should use when presenting backup state.

This is a display contract, not an execution contract.

## Scheduled backups and promotion readiness

Show the most recent scheduled success separately from manual restore points.
If scheduled runs stop across sites, check the production worker log for
`backup-reconcile` failures. For an embedded worker leave `BACKUP_RECONCILE_URL`
blank: the job must call the local app, not its public domain. After a config
change, redeploy and verify a completed `scheduled` record, not only a job start.

### Independent production backup monitoring

Install the watchdog on the client-app host, independently of the Jongo worker:

```sh
install -m 0644 scripts/host/jongo-backup-watchdog.py /usr/local/lib/jongo/
install -m 0644 scripts/host/jongo-backup-watchdog.{service,timer} /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now jongo-backup-watchdog.timer
systemctl start jongo-backup-watchdog.service
journalctl -u jongo-backup-watchdog.service -n 20
```

It uses the installed Jongo admin notifier and production service UUID from
`/etc/jongo-wordpress-security.env`. Every 15 minutes it checks pg-boss for a
completed backup-reconcile job in the last 90 minutes and checks each enrolled
resource's latest successful scheduled snapshot. It warns at the configured
backup interval plus two hours, escalates at plus 24 and 48 hours, and reports
eligibility still unknown after the resource's first day. It sends transitions
and daily reminders, not an email every check. A cleared alert means the
condition is no longer flagged; confirm snapshot completion before closing a
ticket. Manual snapshots and Coolify database dumps do not reset the clock.

The host check still needs the Jongo container/database and a working mail
route. Monitor failed watchdog units and configure Uptime Kuma's independent
push monitor (`JONGO_BACKUP_KUMA_PUSH_URL`) for total host or service failure.
Check the full-site offsite snapshot and the separate Coolify SQL dump paths
independently. A successful catalogue entry does not replace a restore rehearsal.

Promotion may use a recent manual backup. Check the selected production app,
its staging opt-in and its exact or recorded staging target before presenting
Go Live. A shared project environment does not establish that a staging copy
belongs to this app. Confirm the staging URL and check for newer production
changes before publishing. If a promotion error names a sibling site, compare
the requested site with the site recorded in the staging audit log before
retrying. The promotion handler must operate on the same site it authorized.

## What Jongo Should Answer

- What is backed up?
- Is it local only or offsite replicated?
- What app/client does this backup belong to?
- Can it restore app-level data, files, or whole-server state?
- Is it safe to create staging from this backup?

## Display Dimensions

### Layer Type

Show the backup layer first:

- database
- files/media
- source
- snapshot
- offsite replica

### Ownership Context

Show stable resource labels next to the backup row:

- client
- app
- database or service resource name

### Locality

Show local and offsite as separate states:

- local scheduled
- local successful
- local failed
- offsite pending
- offsite replicated
- offsite unknown
- offsite failed

### Restore Scope

Show the highest restore scope the backup can support:

- database data
- files/media
- app-level state
- whole-server recovery

### Staging Safety

Show staging safety only when the restore scope is sufficient for the intended workflow.

- database-only backups are not full WordPress clone-safe
- files/media coverage is required for full site restore readiness
- offsite replication is required before calling a backup fully protected

## Source-of-Truth Rules

- Database telemetry is authoritative for database backup state.
- Offsite status is a distinct status dimension, not a hidden property of local backup success.
- Do not infer files/media coverage from database coverage.
- Do not infer whole-server recovery from app-level backup state.

## Scope Boundary

This document is descriptive only.

- No runtime behavior changes
- No backup execution changes
- No restore execution changes
- No schedule mutation changes