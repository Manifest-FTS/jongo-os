# WordPress and Next.js performance runbook

This covers the fleet-wide performance baseline for apps on the client-app host
(`manifestfts-s01-or`, 5.78.216.68), how to apply and roll it back, and the
per-site fixes that recur. Measured results are logged per project URL in
[performance-benchmarks.md](performance-benchmarks.md).

## Fleet baseline (all WordPress containers)

All `wordpress-*` containers (image `wordpress:php8.3-apache`, mod_php) mount
two shared files read-only. Changing them changes every site.

| Shared file on host | Mounted at | Jongo block |
|---|---|---|
| `/data/coolify/shared/php/zz-upload-limits.ini` | `/usr/local/etc/php/conf.d/` | [jongo-wordpress-php-performance.ini](../scripts/host/jongo-wordpress-php-performance.ini) |
| `/data/coolify/shared/apache/zz-large-upload.conf` | `/etc/apache2/conf-enabled/` | [jongo-wordpress-static-cache.conf](../scripts/host/jongo-wordpress-static-cache.conf) |

**OPcache.**
- The image default (128 MB, 4000 files) was full on most sites, so PHP was
  recompiled on almost every request; waterfall had 103M cache misses.
- The Jongo block raises this to 256 MB, 20000 files and a 32 MB
  interned-strings buffer.
- It sets `revalidate_freq=60`, so PHP file edits can take up to 60 seconds to
  appear.

**Static asset caching.**
- Only 2 of the 16 sites sent cache headers.
- The block sets `mod_expires` defaults: CSS/JS 30 days, images and video 180
  days, fonts 1 year.
- It adds compression for SVG, JSON, XML and fonts.
- A site's own `.htaccess` rules (for example from WP Rocket) still take
  priority. `mod_headers` is not loaded in this image, so use `mod_expires`, not
  `Header`, in shared config.

### Apply or change

```sh
cp -a /data/coolify/shared/php/zz-upload-limits.ini /root/zz-upload-limits.ini.bak-$(date +%Y%m%d%H%M)
cp -a /data/coolify/shared/apache/zz-large-upload.conf /root/zz-large-upload.conf.bak-$(date +%Y%m%d%H%M)
# Edit IN PLACE (cat >> or an editor that keeps the inode); never mv/replace the file,
# or running containers keep the old inode. Keep the "--- jongo-performance ---" marker.
cat scripts/host/jongo-wordpress-php-performance.ini >> /data/coolify/shared/php/zz-upload-limits.ini
cat scripts/host/jongo-wordpress-static-cache.conf >> /data/coolify/shared/apache/zz-large-upload.conf
# Apache conf: validate in every container, then reload gracefully.
for c in $(docker ps --format '{{.Names}}' | grep '^wordpress-'); do docker exec "$c" apachectl -t || echo "FAIL $c"; done
for c in $(docker ps --format '{{.Names}}' | grep '^wordpress-'); do docker exec "$c" apache2ctl -k graceful; done
# PHP ini: needs a container restart; roll one at a time and check each comes back.
for c in $(docker ps --format '{{.Names}}' | grep '^wordpress-'); do docker restart "$c"; sleep 5; done
```

Keep the upload-security and XML-RPC blocks in the shared Apache file (see
[wordpress-security-policy.md](wordpress-security-policy.md)).

**Roll back:** copy the backup's contents back into the file in place, for
example `cat /root/zz-upload-limits.ini.bak-<ts> > /data/coolify/shared/php/zz-upload-limits.ini`.
Then validate and reload or restart as above.

### Measure

- **Origin TTFB per WordPress container**, run on the client host. It prints
  the median of 3 requests through each container's Apache, bypassing Traefik
  and Cloudflare:

  ```sh
  for c in $(docker ps --format '{{.Names}}' | grep '^wordpress-'); do
    u=$(docker inspect $c --format '{{range .Config.Env}}{{println .}}{{end}}' | grep -m1 '^SERVICE_URL_WORDPRESS=' | cut -d= -f2-)
    h=${u#https://}; h=${h%%/*}; h=${h%%,*}
    echo "$c $h $(for i in 1 2 3; do docker exec $c curl -s -o /dev/null -w '%{time_starttransfer}\n' -H "Host: $h" -H 'X-Forwarded-Proto: https' http://127.0.0.1/; done | sort -n | sed -n 2p)"
  done
  ```

- **Public TTFB for every Coolify app and WordPress site**, run on the Coolify
  host:
  `python3 scripts/host/benchmark-public-ttfb.py --runs 5`. It prints
  timestamped markdown rows; append them to
  [performance-benchmarks.md](performance-benchmarks.md).
