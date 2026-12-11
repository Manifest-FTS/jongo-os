# Fuscarino WordPress incident - 2026-12-11

Status: **urgent containment and approved fleet remediation completed;
incident remains open pending clearance gates**.
Review owner: **arunj@manifestfts.com**.
Follow the [WordPress security policy](../wordpress-security-policy.md).

## Scope and evidence

- Public site: `fuscarino.com`; WordPress fallback/canonical setting observed:
  `fuscarino.manifest-fts.com`. Domain settings were not changed.
- Client-app host: `5.78.216.68`; affected service UUID:
  `a11fc6a0lsu1xsm9fm2swz5u`.
- Passwordless SSH also confirmed the control-plane host `5.78.204.111`;
  no running WordPress containers were observed there. This was an inventory
  check, not a control-plane malware clearance.
- Restricted evidence: `/root/wordpress-incidents/fuscarino-20261211` on the
  client-app host. Contains the pre-change site archive, database export,
  SHA-256 manifest, original post IDs/statuses, quarantined files, file repair
  hashes, public response and before/after fleet reports. Do not copy into Git.

## Initial Fuscarino findings and containment

1. There were 514 published posts, including 513 injected/spam-cohort posts with
   IDs >=147. Recent entries were multilingual gambling promotions; the cohort
   also contained unrelated generic filler. The older published post ID 49 was
   preserved, along with pages, media, revisions, existing drafts and custom
   post types. The 513 suspect posts were moved to drafts, not deleted, with
   original status/ID evidence retained for reviewer decisions.
2. Active `wp-compat` created and concealed an administrator backdoor.
   `dulaflal-sidebar-kit-q8cm` exposed a content-publishing implementation.
   Both were removed from active plugin configuration and quarantined outside
   the webroot; their original code is restricted evidence.
3. The same hidden-administrator injection was prepended to four legitimate
   files: active Ignis theme `functions.php`, SiteOrigin Panels
   `inc/functions.php`, and Redirection `actions/error.php` and
   `database/schema/latest.php`. Only the verified injected prefix was removed.
   All four repaired files passed PHP syntax checks.
4. Additional cookie/XOR loaders were found in uploads, active and inactive
   themes and inactive plugin directories. Confirmed loaders and the
   `hellodab`/`herrodab` remote installers were moved outside the webroot.
   The second file-remediation pass recorded 24 repairs/quarantines.
5. The backdoor account's capabilities were removed and its password randomized.
   All WordPress sessions were invalidated again after removing the injected
   copies; the backdoor tracking option was removed. The account itself remains
   for evidence and should be reviewed, not treated as an authorized user.
6. A root-owned upload `.htaccess` denies PHP/PHTML/PHAR-style executable
   requests. Both root and nested upload probes returned HTTP 403. This is
   interim containment, not the required read-only Apache-level configuration:
   a compromised writer may still replace it through a writable parent.

## Initial verification

- Ordinary public homepage, legitimate page ID 38 and RSS feed returned HTTP 200.
- The cache-busted public homepage contained zero matches for the observed
  gambling signatures after containment. Database counts were 1 published post,
  518 drafts and 2 trashed posts.
- Official WordPress checksums for installed version `7.0.9`, locale `en_US`,
  returned no core mismatches. This did not verify premium/custom packages or
  prove there are no extra malicious files.
- After file remediation, the IOC scanner examined 5,023 Fuscarino files and
  returned zero known indicators and zero read errors.
- Five focused scanner tests passed on the Linux host, covering detections,
  benign PHP, incomplete scans, symlink handling and review exit status.
- Hourly systemd timer installed and enabled; a real service run scanned all
  16 running WordPress containers and intentionally returned a failed service
  status because other sites require review. The local alert unit completed
  successfully. Root-only JSON reports and logrotate configuration were verified.
- A one-time sanitized incident/review notification to `arunj@manifestfts.com`
  was accepted by the existing SMTP2GO provider. Mailbox receipt was not verified;
  recurring email delivery is **not** configured by the timer.

## Initial fleet review queue (historical)

The post-remediation fleet scan reported **257 indicators on 10 other containers**,
with no scan read errors. Counts are findings, not unique files, and executable
uploads can require false-positive review. At this initial checkpoint no other
client sites had been mutated. The approved follow-up below supersedes this queue.

