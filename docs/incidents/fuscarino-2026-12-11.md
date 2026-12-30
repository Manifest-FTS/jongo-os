# Fuscarino WordPress incident - 2026-12-11

Status: **open: NOT closable**. The 72h recheck (2026-12-21) found a new live
backdoor on waterfallkeepersofnc.org, planted 2026-12-20 through an
unauthenticated WP Rocket path. It was re-exploited the same way on
2026-12-23, when a web-root shell ran a command. Both are contained, and the
exploited WP Rocket features are now off (see below). The 24h/72h recheck
clock restarts at 2026-12-24 03:00 UTC.
Reviewers: **Jongo platform admins** (named reviewer: Arun), alerted through
Jongo's in-app and branded email admin notifications.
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
- A one-time sanitized incident/review notification was sent directly through
  SMTP2GO to a hardcoded reviewer address (historical; superseded by the
  platform-admin alert flow below).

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
  recurring metadata-only alerts to **all Jongo platform admins** are installed
  (see the policy's "How platform admins are alerted"). Until this branch is
  deployed, alerts use the host fallback (plain-text email to the platform
  admins resolved from the Jongo database).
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
  shared Apache configuration (later replaced by the fleet-wide deny rule). Primary and fallback direct/index-path XML-RPC
  probes returned HTTP 403; all 16 Apache configurations passed validation.
  Other sites' XML-RPC behavior is not intentionally changed.
- Ordinary homepage and legitimate page remained HTTP 200 with no observed
  gambling matches on the homepage. Check the site's actual feed URL rather
  than assuming `/feed/`; this deployment uses index-based permalinks.
- Keep the XML-RPC block until the reviewer validates publishing access and any
  legitimate backup/Jetpack/XML-RPC integrations. File IOC absence alone was
  demonstrably insufficient to detect this renewed content attack.

## Residual malware sweep (diff-based)

Signature scans returned zero findings while sites were still infected, so the
fleet was re-examined structurally: core-extras diff against each installed
release zip, nested duplicate-directory hunt, `.htaccess` audit, plugin checksum
verification, theme inventory and direct DB account audit. Triage printed only
paths, hashes and token names on the server.

- **Fuscarino dropper quarantine:** dropper themes/plugins and the inactive
  `internal-links` plugin. Cookie loaders `53ad5d3163.php`/`ab61963745.php`
  (written **2026-03-14/15**) were hidden in a `themes/__MACOSX` junk tree, so
  compromise predates the December spam; the whole tree was quarantined.
  Entry point remains unproven; XML-RPC credential abuse is the strongest lead.
- **Nested droppers and lock files:** 395 obfuscated `X/X/cache.php`/`index.php`
  droppers (yewe3w 216, txgklf 103, edlah1 76) and ~10.7k planted lock
  `.htaccess` files, plus **root** lock `.htaccess` files on edlah1, yewe3w,
  txgklf and m7qt76 that whitelisted attacker filenames. Root files were replaced
  with the standard WordPress rewrite block.
- **WDG self-replicating family (txgklf / waterfallkeepersofnc.org):**
  MU-plugin `wdg-9e7e3c8d.php`, active plugin `wdg-e7c46b04`, webshell plugin
  `starter-checker-sys41` and a block injected into the active theme's
  `functions.php`. The block and a stray `?>` (which printed on every page) were
  removed; the file passes `php -l`.
- **m7qt76 (aptennis.org):** eval stubs with faked mtimes, uploader shells,
  `ALFA_DATA`, fake plugins `wpcdkqyn`/`wprcoicu`, fake themes
  `wpinbkts`/`wpwqlinx`, shells in `twentynineteen/images` and Avada assets, a
  planted `themes/index.php`, and malicious extras in Give/Event Tickets. Six
  rogue administrators (IDs 21-26: `wphelp`, `Admin`, `WhoAdminKnows`,
  `lumodebb`, `ulpufbae`, `wp_support_x7`) were locked out; prior capabilities
  are saved in usermeta `jongo_incident_20261211_prior_caps`. At 18:10 UTC a
  same-version core reinstall ran; all 4,127 core files match 7.2 checksums.
- **n4g9pg (testing.stage):** core extras, `wp-includes/ad269a17/` and fake
  theme `flavor_3573eeae`. **yewe3w/edlah1:** fake plugin `7VKX5Y`,
  `themes/themes`. **w59vqz (teach.lgbt):** `file-manager-advanced/index.php`
  was an uploader shell; restored from official 5.4.14.
- Official copies restored for Akismet entry/view files and `.htaccess` files,
  admin-menu-editor `.htaccess`; originals kept under `replaced/`.
- DB: Fuscarino `active_plugins` no longer lists missing LayerSlider or
  WP File Manager; a duplicate capability row for user 3 was removed. txgklf no
  longer activates `wdg-e7c46b04`. No other rogue administrators fleet-wide;
  existing application passwords belong to staff. Test sites yewe3w, edlah1 and
  n4g9pg are administered by a gmail account "yun" (left unchanged; confirm).
- Shared Apache now denies XML-RPC on **all sites** (see policy); the
  Fuscarino-only guard was retired.
- Quarantine manifests (root-only, SHA-256 per file):
  `fleet-20261211/residual-20261211T175637Z/manifest.json` (10,997 entries,
  12,123 files, `db-actions.jsonl`) and
  `fleet-20261211/residual2-20261211T180659Z/manifest.json` (976 files).
  Nothing was deleted except one empty attacker directory (`qqc47b42`).

## Latest verification and evidence

- 2026-12-11 ~18:15 UTC: updated IOC scanner (new families above, 17 host
  tests passing) deployed; fleet scan **0 findings, 217,426 files, 0 errors**.
- Full parallel ClamAV raw-file run (definitions 28208): **NO_INDICATORS**,
  375,091 files, 2,027 s, no errors, completed 18:11 UTC. Archives not expanded.
- Core-extras diff: only `wp-config-docker.php` (benign template) remains, plus
  w59vqz's `.tmb/` (empty elFinder thumbnails).
- 2026-12-11 ~18:30 UTC: orphan volume `dohwcj` hash-compared against the
  checksum-verified official WordPress 7.1 package: **3,338 core files match,
  none missing, no extras**, no PHP in uploads.
- Inactive WP File Manager 8.0.6 on fuscarino.com (directly web-reachable)
  quarantined with a 916-file manifest to
  `residual2-20261211T180659Z/a11fc6-inactive-wp-file-manager/` (restore
  command in its README); its endpoint now returns 404, the site returns 200.
- Fleet IOC rescan after these changes: **NO_INDICATORS, 217,211 files, 0
  errors**. Host scan/notifier tests: 22 passed.
- Branded incident summary (what was done + next steps for Arun) sent through
  Jongo to both platform admins: 2 in-app notifications created, 2 branded
  emails accepted by SMTP2GO. The delivered text (read back from Jongo's
  notification records) is kept in
  [fuscarino-2026-12-11-admin-summary.json](fuscarino-2026-12-11-admin-summary.json).
  Correction: it says IOC scans run daily; they run hourly (ClamAV is daily).
- Plugin checksum verification: remaining differences are version skew
  (ACF Updater, AI1WM `storage/index.php`, Akismet abilities, Forminator addons,
  Redirection `api/`, Yoast `src/`, Events Calendar/Event Tickets Harbor).
- Zero lock `.htaccess` files remain. All checked homepages and `wp-login.php`
  return HTTP 200; waterfallkeepersofnc.org no longer emits `?>`; fuscarino.com
  has one published post (ID 49) and no spam on the homepage.

## Owner access reissue (2026-12-16)

Approved by Arun: reissue all six aptennis administrators plus Fuscarino
author 1, end their sessions, and deliver access by WordPress reset email.
At ~15:58 UTC, for each account below, the password was set to a random
40-character value that was never printed or stored, and every WordPress session
token was destroyed (verified afterwards: **0 sessions** on all seven).
Application passwords were not touched; devkev's single aptennis application
password is still under coordinated review. Action logs (no secrets) are root-only:
`fuscarino-20261211/access-reissue-20261216.json` and
`fleet-20261211/aptennis-access-reissue-20261216.json`.

| Site | Accounts | Reset email |
|---|---|---|
| fuscarino.com (`a11fc6`) | `cfuscarino` (ID 1) | **Not sent**: the site has no mail transport (no SMTP plugin, no sendmail), and its `home` is still the `fuscarino.manifest-fts.com` fallback |
| aptennis.org (`m7qt76`) | `kevinw` 1, `aaronw` 3, `fuscarino` 4, `superdistros` 5, `devkev@manifestfts.com` 6, `danielperes` 12 | **Not delivered**: the site sends through the WP SendGrid Mailer plugin, whose API key returns HTTP 401 from SendGrid |

Because mail does not work on either site, "Lost your password" will not work
either. **All seven accounts are locked out until access is handed over another
way** (for example a working mail key on aptennis, or reset links sent through
Jongo's own email). The unused reset keys WordPress generated expire after 24 hours.

Observations made while listing aptennis users (not acted on):

- `Admin` (ID 22) shows a 2022 registration date but has a higher ID than
  `wphelp` (ID 21, registered 2026-08-31). WordPress IDs are sequential, so that
  date was almost certainly forged. Treat `Admin` as rogue, not as a 2022 owner.
- Probe-style GiveWP donor accounts were registered 2026-08-30/31, just before
  the first rogue admin: `pwn_ffc9a452`, `pocvisddb6jt43w` (`poc.local`),
  `Nx_65kke44p`, and four `a17881…`/`a1788…` accounts with `example.com`
  addresses. This points to a GiveWP-path entry on aptennis and should be
  checked against the installed Give version.

## waterfallkeepersofnc.org: which container, and WP Rocket history (2026-12-16)

**Container correction.** The live site `waterfallkeepersofnc.org` is served by
`oqcc7xm49tb98otptx9ymtx7`. `txgklff56ctvw936jrrnpbdf` is a staging copy, served
only at `wordpress-txgklff56ctvw936jrrnpbdf.manifest-fts.com`. Its `home` option
still says waterfallkeepersofnc.org, which is why earlier notes labelled it as
the live site. The WDG family above was found on the staging copy. Both
containers carry the same premium plugins and both need the vendor reinstall.

**Why WP Rocket was off from 2026-09-05 (most likely; not proven).**

- 2026-09-04 12:02 UTC: WPMU DEV Hub auto-updated WordPress core to 7.1 (Defender
  audit log, IP 18.204.159.253).
- 2026-09-05: the audit log records 1 event all day (59-561 a day before and
  after), which fits a site that was failing to load WordPress.
- 2026-09-05 13:19-15:58 UTC: two root SSH sessions on the client-app host from
  the control-plane host `5.78.204.111` (`last`).
- The same day, the WP Rocket 3.21.3 and Gutenberg 23.1.1 plugin folders were
  renamed to `wp-rocket.disabled-20260905` and `gutenberg.disabled-20260905`.
  The 2026-12-11 inventory (`tooling-20261211/pv.json`) shows both names.
  WordPress then dropped both plugins from `active_plugins` because their files
  had gone. That is why no deactivation was logged: it happened outside
  WordPress, not through wp-admin, Jongo (no `AuditLog` rows that week) or Hub.
- On 2026-12-13 the WP Rocket folder was renamed back and the plugin was
  activated at 18:11:46 UTC ("Guest", 127.0.0.1: a CLI run, not a user).
  Gutenberg is still disabled.

Conclusion: someone with root access turned both plugins off by renaming them
while troubleshooting the site after the WordPress 7.1 auto-update. No PHP error
log was kept, so the exact error and person are not recorded. Ask whoever had
control-plane access on 2026-09-05. Nothing points to the attacker: the
sessions came from the control-plane host, and the `.disabled-…` suffix matches
how staff turned off other plugins (for example
`constant-contact-forms.disabled-1779831678`). This does not show the WP Rocket
code is clean; the vendor reinstall below is what settles that.

## Premium plugin vendor reinstall, waterfall (2026-12-16)

Approved by Arun: latest vendor releases, staging first, then live; quarantine
the unofficial migration fork. Evidence is root-only under
`/root/wordpress-incidents/vendor-reinstall-20261216/`: `packages/` (zips +
`SHA256SUMS`), per-container `plugins-before.tgz`, `database-before.sql`,
`replaced/` (old plugin folders) and `ioc-after.json`. The files that held the
licence-bearing download links were shredded after use.

**Fetched and replaced on both containers** (staging 16:47 UTC, live 16:50 UTC):

| Plugin | Live before | Installed | Source |
|---|---|---|---|
| WP Rocket | 3.21.3 | 3.24 | api.wp-rocket.me (site licence) |
| Elementor Pro | 4.0.3 | 4.4.3 | Elementor (site licence) |
| Elementor (needed by Pro 4.4.3) | 4.0.8 | 4.4.3 | downloads.wordpress.org |
| WP Defender (Pro) | 6.0.0 | 6.5.0 | wpmudev.com (site API key) |
| Smush Pro | 4.4.1 | 4.4.1 | wpmudev.com |
| SmartCrawl Pro | 3.17.3 | 3.17.3 | wpmudev.com |
| WPMU DEV Dashboard | 5.0.4 | 5.0.4 | wpmudev.com |

- Every zip passed integrity checks, had a single correctly named top folder, no
  unsafe paths and the expected version header. The IOC scanner returned
  NO_INDICATORS and ClamAV (definitions 28213) found nothing on the extracted files.
- Swaps were folder renames on the same filesystem, so each was instant. Old
  folders were moved to `replaced/`, not deleted.
- WP Rocket's upgrade routine was run (settings now 3.24) and its page cache was
  purged on live. `advanced-cache.php` was regenerated by 3.24 on both
  containers. Live origin TTFB is 2-6 ms again (cache hits).
- One PHP fatal on each container in the second after the swap (stale OPcache:
  `revalidate_freq` is 60 s). Live was cleared by a graceful Apache reload; no
  fatals since. All tested pages returned 200 internally and through
  Cloudflare. The IOC scan of both full webroots afterwards was NO_INDICATORS.
- Quarantined the inactive unofficial `All-In-One-WP-Migration-With-Import-master`
  fork from live to `oqcc7xm49tb98otptx9ymtx7/quarantine/`. Staging still has a copy.

**Nulled (pirated) premium plugins found.** These are not vendor builds and have
no real licence, so a vendor download is impossible without buying one:

- **Essential Addons for Elementor Pro 6.8.0**: the main file hardcodes a public
  "GPL" licence key and forces status `valid`; licence checks and notices are
  patched out ("GPL bypass" comments in `essential_adons_elementor.php`,
  `License/Manager.php`, `License/CronChecker.php`).
- **Smart Slider 3 Pro 3.5.1.36**: `ModelLicense.php` is patched to always report
  an active licence ("License bypass"). Its updater also crashes with a TypeError
  on every update check because the vendor rejects the request.

Both still run on staging and live. Nulled packages are a common malware
carrier, so treat them as untrusted until replaced or removed.

**Not reinstalled (no usable licence):** Toolset Types, Blocks, Forms (CRED)
and Maps. The Toolset subscription stored on the site expired on 2025-06-23.
WP Go Maps Pro and ACF Theme Code Pro have no licence on the site. No other
fleet site holds these licences. I found no tampering markers in them, but
that does not verify them.

**Entry point on staging.** "NX System Diagnostics" (2.1.0) is the WDG malware
plugin `wdg-e7c46b04`. The Defender audit log shows the `danielperes`
administrator signing in to staging through **WPMU DEV Hub SSO** at 2026-09-29
19:02:18 UTC (Cloudflare IP 188.114.102.174). Within 37 s that session uploaded and
installed `starter-checker-sys41` (webshell) and `wdg-e7c46b04`, and activated the
latter. Staging `advanced-cache.php` was rewritten 11 s later (now regenerated).
Earlier, on 2026-09-03, `danielperes` was brute-forced on staging. Because the
login was Hub SSO, not a WordPress password, the likely compromise is
**Daniel Peres's WPMU DEV Hub account** (or another Hub team login). On live,
`danielperes` last signed in through Hub SSO on 2026-09-26 (session long expired),
and someone requested a password reset for that account on 2026-10-17.

## aptennis.org: live backdoors found and removed (2026-12-18)

Found during performance work, in files the 2026-12-11 sweeps reported clean.

**What was there**
- `wp-content/plugins/fusion-core/includes/bootstrap.php` (Avada Core 5.4.1):
  an injected block at the top of the file. A POST with
  `curl_multi_select_gj` set called the function named in
  `date_parse_from_format_os` with the arguments in `defined_mp`. That is
  arbitrary PHP function execution, for example `system`.
  - fusion-core is active and this file loads on every request, so the
    backdoor was **live in production**.
- `wp-content/plugins/hello.php` (Hello Dolly 1.7.2): the same shell, keyed on
  `ctype_digit_uk` / `openssl_x509_parse_oa` / `date_parse_ox`.
- `wp-content/timezone_open-eoeckv.php`: a loader that runs
  `wp-content/5253c952.png` as PHP. The `.png` payload was no longer present.
- All three files have mtime/ctime **2026-08-30 17:04:14 UTC**. That is the
  likely compromise date, three months before the Fuscarino incident.

**Containment (2026-12-18 ~02:50 UTC)**
- Originals were copied to
  `/root/wordpress-incidents/aptennis-backdoor-20261218/original/`, with
  `SHA256SUMS.original`.
- The exact injected block was removed from both plugin files, leaving the rest
  of each file unchanged. `php -l` passes.
- The loader was moved to the evidence folder as `.txt`.
- Apache was reloaded gracefully to clear OPcache. The homepage returned 200
  before and after.

**Checks after containment**
- A scan of every Docker volume on the client host for the same pattern (a
  variable assigned from `$_POST`/`$_GET`/`$_REQUEST`/`$_COOKIE`, then called
  as `$fn(...$args)`) found only these two files. No other site has an
  `include` of an image or text file as PHP.
- WordPress core 7.2 matches the official checksums (4127 files). Every
  wordpress.org plugin matches its checksums: akismet, event-tickets, give
  4.16.7.2, wp-sendgrid-mailer.
- No PHP files in uploads. The only mu-plugin is Jongo's `manifest-smtp.php`.
- There are no access log hits for the loader, but container logs only go back
  to 17 Dec, so earlier use can't be ruled out.

**Why the earlier sweeps missed it:** the block uses only `$_POST` and a
variadic call. It has no `eval`, `base64_decode` or long encoded strings, so
signature and IOC scans pass it.
- Two rules were added to `wordpress-security-scan.py`: `request-variadic-call`
  and `media-include-loader`.
- They catch all three evidence files.
- A full `--fleet` run on 2026-12-18 after the cleanup was `NO_INDICATORS`,
  with no false positives.
- The updated scanner is installed in `/usr/local/lib/jongo/`; the old copy is
  `/root/wordpress-security-scan.py.bak-20261218`.

**Still open (aptennis)**
- Avada (`fusion-builder` 3.4.1, `fusion-core` 5.4.1,
  `fusion-white-label-branding`) and `give-recurring` can't be verified
  against official checksums, and Avada is 2021-era with known
  vulnerabilities. Replace them from the vendor (needs the Avada/ThemeFusion
  and GiveWP licences), or retire the site.
- Treat the site as compromised since 2026-08-30:
  - rotate DB credentials and salts;
  - the admin password reset on 2026-12-16 already ended sessions;
  - remove the rogue `Admin` (ID 22);
  - review GiveWP donor and payment settings for tampering.
- The entry point is still not established. GiveWP had object-injection RCE
  bugs in 2024, and GiveWP probe accounts were already seen on this site.

## 24h and 72h rechecks (2026-12-21)

The clock starts at the last remediation, aptennis on 2026-12-18 ~02:50 UTC.
Evidence: `/root/wordpress-incidents/rechecks-20261221/` (root-only).

**+24h checkpoint (2026-12-19), from the scheduled logs** (no separate run was
made at the time; window 2026-12-17 → 2026-12-21):
- Hourly IOC scan: 107 runs, all `NO_INDICATORS`, 17 volumes, 0 errors
  (228,281 → 229,136 files).
- Daily raw-file ClamAV: 12-18, 12-19, 12-20, 12-21 all `NO_INDICATORS`
  (definitions 28214–28217, ~385,000 files, ~30 min each).
- Process IOC scan: 317 runs, all ok.
- **None of these caught the waterfall backdoor planted 12-20 10:32** (see
  below). Clean scheduled scans were not evidence of a clean fleet.

**+72h recheck (2026-12-21 10:30–11:00 UTC)**, `wordpress-incident-recheck.py`
(read-only host-volume and SQL reads; `recheck-72h.json`/`.txt`):
- Core vs official release (SHA-1, every file outside `wp-content`): all 17
  volumes 0 missing, 0 unexpected extras. Mismatches:
  - waterfall staging: `license.txt`, `readme.html` (non-executable, from the
    staging core copy).
  - yewe3w: `wp-admin/includes/update-core.php` is the official **7.2** file.
    A failed auto-update (`auto_core_update_failed`, 7.0.9 → 7.2) left it, plus
    `wp-content/upgrade/wordpress-7.2-new-bundled-*` (4,078 files, all matching
    official 7.2, no extras). Benign; finish or roll back the update.
- MU plugins: all known. `styles.php` (310 B, CSS enqueue only) on teach.lgbt
  and gse.education; Local "live link helper". Benign.
- Upload executables: only plugin deny `.htaccess`, empty `index.php` and the
  99 B WPForms index. Benign.
- Executables changed since 12-18: plugin updates on gimmeepower (wpforms-lite,
  woocommerce, insta-gallery, all verified against wordpress.org), WP Rocket on
  yewe3w, AI1WM `storage/.htaccess` regenerations, the waterfall staging sync,
  **and the fake Cache Enabler on waterfall prod**.
- Accounts: no new privileged users anywhere. teach.lgbt gained 195
  subscribers since 12-18, matching its 40–100/day pattern since August
  (`users_can_register=0`, so a plugin registers them). Admin ID 1710 on
  teach.lgbt has a `0000-00-00` registration date. sohps user 2 has duplicate
  identical capability rows (already in the 12-11 backup).
- Application passwords: none new; latest use 2026-11-04.
- Content: no posts after the cleanup carry spam tokens (only substring false
  positives like "specialist"); no scheduled posts.
- Public probes: 16 running sites 200 (gse.education 503, maintenance mode),
  0 spam tokens, XML-RPC 403, PHP under uploads 403.
- Package verifier on gimmeepower and waterfall: Forminator 1.53.2 on waterfall
  has 50 modified files plus 10 Pro add-ons (probably the WPMU DEV Pro build;
  compare with the vendor package). **Cache Enabler 1.3.0 is a fake.**

**Archive-expanded ClamAV** (`wordpress-av-archive-scan.py`, offline, all 17
volumes; ClamAV 1.5.5, definitions 28218, 4.3 h old): **NO_INDICATORS**
(2026-12-21 11:15–11:30 UTC, 890 s). 1,780 archives were expanded: 1,732 gzip
(mostly WP Rocket `.html_gzip`), 43 zip, 3 `.wpress` and 2 extension-only.
18,797 member files were scanned, with 0 detections, 0 `Heuristics.Limits`
hits and 0 errors (`av-archive-expanded.json`).
- The first attempt was too slow (one clamscan per file) and was stopped.
- The second attempt was INCOMPLETE: the `.wpress` parser didn't cut header
  fields at the first NUL and didn't recognise AI1WM's end-of-archive block.
  Fixed, then rerun.
- The run started after containment, so the waterfall files were already in
  quarantine. Scanned there separately, ClamAV detects none of them.

## waterfallkeepersofnc.org: WP Rocket beacon to PHP drop to fake plugin (2026-12-20)

Found by the 72h recheck. Evidence and quarantine:
`/root/wordpress-incidents/waterfall-cache-enabler-20261221/` (0700, files
0600). Volume tarballs and DB dumps of prod and staging (taken 10:55 UTC,
before any change), container logs since 12-19, `SHA256SUMS`, and
`quarantine/<uuid>/manifest.json` (site, path, size, SHA-256, action).

**Entry point: unauthenticated, through WP Rocket 3.24.**
1. WP Rocket's performance-hints beacon (an unauthenticated `admin-ajax.php`
   POST) stores "external domains" per URL in
   `wp_wpr_preconnect_external_domains`. WP Rocket prints them as
   `<link ... rel="dns-prefetch">` on that page.
2. The attacker submitted URLs ending in `.php?x=rel=stylesheet`. WP Rocket's
   lazy-load-background-CSS treats any `<link>` containing `rel=stylesheet` as a
   stylesheet. It downloaded the attacker's file and saved it as
   `wp-content/cache/background-css/1/<host>/<name>.php`.
3. Apache executed that file. PHP was only denied under uploads, not cache.

Timeline (UTC):
- 12-19 11:58: first wave from `avenewfinance.com` used `../` traversal
  (`confirm-i18n.php`, `cleanstring-pt.php`, `action-zip.php`,
  `manager-mo.php`). Every request returned 404; nothing landed.
- 12-20 10:31–10:32: enumerated tags and categories by ascending count to find
  uncached pages, then poisoned `/category/faqs` (`genmas.fit/ce-thin.php`).
- 10:32:40: first `ce-thin.php` hit (200). 10:32:41: the fake
  `plugins/cache-enabler` was written, with a forged mtime of 2026-12-12.
- 10:39–10:42: second shell `font-cache-adm1.php` via `/%63ategory/fa%71s` and
  `/category/junior-keepers` (URL encoding sidesteps "already processed").
- 10:42:38: attacker logged in at `wp-login.php` (302), then activated
  `cache-enabler` at 10:42:54. From 10:43 there were repeated
  `POST /wp-json/ce/v1/sync` calls (the command channel).
- 12-21 02:14: WP Rocket preload regenerated the poisoned page and re-fetched
  `ce-thin.php`. The poisoned row would have kept re-dropping it.

Fake plugin (`Cache Enabler` 1.3.0, "Site Tools", example.com URI; the real one
is KeyCDN's): hides itself from the plugin list and exposes a `ce/v1` REST
command channel. It has command execution (eval/assert/shell functions), file
writes, OpenSSL-encrypted transport and beacons to `genmas.fit`. Options
`ce_root`, `ce_allow_users`, `ce_prefs`, `ce_pinged`. SHA-256:
- `cache-enabler.php` 35e064c7…2a2d88 (5,398 B)
- `uninstall.php` 9c2847d6…cd35190 (2,343 B)
- `includes/class-ce-exec.php` dfd1ba51…c1c4585 (28,477 B)
- `includes/class-ce-crypto.php` f7db4e7d…2d89264 (12,199 B)
- `includes/class-ce-transport.php` 07d6c3c0…0900648 (7,646 B)
- `includes/class-ce-stealth.php` 57f67767…008d061 (3,566 B)
- `includes/class-ce-ping.php` 0914a856…86f91 (3,508 B)
- cache drops `ce-thin.php` 292bb2e5…ec7d07 (3,254 B) and
  `font-cache-adm1.php` 0b1ac45d…4723fd (1,056 B)

ClamAV (definitions 28218) detects **none** of these files.

**My error, waterfall staging.** During the performance task on 2026-12-21 I
rsynced prod plugins to staging and activated the plugin set (~09:51 UTC). I
had misread Cache Enabler as harmless, so staging ran the backdoor publicly for
about an hour. No cache drops reached staging, and it has no poisoned beacon
rows.

**Containment (2026-12-21 10:59–11:10 UTC, on-call rule):**
- Both containers were stopped while files were moved. The plugin directory
  (prod and staging) and `cache/background-css/1/genmas.fit/` (prod) were
  quarantined, not deleted. The two cached pages carrying the link
  (`category/faqs`, `bimonthly-waterfall-cleanup`, html and gzip) were also
  quarantined.
- DB: `cache-enabler` removed from `active_plugins`. The 8 poisoned
  preconnect rows (copy in `preconnect-poisoned-rows.tsv`) and the 4 `ce_*`
  options were deleted; their values are in the 10:55 dumps. Cron is clean: all
  hooks belong to known plugins.
- Salts rotated (8 keys each, previous `wp-config.php` kept in quarantine). All
  sessions ended on both sites. Admin user 2's password was set to an
  unrecorded random value; the owner needs a reissue. Containers were restarted
  as fresh workers.
- **Fleet:** appended
  [`jongo-wordpress-cache-security.conf`](../../scripts/host/jongo-wordpress-cache-security.conf)
  to the shared read-only Apache config, in place (same inode; previous copy
  in evidence). It denies PHP under `/wp-content/cache/` with the engine off.
  `apachectl -t` passed on all 16 containers, followed by a graceful reload. A
  probe PHP in the prod cache returned 403 and did not execute (`.php`,
  `.PHP`, path-info). Pages, wp-login, uploads 403 and XML-RPC 403 all
  unchanged.
- Verified: shells, plugin and `/wp-json/ce/v1/sync` all 404; homepage and
  login 200; no `genmas`/`avenewfinance` reference in any cache file (gzip
  included) or rendered page.
- Fleet hunt: no poisoned beacon rows on the other 6 WP Rocket 3.24 sites, and
  no PHP in any site's `wp-content/cache`. Only waterfall prod and staging have
  a `background-css` tree (lazy background CSS on).
- Files changed while the shell was live (12-20 10:00 → containment): apart
  from the plugin and drops, only empty Forminator `index.php` stubs and the
  regenerated Essential Addons `eael.js`. No core, theme or other plugin files.

**Detection fixes:** `wordpress-security-scan.py` gained rules
`executable-cache-review` (any PHP under `wp-content/cache`, like uploads),
`fake-cache-enabler-rest` and `poisoned-rocket-hint`, plus the 9 hashes. On the
quarantine copy it finds all 13 files and the poisoned page. After installation
the fleet scan was `NO_INDICATORS` across 229,562 files and 17 volumes, and the
tests pass (21). `wordpress-incident-recheck.py` no longer skips PHP in
`wp-content/cache`, the gap that hid the drops from its "changed executables"
list.

**Open (waterfall):**
- Treat everything readable by the web user as exposed: DB password in
  `wp-config.php`, WooCommerce/PayPal and Stamps.com keys, WP Rocket and other
  licence keys, Constant Contact and SMTP credentials. Rotate them (Kevin).
- All five admins: reset passwords and enable MFA. The attacker logged in at
  10:42:38, and the plugin hooks `$_POST`, so later admin logins may have been
  captured. A user 2 session at 10:48 came from 104.193.135.106. Which account
  logged in, and how (password reuse or capture by `ce-thin.php`), is not yet
  established.
- Decide whether to keep WP Rocket's lazy background CSS and performance
  hints. Report the beacon-to-file-write chain to WP Rocket (Arun; outward
  report, needs approval).
- Rotate the remaining staging secrets; staging is still publicly reachable for
  QA.

## waterfallkeepersofnc.org: re-exploited through the same beacon (2026-12-23)

Found from the hourly IOC alerts of 2026-12-24 (00:06, 01:04, 02:05 UTC:
`poisoned-rocket-hint` x5, `executable-upload-review` x2). Evidence:
`/root/wordpress-incidents/waterfall-rocket-reinfection-20261223/` (0700, files
0600): `MANIFEST.tsv` (path, size, SHA-256, mtime, owner), `quarantine/`, and
the preconnect table before cleaning
(`wpr_preconnect_external_domains.sql.gz`).

**What happened (UTC).** The 2026-12-21 containment removed the poisoned rows
but left WP Rocket's performance-hints beacon and lazy background CSS on, so
the same chain worked again.
- 12-23 16:28:41: first new poisoned preconnect row. 16:28:43: a PHP file was
  written to the **web root**, `wpr-7472fa8e2e4fcde3.php` (2,844 B, SHA-256
  8b09b2e0…930e86), plus a `.php.json` sidecar. The web root is outside the
  cache and uploads PHP deny rules.
- 16:28:47: `GET /wpr-7472fa8e2e4fcde3.php?p=poc&c=id` returned **200**: a
  proof-of-concept command ran on prod. The same name was tried under
  `wp-content/uploads/` (403) and `wp-content/` (404). There were no other
  requests to it.
- 19:00:01 and 19:00:52: two more drops under uploads,
  `uploads/wp-includes/index.php` (390 B, 177b2e91…37d547) and
  `uploads/wp-site-health-a0b6a0b1ca.php` (527 B, 41584ac8…1cb509), each with a
  `.php.json` sidecar. About 25 requests to them from 172.68.192.193
  (Cloudflare edge) all returned **403**; they never ran.
- 32 poisoned rows in total (16:28–19:01), on archive and category URLs. WP
  Rocket kept rendering them into newly cached pages, which is why the alert
  repeated every hour.

**Containment (2026-12-24 02:53–02:59 UTC, on-call rule: files absent from any
official release; endpoint blocked because abuse was live):**
- The three drops and their sidecars were copied to `quarantine/` and moved out
  of the webroot; the empty `uploads/wp-includes/` was removed.
- Installed the must-use plugin `jongo-wp-rocket-page-cache-only.php` on prod.
  It turns off WP Rocket's above-the-fold, lazy-render and preconnect
  optimisations and stops the beacon script, so no new hints are stored or
  printed. `lazyload_css_bg_img` itself was not changed (still Arun's decision).
- Deleted the 32 poisoned rows (116 clean rows remain; dump kept in evidence
  and in `/root/wordpress-perf-backups/oqcc7xm49tb98otptx9ymtx7-reinfection-20261224-025411/`)
  and purged the WP Rocket page cache.
- Verified: `/`, `/events/` and `/category/faqs/` return 200 with no beacon
  script and no poisoned hint. The fleet IOC scan rerun at 02:59 was
  `NO_INDICATORS`. Nothing else turned up: no other `*.php.json` sidecars, no
  unexpected PHP in the webroot or `wp-content`, and no new mu-plugins.
- Smush Pro (4.4.1 → 4.5.0) and Instagram Feed (6.18 → 6.19) files changed at
  12-23 21:13. These look like plugin auto-updates, but Smush Pro 4.5.0 is not
  yet checked against a vendor copy.

**Why the alert looked odd.**
- **"ClamAV: MISSING at unknown time"** is a false alarm. The AV log is
  rotated at midnight and stays empty until the daily 03:00 run; the 12-23 run
  finished successfully.
- **Scanner gap:** the IOC scan flagged the two blocked uploads drops but
  **not** the executable web-root file, in three runs. Unknown PHP in the
  webroot needs a rule (compare top-level files to the core release).

**Follow-up containment (2026-12-24, after the above):**
- Entry this time: the hint
  `https://<random>.trycloudflare.com/../../../../../wpr-7472fa8e2e4fcde3.php?rel=stylesheet`.
  Lazy background CSS saves under `wp-content/cache/background-css/1/<host>/`,
  and five `../` segments climb from there to the web root. The 12-19 traversal
  attempt (404s) was the same idea with the wrong depth.
- **Lazy background CSS (`lazyload_css_bg_img`) turned off** on waterfall prod
  and staging, the only two fleet sites with it on (all others are 0). This is
  reversible containment: the setting was stored as `s:1:"1"` and changed to
  `s:1:"0"`. Previous values:
  `<uuid>-wp_rocket_settings-before-bg-off.txt` in the evidence dir. Both
  containers were restarted, and the prod `background-css` tree was moved to
  evidence (`background-css-tree-prod/`). Verified: 200 on `/`,
  `/category/faqs/`, `/wp-login.php`; no page references `background-css`; no
  new tree is written.
- The 2026-12-21 containment left this sink on. I told the Waterfall session
  not to touch the setting pending review, and my fleet check of the flag
  matched the wrong key length, so it printed "unknown". That was a mistake; the
  sink should have been turned off on 12-21.
- Scanner: new rules `unexpected-root-php` (PHP in a WordPress web root that
  is not a core file; no fleet site has any) and `rocket-php-sidecar` (any
  `*.php.json`, meaning WP Rocket saved a fetched file as PHP), plus the 3 new
  hashes. Tests: 41 pass. The installed scanner flags the synthetic
  root shell and sidecar and the quarantined copies (hash). The fleet scan after
  installing was `NO_INDICATORS` (229,088 files, 17 volumes).
- Fleet: no traversal or `.php` beacon rows on any other WP Rocket site, and no
  `*.php.json` sidecars anywhere.

**Open (waterfall), in addition to the list above:**
- Keep lazy background CSS and performance hints off until WP Rocket ships a fix
  (report the chain to WP Rocket: Arun, outward report, needs approval).
  Consider a fleet Apache rule that denies non-core PHP in the web root.
- The web-root shell ran a command, so the credential rotation above (DB
  password, keys, admin passwords) is now more urgent.
- Check Smush Pro 4.5.0 against a vendor download. Confirm the 03:00 ClamAV run
  completes.
- Recheck clock restarts at 2026-12-24 03:00 UTC (+24h 12-25, +72h 12-27).

## Earlier verification (superseded)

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
  and keep XML-RPC denied unless an exemption is approved. Recheck published
  and scheduled content as well as files throughout the recurrence window.
- waterfall premium plugins: the licensed ones were reinstalled from vendor
  downloads on 2026-12-16 (see above). Still open: replace or remove the nulled
  Essential Addons Pro and Smart Slider Pro; get vendor copies of Toolset (renew
  the licence), WP Go Maps Pro and ACF Theme Code Pro; delete the migration fork
  on staging.
- Lock down WPMU DEV Hub: review Daniel Peres's Hub account and Hub team
  access, reset its password and turn on 2FA. Hub SSO was used to install the
  WDG malware on staging. Check Hub's own activity log for other sites.
- Owners: passwords for Fuscarino author 1 and all six aptennis admins were
  reset and their sessions ended on 2026-12-16 (see above). **Still open: get
  the new access to the owners**, because neither site could send the reset
  email. Confirm whether test-site user "yun" is legitimate; aptennis `Admin`
  is very likely rogue (forged registration date).
- aptennis.org: live POST backdoors in Avada Core and Hello Dolly were found
  and removed on 2026-12-18 (see above). Replace the unverifiable Avada and
  give-recurring plugins from vendor copies, rotate DB credentials and salts,
  and remove the rogue `Admin`. The scanner now detects this pattern.
- Offline archive-expanded AV scan: done 2026-12-21, NO_INDICATORS (see the rechecks section).
  Entry point for the original 12-11 compromise is still **not** established
  (the waterfall 12-20 entry point is).
- Coordinate administrator passwords/application passwords, salts, DB and
  exposed hosting/API/SSH credentials with their owners. Application-password
  records remain for coordinated review: two on `zibtt3q56f98xpzx5ly0gz16`,
  one on `m7qt76qb6d34oenuxota22gd`, zero on the other eight affected sites.
- Preserve read-only upload enforcement in managed compose updates and retest
  after redeployments. Keep legitimate static content working.
- Deploy this branch so alerts use the branded Jongo flow, and confirm the
  reviewer sees the in-app notification. Inventory stopped sites
  and inspect the host/control plane if evidence
  indicates broader compromise.
- Recheck after 24 hours and 72 hours. Do not declare the site or fleet clean
  solely from IOC absence or the current matching official core files.
  The 2026-12-21 rechecks found the waterfall recurrence (above). New
  checkpoints are +24h on 2026-12-22 ~11:00 UTC and +72h on 2026-12-24
  ~11:00 UTC.
- waterfall: rotate the exposed secrets and admin passwords, and decide on WP
  Rocket lazy background CSS and performance hints (see the waterfall 2026-12-20
  section).
- yewe3w: finish or roll back the failed 7.2 auto-update.
- teach.lgbt: confirm admin 1710 (zero registration date) and identify which
  plugin registers subscribers.
- ClamAV missed both 2026-12 families. Keep the Jongo IOC scanner as the
  primary detector and treat ClamAV as supplementary.
