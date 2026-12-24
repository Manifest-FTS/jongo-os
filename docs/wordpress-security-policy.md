# WordPress security operations policy

## Ownership and operating rules

Incident reviewers: **Jongo platform admins** (users with the `super_admin` or
`admin` role, a PlatformAdmin grant, or the bootstrap admin email). Arun is the
named reviewer. Nobody is hardcoded in tooling: adding or removing a platform
admin in Jongo changes who receives security alerts. The on-call operator performs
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
- Triage on the server. Print paths, sizes, hashes and matched token names, not
  payload source; workstation antivirus will quarantine local scripts or output
  that contain malware fragments, and payloads must not enter Git or tickets.
- Quarantine means **move, never delete**: files go to a timestamped root-only
  (`0700`) directory under `/root/wordpress-incidents/<incident>/` mirroring the
  site path, with a `manifest.json` recording site, path, size, SHA-256 and
  action (`quarantined`/`replaced`). Back up any file before replacing it with
  an official copy. Pause or stop the affected container while moving files that
  are being rewritten, then start fresh workers and check HTTP 200.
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
   Inspect scheduled (`future`) posts as well as published posts, and repeat
   database/public checks after file remediation: cleaned files do not revoke
   stolen publishing credentials or eliminate scheduled spam.
4. Disable confirmed malicious plugin entries and move payloads outside the
   webroot. Disabling a plugin is insufficient: its PHP can still be requested
   directly, and copies may be injected into legitimate theme/plugin files.
5. Revoke backdoor privileges, randomize its password and invalidate WordPress
   sessions. Keep account/content evidence. Coordinate password and application
   password resets for legitimate administrators; rotate salts, DB credentials
   and exposed hosting/API/SSH credentials through their managed configuration.
   Renewed publishing requires immediate containment: preserve the new post and
   request-log window, correlate author/route, and rotate suspected publishing
   access while arranging secure owner access reissue. Restrict an abused
   integration endpoint on that site only; document its impact and reviewer
   approval before restoring it. Do not log request bodies or credentials.
6. After repairing executable code, terminate the affected container's PHP
   workers and start fresh workers; an Apache graceful reload alone can retain
   compromised processes/OPcache. If files are being rewritten, stop that
   container, preserve the rewritten files, restore verified files while stopped,
   then start it and wait for readiness. Recheck hashes through repeated fresh
   requests before reopening unrestricted access. Purge the site's caches
   through approved mechanisms.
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
It reports known incident signatures, heavily obfuscated PHP control flow,
executable uploads, symlinks and read errors.
Exit codes: `0` no known indicators; `1` findings requiring review; `2` incomplete.
Bind-mounted or stopped sites require a separate offline inventory/scan; unused
`*_wordpress-files` volumes with no running container (orphans) are included by
`--fleet`. The IOC scan covers PHP/config/script/icon files up to 16 MiB and other
files whose first 4 KiB contain PHP markers, including disguised media. It does
not verify all media or expand archives. Strictly empty/standard harmless upload
indexes are ignored; appended injections are not. Obfuscation findings require
review, not deletion.

Malware families seen on this fleet and the rule that now reports each one
(confirm before acting; see the incident record for hashes and paths):

| Family | Rule |
|---|---|
| Hidden-admin injection prepended to theme/plugin files | `hidden-admin-backdoor` |
| Cookie/XOR/`$_REQUEST` loaders, small cookie+`base64_decode`+`chr()` loaders | `cookie-code-loader`, `request-xor-loader`, `small-cookie-loader` |
| Self-replicating "WDG" MU-plugin/plugin/theme block | `self-replicating-loader` |
| Obfuscated `cache.php`/`index.php` droppers in `X/X/` duplicate-name dirs | `nested-dropper-dir` |
| "Lock" `.htaccess` denying all PHP except attacker names (`...|suspected)$`), including the **site root** | `php-lock-htaccess` |
| Tiny `eval` stubs with faked mtimes in core/theme dirs | `tiny-eval-stub` |
| PHP inside `.gif`/`.png`/font files | `php-in-media-file` |
| `<!--marker--><?php` `$_POST` decoders | `marker-post-decoder` |
| Uploader/file-manager webshells, fake themes/plugins (random 8-letter slugs) | `confirmed-webshell-hash` |

Signatures lag attackers. Each incident also needs the structural checks below,
because every new family here was first found by a diff, not a signature.

