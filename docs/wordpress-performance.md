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
- **WP Rocket** is licensed and already used on waterfall, teach.lgbt and
  gimmeepower.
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