| Service UUID | IOC/review findings |
|---|---:|
| zibtt3q56f98xpzx5ly0gz16 | 20 |
| w59vqzik68ytf7u4jwh6qxis | 1 |
| txgklff56ctvw936jrrnpbdf | 50 |
| oqcc7xm49tb98otptx9ymtx7 | 74 |
| k3hnlruhs88oa76qpcdinljc | 11 |
| jifhdtl8bxcpapm3mocuyh34 | 4 |
| anzdivkh2oghvktzvtfwk11r | 4 |
| h13wk2owfnkrfy0of6y6z1xl | 31 |
| 5eab6r1b19p7bvapkfehif2d | 31 |
| iodhibjd37x9rox2phx54g9f | 31 |

Resolve UUIDs through the hosting inventory before touching client data.
Prioritize confirmed administrator backdoors and remotely callable loaders over
heuristic executable-upload findings. Correlate hashes and logs before concluding
that malware spread between sites rather than arriving through shared imports.

## Approved expanded fleet response

The user selected **Fix all issues** after reviewing confirmed critical findings.
This authorized remediation of confirmed fleet malware, not deletion of every
heuristic match. Evidence and per-site backups are restricted to
`/root/wordpress-incidents/fleet-20261211` on the client-app host.

- Verified backups were taken for the additional affected sites. Live archives
  that changed during capture were rejected; stable snapshots briefly paused
  only the affected container, with guaranteed unpause cleanup. The largest
  pause was 44 seconds; others were 2-10 seconds.
- Restored 27 corrupted core files from matching official WordPress releases
  across four containers without upgrading WordPress. Recorded 122 initial
  quarantine actions across nine affected containers, including inactive
  infected packages, loaders and PHP payloads disguised as media.
- A recheck found three root indexes rewritten on `edlah1gjfyksurewasoih7xz`,
  `yewe3w108jsomt4qllfmewgv` and `txgklff56ctvw936jrrnpbdf` despite no findings
  from the earlier IOC rules. Preserved the rewritten files, stopped their PHP
  containers, restored verified indexes while stopped and started fresh workers.
  Repeated requests returned HTTP 200 without immediate index rewrites.
  A graceful Apache reload alone was not accepted as process/cache clearance;
  the exact persistence mechanism and initial entry point remain unproven.
- Expanded detection caught 353 additional obfuscated remote-code loaders across
  six containers, including deeply nested core directories and PHP masquerading
  as images/media. Static behavior inspection confirmed remote evaluation;
  matching core-file integrity alone does not detect unexpected extra files.
  Preserved and quarantined these files with the affected container stopped,
  then verified readiness after starting fresh workers.
- The suspicious `file-manager-advanced/maintanance.php` was absent from the
  exact official installed `5.4.14` release. Package comparison and static
  inspection also confirmed six unauthorized standalone upload/write/delete
  webshells lacking WordPress authorization guards. All seven extra endpoints
  were quarantined; the first is included in the 353-file pass.
- The later pass identified one additional affected site,
  `n4g9pgcijecoipph8kwr5yts`; its complete volume and transactional database
  backup were verified before remediation. Authentication keys/salts were
  rotated and WordPress session records invalidated on **ten affected sites**.
  Legitimate administrator/DB/application passwords were not globally reset.
- All **16 sites** have persistent `DISALLOW_FILE_EDIT=true` and passed config
  syntax checks. Read-only shared Apache upload enforcement preserves existing
  upload limits and blocks executable paths plus PHP engine activation.
  All 16 passed nested PHP denial (HTTP 403), ordinary static content (HTTP 200)
  and disguised JPG/forced-handler/engine-reenable probes (PHP not executed).
  Temporary probes were removed. Fuscarino's upload `.htaccess` is supplemental.
- ClamAV `1.5.5` was installed; definition set `28208` was current at execution
  and freshclam enabled. The archive-expanded scan exceeded 1,200 seconds and
  reported four archive limits: **INCOMPLETE**, not malware evidence or clearance.
  The first daily raw-file fleet scan also exceeded its 1,800-second bound:
  **INCOMPLETE**, with no completed summary. Further full AV work requires
  bounded per-site/offline scheduling; increasing limits or accepting a partial
  result is not clearance. Timeout handling now retains engine metadata and
  any available partial detections while still failing explicitly.
  A fresh bounded raw-file retry was started after the later malware removals;
  inspect its latest service/report status rather than assuming completion.