Who may act on a finding:

| Situation | On-call acts immediately (reversible, logged) | Needs platform-admin review (Arun) |
|---|---|---|
| Hash-confirmed webshell, dropper, lock `.htaccess` or file absent from the official release | Quarantine with manifest; restore official copy | Review the manifest within one business day |
| Injected block inside a legitimate file | Remove only the verified injected block, back up the original, `php -l` | Approve if the boundary is ambiguous |
| Heuristic only (obfuscation, executable upload, eval in vendor code) | Nothing beyond recording it | Disposition (benign/quarantine) |
| Spam posts/pages | Move confirmed cohort to `draft`, record IDs | Permanent deletion; ambiguous posts |
| Unknown administrator | Lock out as described below | Deletion, owner contact |
| Premium plugin with infected files | Quarantine infected files only | Vendor reinstall |
| Blocking an endpoint/feature fleet-wide, credential rotation affecting owners | Emergency block if abuse is live | Approve keeping it; coordinate reissue |

Automation stops at detection and alerting: the timers never modify sites.

Run it hourly, immediately after deployments/imports and after each remediation.
The timer's single service prevents overlapping scheduled runs. Review the fleet,
not just the reported site. For every finding, record site UUID, file, line,
SHA-256, rule, severity, disposition and reviewer. Correlate identical hashes,
timestamps, imports and shared credentials before alleging lateral movement.

Additional required incident checks:

- Official WordPress core checksums for the installed version/locale, obtained
  from the trusted WordPress distribution and compared without executing the
  site's PHP. Verify again after fresh workers serve requests; IOC absence is
  not a proxy for integrity. Repeat after imports/deployments and at incident
  follow-up checkpoints. Also inspect
  unexpected root/core files, `.user.ini`, `.htaccess`, cron jobs, MU plugins,
  drop-ins, scheduled hooks, admin capabilities and application passwords.
- Trusted vendor/package comparison for active **and inactive** themes/plugins.
  Run the read-only
  [package verifier](../scripts/host/wordpress-package-verify.py) against every
  document root (`python3 wordpress-package-verify.py /var/lib/docker/volumes/*_wordpress-files/_data`);
  it compares each wordpress.org plugin to its published per-file checksums and
  lists modified files and extra executables. Extra whole subtrees (`vendor/`,
  `api/`, `src/`, build assets) are usually version skew between the installed
  copy and the checksum release; a lone extra PHP file, an `.htaccess` or a
  modified entry file is suspect until compared to the official zip.
  Replace compromised packages from trusted releases after a staging/backup
  check; preserve legitimate customizations. Verify premium plugins against the
  licensed vendor distribution, not an unofficial download. List unexpected
  theme directories too: fake themes (random slug, ~40-byte `style.css`, a
  `screenshot.png` and a PHP shell) are a recurring persistence method.
- Core-extras diff: compare every file outside `wp-content` against the official
  release zip for the installed version and quarantine anything not in the zip
  (other than `wp-config.php`/`wp-config-docker.php`). Core checksums only prove
  that known files are unmodified; they never report added files, and most
  droppers on this fleet were additions inside core directories.
- Account audit through direct DB queries: every administrator/editor, their
  registration dates and emails, `*_capabilities` rows, application passwords
  and sessions. Unknown administrators are locked out (role removed with prior
  capabilities saved in usermeta, password randomized, sessions and app
  passwords revoked) and listed for the owner; do not delete them.
