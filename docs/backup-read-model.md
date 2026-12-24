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
route, so it cannot report its own failure. An external dead-man monitor
covers that.

### External dead-man monitor

- **Where:** a separate Uptime Kuma 1.23.17 on the control-plane host
  (`5.78.204.111`), at `https://deadman.jongo.app`. It is not the
  `kuma.manifest-fts.com` instance, which runs on the client-app host and would
  go down with it. The compose file is in `/data/jongo-deadman/`. The admin login
  is in `/data/jongo-deadman/admin-credentials.json` (root-only). Operate it from
  that host with `jongo-deadman-ctl status|pause|resume|edit '<json>'`.
- **Monitor:** a push monitor, "Jongo backup watchdog heartbeat (client-app host
  5.78.216.68)". Heartbeat interval is 1200 s with 0 retries, and it alerts the
  same email (SMTP2GO) and Slack channels as the main Kuma.
- **Sender:** `jongo-backup-heartbeat.py` runs as `ExecStopPost` of
  `jongo-backup-watchdog.service`, so it runs after every attempt. A clean run
  pushes `up`. A failed, crashed or timed-out run pushes `down` at once. The
  push URL is in `/etc/jongo-backup-heartbeat.env` (root-only, contains the
  token; never log it).
- **What alerts:** a down push means the watchdog failed. A missed heartbeat
  (no push for 20 minutes) means the timer stopped, the host is down or
  unreachable, or the sender cannot run. Late backups do not trip this
  monitor; the watchdog emails admins about those itself.

Install or update the client-app host side:

```sh
install -m 0644 scripts/host/jongo-backup-heartbeat.py /usr/local/lib/jongo/
install -m 0644 scripts/host/jongo-backup-watchdog.service /etc/systemd/system/
umask 077; echo 'JONGO_BACKUP_KUMA_PUSH_URL=https://deadman.jongo.app/api/push/<token>' > /etc/jongo-backup-heartbeat.env
systemctl daemon-reload && systemctl start jongo-backup-watchdog.service
journalctl -u jongo-backup-watchdog.service -n 5   # expect "Backup heartbeat: pushed up (accepted)"
```

To change the token, edit the monitor in the dead-man Kuma and update the env
file. Before planned client-app host maintenance, pause the monitor **and then
push once or restart the Kuma container** (`docker compose restart` in
`/data/jongo-deadman`). In Kuma 1.23, pausing a push monitor does not cancel its
already-scheduled check, so one missed-heartbeat alert can still fire.

Verified 2026-12-17 UTC (real alerts went to the email and Slack channels):

| Test | Result |
|---|---|
| Normal run | watchdog `success` → pushed up, UP 04:24:49 |
| Missed heartbeat (window cut to 60 s, timer stopped) | DOWN alert 04:26:24; no repeat alert at 04:27:30 |
| Recovery (timer restarted, run) | UP recovery 04:28:14 |
| Watchdog failure (temporary drop-in, exit 2) | immediate DOWN 04:28:59 "result=exit-code, status=2" |
| Restore | window back to 1200 s, timer enabled, drop-in removed, UP 04:29:24 |

Kuma logged no notification send errors during these tests.

Check the full-site offsite snapshot and the separate Coolify SQL dump paths
independently. A successful catalogue entry does not replace a restore rehearsal.

Promotion may use a recent manual backup. Check the selected production app,
its staging opt-in and its exact or recorded staging target before presenting
Go Live. A shared project environment does not establish that a staging copy
belongs to this app. Confirm the staging URL and check for newer production
changes before publishing.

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