- Hourly IOC and daily raw-file AV timers, root-only rotated reports and
  recurring metadata-only reviewer email alerts are installed. SMTP2GO provider
  acceptance was verified through the existing Jongo production configuration;
  reviewer mailbox receipt still requires confirmation.
- Development-branch application changes harden the scan-report HMAC, streamed
  2 MiB body limit, payload/date/count validation and five-minute timestamp TTL.
  Missing secrets fail closed; incomplete scans notify even with no findings.
  The legacy sender reports engine/definition/delivery failures explicitly.
  These application changes are **not deployed to the live main application**.

## Renewed publishing containment

The final public check found a newly created gambling post, ID **1487**, dated
17:07:54 UTC, after file cleanup. Direct database/origin checks proved it was not
stale CDN content. It was absent from the original backup; there were no scheduled
posts, and author 1 had no session or application-password records. Request logs
show repeated XML-RPC POSTs around the publishing window, but request bodies were
not captured and the exact publishing call/credential theft is not proven.

- Took a new transactional database backup and moved post 1487 to draft.
  Final intended public post count is one, preserving original post ID 49.
- Precautionarily randomized author 1's password using the current WordPress
  password-hash format and revoked its session/application-password records.
  No password was printed or committed. **The owner needs coordinated secure
  administrator access reissue**; this is an intentional login-impacting change,
  not a global reset of legitimate accounts.
- Appended a temporary Fuscarino-only XML-RPC block to the existing read-only
  shared Apache configuration. Primary and fallback direct/index-path XML-RPC
  probes returned HTTP 403; all 16 Apache configurations passed validation.
  Other sites' XML-RPC behavior is not intentionally changed.
- Ordinary homepage and legitimate page remained HTTP 200 with no observed
  gambling matches on the homepage. Check the site's actual feed URL rather
  than assuming `/feed/`; this deployment uses index-based permalinks.
- Keep the XML-RPC block until the reviewer validates publishing access and any
  legitimate backup/Jetpack/XML-RPC integrations. File IOC absence alone was
  demonstrably insufficient to detect this renewed content attack.

## Latest verification and evidence

- Final official core recheck: **54,619 runtime core files**, all 16 containers,
  zero missing files and zero mismatches. Content packages and the 16 sample
  configuration files are excluded from this count.
- Final IOC evidence: `ioc-final.json`, **NO_INDICATORS**, 227,752 files on all
  16 sites with no reported read errors. Interpret scope and errors,
  not just the finding count. Earlier zero-IOC output missed obfuscated files and
  must not be presented as fleet clearance.
- Focused application regression: **26 tests passed**, including existing Stripe
  webhook authentication tests; web TypeScript check passed. **20 host tests
  passed**. Host scanner, notifier and legacy sender tests cover incomplete scans, limits, stale
  definitions, escaped paths, delivery failures and malicious disguised files.
- Evidence includes core before/after/final comparisons, official releases,
  `obfuscated-remediation.json`, `standalone-webshell-remediation.json`,
  process-reset records, salt/session records, package comparison and backups.

## Required follow-up before closure

- Review drafts and permanently remove only approved spam; check removed URLs,
  caches, search index pollution and client-visible behavior.
- Reissue author 1's administrator access securely, verify client integrations
  and retain the XML-RPC restriction until approved recovery. Recheck published
  and scheduled content as well as files throughout the recurrence window.
- Trusted package verification/replacement, unused-plugin review (including
  WP File Manager and the previously disabled LayerSlider), DB options/cron/
  MU-plugin/drop-in review and recent publishing/access-log correlation.
- Complete raw-file and offline archive-expanded AV scans with current
  definitions, resolving all unreadable files/limits/timeouts. Current AV
  attempts are incomplete. Determine the entry point; it has **not** been established.
- Coordinate administrator passwords/application passwords, salts, DB and
  exposed hosting/API/SSH credentials with their owners. Application-password
  records remain for coordinated review: two on `zibtt3q56f98xpzx5ly0gz16`,
  one on `m7qt76qb6d34oenuxota22gd`, zero on the other eight affected sites.
- Preserve read-only upload enforcement in managed compose updates and retest
  after redeployments. Keep legitimate static content working.
- Confirm reviewer mailbox receipt/on-call forwarding, inventory stopped sites
  and inspect the host/control plane if evidence
  indicates broader compromise.
- Recheck after 24 hours and 72 hours. Do not declare the site or fleet clean
  solely from IOC absence or the current matching official core files.