- ClamAV/LMD with current definitions and explicit exit-code handling. Record
  engine/version, definition age, start/end time, scanned files and errors.
  Missing engines, definitions older than 48 hours, scan limits, timeouts or
  unreadable files block closure. The daily host job
  (`--antivirus --av-jobs 3 --av-site-timeout 10800`, 4-hour unit bound) runs
  one bounded `clamscan` per site volume in parallel, including orphans, so one
  large site cannot starve the others; a per-site timeout makes the run
  INCOMPLETE. It scans raw files with archive expansion disabled and symlink
  following off; archives require a separately bounded offline expanded scan.
  Never quarantine an archive solely for an engine limit warning.
  The legacy authenticated sender bounds engine execution to 30 minutes,
  version lookup to 30 seconds and report delivery to 60 seconds; deadline
  failures are failures, not completed scans.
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
python3 -m unittest discover -s scripts/host -p test_wordpress_security_notify.py -v
bash -n apps/web/scripts/security/jongo-lmd-scanner.sh
python3 -m unittest discover -s apps/web/scripts/security -p test_jongo_lmd_scanner.py -v
install -d -m 0755 /usr/local/lib/jongo
install -m 0755 scripts/host/wordpress-security-scan.py /usr/local/lib/jongo/
install -m 0755 scripts/host/wordpress-security-notify.py /usr/local/lib/jongo/
install -m 0755 scripts/host/wordpress-package-verify.py /usr/local/lib/jongo/
install -m 0644 scripts/host/jongo-wordpress-upload-security.conf /usr/local/lib/jongo/
install -m 0644 scripts/host/jongo-wordpress-security-scan.service /etc/systemd/system/
install -m 0644 scripts/host/jongo-wordpress-security-scan.timer /etc/systemd/system/
install -m 0644 scripts/host/jongo-wordpress-antivirus-scan.service /etc/systemd/system/
install -m 0644 scripts/host/jongo-wordpress-antivirus-scan.timer /etc/systemd/system/
install -m 0644 scripts/host/jongo-wordpress-security-alert.service /etc/systemd/system/
install -m 0644 scripts/host/jongo-wordpress-security-scan.logrotate /etc/logrotate.d/jongo-wordpress-security-scan
test -e /var/log/jongo-wordpress-security-scan.jsonl || install -m 0600 /dev/null /var/log/jongo-wordpress-security-scan.jsonl
test -e /var/log/jongo-wordpress-antivirus-scan.jsonl || install -m 0600 /dev/null /var/log/jongo-wordpress-antivirus-scan.jsonl
read -r -p "Jongo production service UUID: " JONGO_SERVICE_UUID
[[ "$JONGO_SERVICE_UUID" =~ ^[a-z0-9]{20,40}$ ]] || exit 2
(umask 077; printf 'JONGO_SERVICE_UUID=%s\n' "$JONGO_SERVICE_UUID" > /etc/jongo-wordpress-security.env)
chmod 0600 /etc/jongo-wordpress-security.env
# Install ClamAV/freshclam through the host package manager if missing.
clamscan --version
systemctl enable --now clamav-freshclam.service
systemd-analyze verify /etc/systemd/system/jongo-wordpress-*.service /etc/systemd/system/jongo-wordpress-*.timer
systemctl daemon-reload
systemctl enable --now jongo-wordpress-security-scan.timer jongo-wordpress-antivirus-scan.timer
systemctl start jongo-wordpress-security-scan.service
systemctl start --no-block jongo-wordpress-antivirus-scan.service
systemctl start jongo-wordpress-security-alert.service
systemctl list-timers 'jongo-wordpress-*' --no-pager
journalctl -u jongo-wordpress-security-scan.service -u jongo-wordpress-security-alert.service --no-pager -n 30
# Running-process IOC scan for every container (WordPress, Next.js, anything else).
python3 -m unittest discover -s scripts/host -p test_container_process_ioc_scan.py -v
install -m 0700 scripts/host/container-process-ioc-scan.py /usr/local/lib/jongo/
install -m 0644 scripts/host/jongo-process-ioc-scan.service scripts/host/jongo-process-ioc-scan.timer /etc/systemd/system/
python3 /usr/local/lib/jongo/container-process-ioc-scan.py   # expect "status": "ok" before enabling alerts
systemctl daemon-reload
systemctl enable --now jongo-process-ioc-scan.timer
```

Normalize Windows CRLF to LF when transferring scripts to Linux. Do not truncate
an existing report log when updating an installation. Findings
intentionally make the oneshot service fail, which triggers an `authpriv.alert`
syslog message and the alert unit. JSON reports are root-only and rotated daily.

### How platform admins are alerted

The alert unit runs the
[notification helper](../scripts/host/wordpress-security-notify.py), which
summarises the latest IOC and ClamAV reports as **metadata only** (status, counts,
rule names, site IDs and standard triage next steps; never file contents,
payloads or credentials). It runs
`node` inside the Jongo production container and posts to
[`POST /api/internal/security/admin-alert`](../apps/web/src/app/api/internal/security/admin-alert/route.ts)
on `127.0.0.1` with the container's existing machine token
(`BACKUP_RECONCILE_TOKEN`, local requests only). Jongo then
[notifies every platform admin](../apps/web/src/lib/platform-admin-alerts.ts):
an in-app notification for each one, and the branded Jongo email for each one
who has not turned email notifications off.

If the route is unavailable (not deployed, app down, nothing delivered), the
helper falls back to a plain-text email to the same platform admins, resolved
from the Jongo database and sent through the existing SMTP2GO configuration. If
both paths fail, it exits 2 and the syslog alert is the only signal. The host
environment file stores only the validated service UUID, not tokens or mail
credentials.

For a one-off incident summary, write the alert as JSON (`subject`, `message` in
Jongo rich text, optional `tone`, `badgeLabel`, `rows`, `callout`,
`actionLinkLabel`, `actionLinkUrl` (https only)) and send it with
`wordpress-security-notify.py --service-uuid "$JONGO_SERVICE_UUID" --payload-file summary.json`.
Use `--dry-run` to print the payload first. Every incident must end with such a
summary covering what was done, current status and numbered next steps for the
reviewer. Unlike scheduled scan alerts it is narrative, but the same exclusions
apply: no file contents, payloads, credentials or customer content. Commit the
sent payload next to the incident record (example:
[Fuscarino summary](incidents/fuscarino-2026-12-11-admin-summary.json)).

### Follow-up tasks in Bonsai

Every numbered next step in the summary also becomes a task in the Bonsai
[Manifest FTS DevOps](https://app.hellobonsai.com/projects/97e959f5e814563)
project (id `1568051`), so it is tracked to completion rather than left in an
email.

- **Assignment:** rotating secrets (API keys, tokens, salts, DB and hosting
  credentials) goes to Kevin (`devkev@manifestfts.com`). Everything else goes
  to Arun (`arun`), including WordPress user password resets and session
  revocation.
- **Format:** write the tasks as JSON (`project_id`, `tasks[]` with `title`,
  `assignee`, `priority`, `due_date`, HTML `description`). `assignee` is an
  exact email or a name/email fragment that matches exactly one active Bonsai
  member. Member ids are visible only through the API, which the script queries.
- **Running it:** the API key lives in the Coolify env var `BONSAI_API_KEY` of
  app 60. Read it from that running container so it is never written to disk:

  ```bash
  BONSAI_API_KEY=$(docker exec <app-60-container> printenv BONSAI_API_KEY) \
    python3 /usr/local/lib/jongo/bonsai-create-tasks.py --tasks-file tasks.json --dry-run
  ```

  Drop `--dry-run` to create the tasks. Titles that already exist in the
  project are skipped, so re-running is safe. Use the public API base
  `https://app.hellobonsai.com/public-api/v1`; that app's `BONSAI_API_BASE`
  points at the legacy `/api/v1`, which does not serve these endpoints.
