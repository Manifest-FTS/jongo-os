# WordPress security operations policy

## Ownership and operating rules

Incident review owner: **arunj@manifestfts.com**. The on-call operator performs
urgent, reversible containment; the reviewer approves ambiguous content removal,
package replacement, credential rotation coordination and incident closure.

This policy implements the WordPress controls identified in
[S-12 of the security audit](audit/SECURITY_AUDIT.md).
It applies to production and staging, including inactive plugins and themes.
Shared hosting is a reason to inspect the fleet, not proof of cross-site spread.

- Preserve a database snapshot and the complete site volume in a root-only
  directory outside every webroot before changing content or files. Record UTC
  timestamps, affected service UUIDs, hashes and exact changes. Verify backup
  readability; never treat the infected backup as a safe restore source.
- Do not store credentials, private keys, customer content, database exports or
  payload source in Git, tickets or alerts. Keep evidence access restricted.
  Retain incident evidence for 30 days after closure unless an approved legal or
  contractual requirement overrides this; the reviewer authorizes its deletion.
- Automate discovery, read-only scanning and alerts. Do **not** automatically
  delete posts, accounts, plugin directories or files on a signature match.
  Multilingual content, `eval` and `base64_decode` alone are not proof of malware.
- Never load a compromised WordPress runtime to inspect it. Use host-volume reads
  and direct database queries; `wp --skip-plugins --skip-themes` still loads
  configuration and may load MU plugins/drop-ins.
- A failed, interrupted or partially unreadable scan is **INCOMPLETE**, never
  clean. A zero-indicator scan is not a malware-free certification.

## Immediate response: spam on a homepage

1. Confirm the public domain, container UUID, volume and database. Check both
   the primary and fallback domains; do not infer the site solely from its name.
2. Capture the public response and take verified database/file backups. Use
   database credentials internally from container environment; never echo them.
3. Identify an explicit spam cohort using content, chronology and client context.
   Save its IDs and original statuses. Move confirmed injected posts to `draft`
   to remove them from public listings. Hold ambiguous posts for review; preserve
   legitimate posts, pages, media, revisions and custom post types.
4. Disable confirmed malicious plugin entries and move payloads outside the
   webroot. Disabling a plugin is insufficient: its PHP can still be requested
   directly, and copies may be injected into legitimate theme/plugin files.
5. Revoke backdoor privileges, randomize its password and invalidate WordPress
   sessions. Keep account/content evidence. Coordinate password and application
   password resets for legitimate administrators; rotate salts, DB credentials
   and exposed hosting/API/SSH credentials through their managed configuration.
6. Restart only the affected PHP container when necessary to clear OPcache,
   wait for readiness and purge the site's caches through approved mechanisms.
   Check a cache-busted and ordinary public homepage, legitimate page and feed;
   verify spam is no longer published and removed URLs are not still cached.
7. If persistence cannot be safely removed, restrict the affected site's ingress
   or place it in maintenance mode. Do not stop unrelated client containers.

Rollback requires reviewer approval: restoring malicious code or republishing the
entire quarantined cohort is not a safe rollback. Restore only verified legitimate
content/files, using recorded IDs and original statuses.

## Scanning and triage

[The host IOC scanner](../scripts/host/wordpress-security-scan.py) discovers
running `wordpress-<uuid>` containers and reads their verified named volumes.
It never executes PHP, follows symlinks, queries credentials or mutates site files.
It reports known incident signatures, executable uploads, symlinks and read errors.
Exit codes: `0` no known indicators; `1` findings requiring review; `2` incomplete.
Bind-mounted or stopped sites require a separate offline inventory/scan. The IOC
scan covers PHP/config/script/icon files up to 16 MiB, not all media or archives.

Run it hourly, immediately after deployments/imports and after each remediation.
The timer's single service prevents overlapping scheduled runs. Review the fleet,
not just the reported site. For every finding, record site UUID, file, line,
SHA-256, rule, severity, disposition and reviewer. Correlate identical hashes,
timestamps, imports and shared credentials before alleging lateral movement.

Additional required incident checks:

- Official WordPress core checksums for the installed version/locale, plus
  unexpected root/core files, `.user.ini`, `.htaccess`, cron jobs, MU plugins,
  drop-ins, scheduled hooks, admin capabilities and application passwords.
