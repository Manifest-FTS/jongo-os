# Fuscarino WordPress incident - 2026-12-11

Status: **urgent containment completed; incident remains open**.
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

## Findings and containment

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

## Verification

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

## Fleet review queue

The post-remediation fleet scan reported **257 indicators on 10 other containers**,
with no scan read errors. Counts are findings, not unique files, and executable
uploads can require false-positive review. No other client sites were mutated.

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

Resolve these UUIDs through the hosting inventory before touching client data.
Prioritize confirmed administrator backdoors and remotely callable loaders over
heuristic executable-upload findings. Correlate hashes and logs before concluding
that malware spread between sites rather than arriving through shared imports.

## Required follow-up before closure

- Review drafts and permanently remove only approved spam; check removed URLs,
  caches, search index pollution and client-visible behavior.
- Trusted package verification/replacement, unused-plugin review (including
  WP File Manager and the previously disabled LayerSlider), DB options/cron/
  MU-plugin/drop-in review and recent publishing/access-log correlation.
- Full AV engine with current definitions: no `clamscan` was available during
  this response. Known-IOC scanning is not a substitute. Determine the entry
  point; it has **not** been established.
- Coordinate administrator passwords/application passwords, salts, DB and
  exposed hosting/API/SSH credentials with their owners. Only backdoor password
  randomization and WordPress session revocation were performed here.
- Persist upload execution denial in read-only Apache configuration through
  Coolify's managed compose configuration; do not rely on writable `.htaccess`.
- Configure and test recurring alerts to reviewer/on-call, review the fleet
  queue, inventory stopped sites and inspect the host/control plane if evidence
  indicates broader compromise.
- Recheck after 24 hours and 72 hours. Do not declare the site or fleet clean
  solely from the current zero-indicator Fuscarino result.