- **Record:** commit the task file next to the incident record (example:
  [2026-12-13 tasks](incidents/2026-12-13-bonsai-tasks.json)).

**Provider acceptance is not mailbox receipt.** Confirm the in-app notification
appears for the reviewer. Until receipt is verified, the on-call must inspect the
report at least daily and after every run with nonzero status. Escalate confirmed
backdoors immediately; triage other findings within one business day.

The existing `SecuritySchedulerWorker` is a placeholder and is not the scheduler
for this policy. The development-branch ClamAV report sender and internal API now
reject incomplete scans, absent HMAC secrets, malformed reports, expired/future
timestamps and oversized streamed bodies; failed scans escalate even without
findings. These application changes require review and deployment before relying
on the live API. The host jobs operate independently of that API.

## Container compromise (any app runtime)

WordPress is not the only entry point. On 2026-12-13 a Next.js app
(millenionfitness.com) was running a cryptominer after remote code execution
through the React Server Components flaw (CVE-2025-55182). See the
[incident record](incidents/millenion-2026-12-13.md).

**Detection.** The
[process IOC scanner](../scripts/host/container-process-ioc-scan.py) runs every
15 minutes (`jongo-process-ioc-scan.timer`) and checks every process on the host
against these rules, mapping each one to its container:

| Rule | Meaning |
|---|---|
| `memfd_exe` | Running from an in-memory file (`/memfd:`), a fileless dropper |
| `tmp_exe` | Binary running from `/tmp`, `/var/tmp`, `/dev/shm` or `/run/shm` |
| `hidden_system_dir` | Binary in a hidden directory under a system path (for example `/var/lib/.kworkerd`) |
| `kthread_masquerade` | Userland process named like a kernel thread (`[kworker/...]`) |
| `miner_name` | Known miner or dropper names (xmrig, kinsing, kdevtmpfsi, `stratum+` pools and similar) |
| `tor_in_container` | tor running inside an app container |