- Trusted vendor/package comparison for active **and inactive** themes/plugins.
  Replace compromised packages from trusted releases after a staging/backup
  check; preserve legitimate customizations. Verify premium plugins against the
  licensed vendor distribution, not an unofficial download.
- ClamAV/LMD with current definitions and explicit exit-code handling. Record
  engine/version, definition age, start/end time, scanned files and errors.
  Missing engines, stale definitions or scan errors block closure.
- Review access/authentication/deployment logs, publishing activity, vulnerable
  plugin versions and import history. Finding a backdoor is not proof of the
  initial entry point.
- Host-level inspection when there are host indicators: Docker socket mounts,
  privileged containers, SSH keys, processes, scheduled tasks and filesystem
  persistence. Scan volumes on each host; do not assume the control plane is safe.

## Host installation and alerting

On the client-app host, copy the scanner and units from
[scripts/host](../scripts/host). Run the focused tests with Python 3 on Linux:

```sh
python3 -m unittest discover -s scripts/host -p test_wordpress_security_scan.py -v
install -d -m 0755 /usr/local/lib/jongo
install -m 0755 scripts/host/wordpress-security-scan.py /usr/local/lib/jongo/
install -m 0644 scripts/host/jongo-wordpress-security-scan.service /etc/systemd/system/
install -m 0644 scripts/host/jongo-wordpress-security-scan.timer /etc/systemd/system/
install -m 0644 scripts/host/jongo-wordpress-security-alert.service /etc/systemd/system/
install -m 0644 scripts/host/jongo-wordpress-security-scan.logrotate /etc/logrotate.d/jongo-wordpress-security-scan
test -e /var/log/jongo-wordpress-security-scan.jsonl || install -m 0600 /dev/null /var/log/jongo-wordpress-security-scan.jsonl
systemd-analyze verify /etc/systemd/system/jongo-wordpress-security-*.service /etc/systemd/system/jongo-wordpress-security-scan.timer
systemctl daemon-reload
systemctl enable --now jongo-wordpress-security-scan.timer
systemctl start jongo-wordpress-security-scan.service
systemctl list-timers jongo-wordpress-security-scan.timer --no-pager
journalctl -u jongo-wordpress-security-scan.service -u jongo-wordpress-security-alert.service --no-pager -n 30
```

Do not truncate an existing report log when updating an installation. Findings
intentionally make the oneshot service fail and trigger an `authpriv.alert`
message naming the reviewer and local report location. JSON reports are root-only
and rotated daily. Forward this alert through the organization's approved
monitoring/mail system to the reviewer and on-call, and test delivery. **A local
syslog message does not establish that an email was sent.** Until delivery is
verified, the on-call must inspect the report at least daily and after every run
with nonzero status. Escalate confirmed backdoors immediately; triage other
findings within one business day.

The existing `SecuritySchedulerWorker` is a placeholder and is not the scheduler
for this policy. The existing ClamAV reporting script suppresses scanner errors;
do not use it or the internal scan-report endpoint as clean-scan evidence until
their failure handling/authentication have been hardened and tested.

## Preventing recurrence and closure

- Deny executable files in uploads at Apache configuration level, mounted
  read-only per site and persisted in Coolify compose configuration. Test nested
  uploads and normal images. A writable upload `.htaccess` alone is insufficient.
- Disable the theme/plugin editor (`DISALLOW_FILE_EDIT`); restrict direct file
  modification where the managed update workflow supports it. Remove unused
  file-manager plugins after approval and maintain trusted package inventory.
- Keep per-site networks and DB credentials, no Docker socket/privileged mounts,
  least-privilege SFTP access, timely core/plugin updates, administrator MFA,
  off-host protected backups and tested restore procedures.
- Review unsupported/premium plugins with the reviewer before updating; do not
  blindly enable an old disabled package as part of cleanup.
- Closure requires verified public content, trusted core/package integrity,
  reviewed accounts/cron/config, current full AV scan, credential rotation,
  verified alert delivery, no unexplained scan errors and no recurrence during
  24-hour and 72-hour follow-up checks. Record unresolved risks explicitly.

See the [Fuscarino incident record](incidents/fuscarino-2026-12-11.md) for the
initial response and outstanding fleet review.