- **Lighthouse:** `npx lighthouse@12 <url> --preset=desktop` or
  `--form-factor=mobile`, with `--only-categories=performance`. GTmetrix and
  PageSpeed Insights give similar lab numbers. Record the score, FCP, LCP, CLS
  and TBT.

## Page caching (per site)

Server-level page caching was evaluated and **rejected**. Apache `mod_cache`
with WordPress keys entries on the rewritten `/index.php`, and in quick-handler
mode it serves hits before any cookie bypass runs. On staging it served one
cached page for every URL and to logged-in users. Do not add `mod_cache` or a
shared reverse-proxy cache without a per-URL and logged-in test plan.

Use a maintained page-cache plugin per site instead:
- **WP Rocket** is already used on waterfall, teach.lgbt and gimmeepower.
  Neither licence is current (checked 2026-12-21): waterfall's Multi 500
  expired 2026-11-04 and the agency Infinite licence (teach.lgbt and the sites
  that copy it) expired 2024-06-06. The page cache and Delay JS still work;
  Remove Unused CSS, Load CSS asynchronously and plugin updates do not.
- Settings must include: separate mobile cache, no caching for logged-in users,
  and no caching for cart, checkout or account pages.
- Turn on Delay JS, Remove Unused CSS and minify only after visual QA on
  staging.

To enable a cache plugin on a site:
1. Check plugin file integrity (dates, no obfuscated PHP).
2. Activate the plugin.
3. Confirm each URL returns its own title on the second (cached) request.
4. Confirm logged-in, cart and 404 responses are not cached.
5. Re-run Lighthouse.

### WP Rocket as page cache only (scripted)

Sites: waterfall, teach.lgbt, gimmeepower, gardenstateequality.org and
aptennis.org (plus GSE and aptennis staging). The last three were enabled on
2026-12-18 with page cache only; results are in
[performance-benchmarks.md](performance-benchmarks.md).

Scripts, installed in `/usr/local/lib/jongo/` on the client host:

```sh
# Before and after: per-URL titles, cache hits, logged-in cookie, mobile, 404, search, Woo pages
python3 /usr/local/lib/jongo/wordpress-cache-test.py <wordpress-container> before
/usr/local/lib/jongo/wordpress-rocket-page-cache.sh <wordpress-container>
python3 /usr/local/lib/jongo/wordpress-cache-test.py <wordpress-container> after
# Undo: restores wp-config.php, .htaccess, the old plugin copy and the options
/usr/local/lib/jongo/wordpress-rocket-page-cache.sh --rollback /root/wordpress-perf-backups/<container>-rocket-<ts>
```

What `wordpress-rocket-page-cache.sh` does:
- Installs WP Rocket 3.24 from the checksum-verified vendor package in
  `/root/wordpress-incidents/vendor-reinstall-20261216/packages/`.
- Uses the site's own licence key if it has one. Otherwise it copies the agency
  **Infinite** licence from teach.lgbt (shared with gimmeepower). The key is
  passed by file and never printed.
- Turns off every front-end optimisation: minify, Delay JS, defer, Remove Unused
  CSS, async CSS, lazy-load, image dimensions, emoji, Google Fonts, link
  preload, CDN. It keeps the separate mobile cache, no cache for logged-in
  users, and preload.
- Installs the must-use plugin `jongo-wp-rocket-page-cache-only.php`. It turns
  off WP Rocket's beacon-driven features (critical images, automatic lazy
  rendering, preconnect), which have no setting, and stops the
  `rocket_beacon_data` script being added to pages. Delete the file to allow
  them after visual QA.
- Backs up to `/root/wordpress-perf-backups/<container>-rocket-<ts>/`. The
  options backup contains the licence key, so the directory is root-only.

Gotchas, if doing this by hand:
- **WP Rocket 3.24 serves cache hits from `advanced-cache.php`, not
  `.htaccess` rewrites.** A hit is a 2-10 ms response with the "This website is
  like a Rocket" comment, not a static-file `ETag`.
- **From the CLI, `$is_apache` is false.** Set it, plus
  `$_SERVER['SERVER_SOFTWARE']='Apache'`, before `flush_rocket_htaccess()`, or
  no rules are written.
- **WP Rocket caches its options per process.** Changes made in the same
  process as activation don't show in `rocket_valid_key()` or the generated
  files. Regenerate in a fresh process (`wordpress-rocket-finalize.php`).
- **Upgrading an existing install has a race.** Activation queues preload jobs.
  Their admin-ajax request runs `rocket_upgrader` and saves its own old
  snapshot of the settings over later changes. This happened on gimmeepower:
  3.16 → 3.24 brought minify and Delay JS back. So change settings **before**
  activation (`wordpress-rocket-flags-off.php`). Fresh installs are safe
  because first install uses `add_option`.