Findings go to the JSONL log `/var/log/jongo-process-ioc-scan.jsonl` (exit 3).
They alert platform admins once per container and rule set through the same
Jongo admin-alert route. Also watch for sustained CPU near 100% in one app
container (`docker stats --no-stream`); that is how this incident was found.

**Response.**

1. **Preserve evidence** under `/root/security-incidents/<site>-<date>/`, before
   killing anything:
   - copy `/proc/<pid>/exe` for each malicious pid and hash it;
   - save `cmdline`;
   - record network peers with `nsenter -t <pid> -n ss -tnp`;
   - capture `docker diff` and a tarball of the dropped files.

   Keep malware samples on the server; workstation antivirus quarantines them.
2. **Contain:**
   - kill the watchdog or persistence process first, then the payloads;
   - remove the dropped files, cron/systemd/profile hooks and sudoers entries;
   - block the C2 and pool IPs in `iptables -I DOCKER-USER -d <ip> -j DROP`.
3. **Check the host:**
   - confirm the container was not privileged and had no Docker socket or host
     bind mounts (`docker inspect`);
   - scan host processes and persistence.

   Escalate if the host is affected.
4. **Find the entry point.** Check the framework version against advisories.
   Next.js 15.x/16.x before the React2Shell fixes (15.0.5, 15.1.9, 15.2.6,
   15.3.6, 15.4.8, 15.5.7, 16.0.7) is remotely exploitable. Use the newest patch
   of the same minor, which also includes the follow-up DoS and source-exposure
   fixes.
5. **Patch and redeploy** from git through Coolify, so the container filesystem
   is rebuilt. Then rerun the process scan and confirm the container is clean.
6. **Rotate every secret** in that container's environment, including Stripe,
   SMTP and email-marketing API keys. Treat them as exposed.
7. **Sweep the fleet.** Run the process scan on both hosts and check every app
   with the same framework for the vulnerable version.
8. **Send the incident summary** through the admin-alert flow (see above) and
   commit the incident record.

## Preventing recurrence and closure

- Deny executable files in uploads at Apache configuration level, mounted
  read-only per site and persisted in Coolify compose configuration. Test nested
  uploads and normal images. Use the
  [authoritative template](../scripts/host/jongo-wordpress-upload-security.conf):
  server-level path denial plus non-overridable PHP engine disabling. FilesMatch
  alone can be bypassed by child `.htaccess`. Test nested PHP denial even with
  child authorization overrides, a disguised JPG with a forced PHP handler and
  attempted engine re-enable, and ordinary static content.
  The current host shares `/data/coolify/shared/apache/zz-large-upload.conf`,
  read-only at `/etc/apache2/conf-enabled/zz-large-upload.conf` in all 16 sites.
  Preserve existing upload limits and modify the host file in place so existing
  bind-mounted inodes remain valid; validate Apache configuration before reload.
  A writable upload `.htaccess` alone is insufficient.
  The same applies to `wp-content/cache/`: the
  [cache execution deny](../scripts/host/jongo-wordpress-cache-security.conf)
  is appended to the shared configuration (2026-12-21, after WP Rocket's
  lazy-background-CSS saved attacker PHP there on waterfallkeepersofnc.org).
  Probe a PHP file under the cache (expect 403, no execution) after any change.
  For this open incident, the
  [fleet XML-RPC deny rule](../scripts/host/jongo-wordpress-xmlrpc-block.conf)
  is appended to that read-only shared configuration (it superseded the initial
  Fuscarino-only guard). XML-RPC is **denied on every site by default**: it was
  the observed brute-force/spam-publishing route and no fleet site uses Jetpack
  or the mobile app. An exemption needs a named integration, reviewer approval,
  a host-scoped `<If>` wrapper (see the template) and an entry in this policy.
  Preserve the block when updating the shared upload template; validate Apache
  config and probe `/xmlrpc.php` and `/index.php/xmlrpc.php` (expect 403) plus a
  normal page (expect 200) after any change. No exemptions are currently approved.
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
initial response, approved fleet remediation and remaining closure gates.