- WooCommerce: WP Rocket excludes cart, checkout and my-account
  automatically. Cart cookies don't bypass the cache. That's fine on
  gimmeepower, whose theme (Astra) shows no cart count on cached pages, but
  check any shop with a header mini-cart.
- Run `docker exec` without `-i` unless feeding it a file, or it consumes the
  rest of a piped script.

## Recurring WordPress front-end fixes

**Layout shift from a shortcode-rendered Elementor header.**
- Cause: a theme `header.php` calls `do_shortcode('[elementor-template id=…]')`
  after `wp_head()`, so the template's CSS prints in the footer. The header
  renders unstyled (hundreds of px tall), then collapses, and CLS is 0.5 or
  more.
- Fix: enqueue the template's CSS in the head from the theme's `functions.php`:

  ```php
  add_action('wp_enqueue_scripts', function () {
      if (class_exists('\Elementor\Core\Files\CSS\Post')) {
          \Elementor\Core\Files\CSS\Post::create(7357)->enqueue(); // header template id
      }
      foreach (['widget-image', 'widget-nav-menu', 'e-sticky'] as $h) {
          if (wp_style_is($h, 'registered')) wp_enqueue_style($h);
      }
  }, 20);
  ```

**Google Fonts.** Add `&display=swap` to hard-coded font links, and add
`<link rel="preconnect" href="https://fonts.googleapis.com">` plus
`https://fonts.gstatic.com` with `crossorigin`.

**Images.** Give hero and above-the-fold images explicit `width` and `height`,
and never lazy-load the LCP image.

**Third-party CSS and JS on every page** (for example The Events Calendar's
DataTables from cdn.datatables.net) is render-blocking. Dequeue it outside the
pages that use it.

- Use the must-use plugin
  [`jongo-scope-plugin-assets.php`](../scripts/host/jongo-scope-plugin-assets.php)
  (copy in `/usr/local/lib/jongo/`). It dequeues `tribe-*`/`tec-*` off event
  pages, `wpgmza*` off pages without a WP Go Maps map, and `datatables*` unless
  the page has events, a map or a TablePress table. It only dequeues, so a
  handle that something else depends on is still printed. Logged-in users and
  wp-admin are untouched. Install as root:root 644 in `wp-content/mu-plugins/`,
  then purge the page cache.
- On waterfall the cdn.datatables.net files are **not** from The Events
  Calendar. WP Go Maps 10 adds them through its Pro-9 compatibility layer
  (`includes/compat/class.pro-10-compatibility.php`, priority 999) whenever Pro
  is below 10, using TEC's `datatables` script handle.
- TablePress tables pick up the DataTables CSS (cell padding and width change
  without it), so pages with tables keep it.
- Check the result with a layout fingerprint (position and size of every
  section, plugin off vs on), not full-page screenshot diffs. Full-page
  screenshots of pages with Smart Slider and lazy images vary in height between
  identical runs.

**WP Rocket Remove Unused CSS and Load CSS asynchronously need a current
licence.** 15 days after the licence expires, WP Rocket forces both options to
0 at runtime (`get_rocket_option_*` filter in `Engine/License/Subscriber.php`)
while the stored setting still says 1. Check the expiry first:
`get_transient('wp_rocket_customer_data')->licence_expiration`. Delay JS,
lazy-load and the page cache keep working.

**Staging copies with the live `home` URL** redirect to live. To QA one, add
`WP_HOME`/`WP_SITEURL` for the staging host in its `wp-config.php` (mark the
block so it can be removed), set `blog_public` to 0, and remove the block
afterwards: forms on a served staging copy can send real email. Do not copy
live plugins to staging wholesale; install from the vendor inventory instead
(the waterfall live plugin folder held a backdoor on 2026-12-21).

Back up theme files before editing (`/root/wordpress-perf-backups/<container>-<file>-<ts>`).
Theme edits live in the container volume, so note them in this document or the
site's repo.

## Next.js apps

- **Static assets:** `_next/static` is already served `immutable`, and Traefik
  compresses responses.
- **TTFB:** governed by rendering mode.
  - Prefer ISR or static rendering with on-demand revalidation (CMS webhook to
    `revalidatePath`/`revalidateTag`) over `force-dynamic`.
  - Run independent data fetches in parallel (`Promise.all`/`allSettled`), not
    sequentially.
- **Cold starts:** the first request after a deploy can take several seconds,
  so warm the main routes after a deploy.
- **Security:** keep the framework on the latest patch of its minor. Next.js
  15.x/16.x before the React2Shell fixes is remotely exploitable (see
  [container compromise](wordpress-security-policy.md#container-compromise-any-app-runtime)).
