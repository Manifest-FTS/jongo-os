# Performance benchmarks

Dated before/after measurements per project URL. Append new runs; do not
overwrite earlier rows. How to measure and what each change was is in
[wordpress-performance.md](wordpress-performance.md).

- **Origin TTFB:** measured inside each WordPress container on the client host
  (median of 3 requests, homepage), which excludes Cloudflare, Traefik and
  network time.
- **Public TTFB:** median of 5 requests from the Coolify host through the real
  URL, made with
  [benchmark-public-ttfb.py](../scripts/host/benchmark-public-ttfb.py).
- Lighthouse 12 lab runs (local headless Chrome) are noisy (±0.05 score), so
  compare trends, not single runs.

## waterfallkeepersofnc.org (WordPress)

| Timestamp (UTC) | Tool | Score | FCP | LCP | CLS | TBT | TTFB | Notes |
|---|---|---|---|---|---|---|---|---|
| 2026-12-13 (client report) | GTmetrix | Grade C | | | 0.72 | | 778 ms | Fully loaded 4.1 s, 1.61 MB, 97 requests; before any change |
| 2026-12-13 17:51 | Lighthouse desktop | 0.71 | 1.0 s | 1.4 s | 0.58 | | | Before front-end fixes |
| 2026-12-13 17:50 | Lighthouse mobile | 0.58 | 4.5 s | 9.9 s | 0 | | | Before front-end fixes and page cache |
| 2026-12-13 17:56 | Lighthouse desktop | 0.93 | 0.9 s | 1.5 s | 0.04 | | | After OPcache and header CSS/font fixes |
| 2026-12-13 18:12 | Lighthouse desktop | 0.90 | 1.1 s | 1.7 s | 0.013 | 0 ms | 132 ms | After WP Rocket page cache re-enabled |
| 2026-12-13 18:12 | Lighthouse mobile | 0.71 | 3.2 s | 4.4 s | 0 | 290 ms | 154 ms | After WP Rocket page cache re-enabled |

Remaining mobile cost is render-blocking CSS and JS (about 1 s), notably The
Events Calendar's DataTables from cdn.datatables.net on every page, plus unused
CSS and JS.

### Render-blocking CSS/JS work (2026-12-21)

Lighthouse 12 mobile, local headless Chrome, median of n runs. Staging
(`txgklff56ctvw936jrrnpbdf`) was first brought to prod's core (7.1.5), plugin
versions and active-plugin list.

| Timestamp (UTC) | Site | Page | n | Score | FCP | LCP | TBT | Notes |
|---|---|---|---|---|---|---|---|---|
| 2026-12-21 09:45 | live | / | 5 | 0.59 | 7.0 s | 7.9 s | 17 ms | Before; 37 render-blocking files. Mobile score has drifted down from 0.71 on 12-13 |
| 2026-12-21 10:15 | staging | / | 3 | 0.59 | 7.4 s | 7.4 s | 15 ms | Before (asset scoping on, no measurable change on its own) |
| 2026-12-21 10:15 | staging | /events/ | 3 | 0.56 | 11.0 s | 14.9 s | 20 ms | Before |
| 2026-12-21 10:15 | staging | /waterfall/jagged-rock-falls/ | 3 | 0.53 | 6.9 s | 14.5 s | 208 ms | Before; LCP was the Toolset static map image |
| 2026-12-21 11:50 | staging | / | 3 | 0.61 | 6.7 s | 6.7 s | 0 ms | After: asset scoping + Delay JS |
| 2026-12-21 11:50 | staging | /events/ | 3 | 0.58 | 7.0 s | 9.5 s | 0 ms | After: asset scoping + Delay JS |
| 2026-12-21 11:50 | staging | /waterfall/jagged-rock-falls/ | 3 | 0.66 | 5.5 s | 5.5 s | 0 ms | After: asset scoping + Delay JS; map now loads on first interaction |

- **Asset scoping** (mu-plugin `jongo-scope-plugin-assets.php`, staging only):
  TEC CSS/JS now load only on `/events/` and single events, WP Go Maps only on
  `accessible-waterfalls-2`, DataTables only on those plus TablePress pages.
  Layout fingerprint off vs on was identical on all 9 test pages.
- **Delay JS** (staging only): layout identical on all 9 test pages; mobile
  menu, Smart Slider, Forminator, TablePress, events, Toolset maps and the
  Instagram feed all work after first interaction; no new JS errors.
- **Remove Unused CSS could not be tested.** Waterfall's WP Rocket licence
  (Multi 500) expired on 2026-11-04. 15 days after expiry WP Rocket forces
  `remove_unused_css` and `async_css` to 0 at runtime
  (`Engine/License/Renewal::maybe_disable_option`), whatever the stored
  setting says, so no used-CSS jobs are created. About 33 render-blocking
  stylesheets remain; that is the main cost and needs the licence renewed.
- **Live is unchanged.** Rollout is on hold until the licence is renewed (Arun,
  2026-12-24), then all three changes go live together.
- **Security constraint (from 2026-12-24).** WP Rocket's lazy background CSS
  (`lazyload_css_bg_img`) and performance hints (above-the-fold, lazy render,
  preconnect, via `jongo-wp-rocket-page-cache-only.php`) are **off** on waterfall
  prod and staging. They were the entry point of the 2026-12-20 and 12-23
  compromises (see the incident record). Keep them off in all performance
  work. The staging rows above were measured with lazy background CSS still on
  and hints on, so re-baseline before comparing new runs.

## millenionfitness.com (Next.js)

| Timestamp (UTC) | Public TTFB | Notes |
|---|---|---|
| 2026-12-13 (before patch) | ~760 ms | Next 15.5.3, `force-dynamic` homepage with 4 sequential Sanity fetches; container also running a cryptominer |
| 2026-12-13 18:13 | 248 ms | Next 15.5.29, miner removed, parallel Sanity fetches (PR #2, #3) |

## WordPress origin TTFB (all containers)

| Site | 2026-12-13 17:45 before | 17:48 after OPcache | 18:15 after page cache | Notes |
|---|---|---|---|---|
| waterfallkeepersofnc.org | 886 ms | 426 ms | 2 ms | WP Rocket re-enabled 2026-12-13 ~18:08 UTC |
| wordpress-txgklff56ctvw936jrrnpbdf (waterfall staging) | 599 ms | 256 ms | 220 ms | 301 response (redirect) |
| aptennis.org | 250 ms | 243 ms | 194 ms | No page cache |
| gimmeepower.com | 201 ms | 185 ms | 146 ms | WP Rocket installed |
| www.gardenstateequality.org | 221 ms | 191 ms | 162 ms | No page cache |
| gardenstateequality.staging.mfts.link | 225 ms | 165 ms | 139 ms | |
| gse.staging.mfts.link | 207 ms | 164 ms | 155 ms | |
| gardenstateequality.education | 301 ms | 213 ms | 203 ms | 503 maintenance page (intentional) |
| sushiapi.mfts.link | 117 ms | 78 ms | 72 ms | |
| tomtomhomeimprovements.com | 94 ms | 62 ms | 71 ms | |
| wordpress-yewe3w108jsomt4qllfmewgv (aptennis staging) | 67 ms | 44 ms | 34 ms | |
| myw.mfts.link | 59 ms | 51 ms | 38 ms | |
| testing.stage.mfts.link | 50 ms | 49 ms | 41 ms | |
| sohps.org | 44 ms | 39 ms | 32 ms | |
| fuscarino (fuscarino.manifest-fts.com) | n/a | 27 ms | 33 ms | Before run used a malformed host |
| teach.lgbt | 2 ms | 7 ms | 2 ms | WP Rocket cache hit |

## Public TTFB, all Coolify projects

### 2026-12-13 18:13 UTC

After the fleet OPcache and static-cache changes, the millenion patch and the
waterfall page cache. `n/a` means no response (DNS not pointed at this host,
or the app is stopped).

| Project | Type | URL | HTTP | Median TTFB (ms) |
|---|---|---|---|---|
| Aaron & Christian | static | https://aaronchristian.us/ | 200 | 24 |
| Account Optum | nixpacks | https://account-optum.manifest-fts.com/ | 503 | 42 |
| B.T. Music | railpack | https://btmusic.mfts.link/ | 200 | 25 |
| BGN | nixpacks | https://bgn.games/ | 503 | 43 |
| Barclayrex Staging | nixpacks | https://staging.barclayrex.com/ | n/a | n/a |
| Blog Superdistros | nixpacks | https://blog.superdistros.com/ | n/a | n/a |
| Bonsai Visual Feedback API | dockerfile | https://api.visual-feedback.for-bonsai.com/ | 404 | 30 |
| Bonsai Visual Feedback Web | dockerfile | https://visual-feedback.for-bonsai.com/ | 200 | 52 |
| Boston Red Team | railpack | https://bostonrt.mfts.link/ | 200 | 26 |
| CC Empower Map | nixpacks | https://empowermaps.communitycatalyst.org/ | n/a | n/a |
| Coin Cartel | railpack | https://cc.mfts.link/ | 200 | 30 |
| Daniel Kane | nixpacks | https://danielkane.me/ | 200 | 108 |
| FB App | nixpacks | https://fb-app.manifest-fts.com/ | 200 | 49 |
| Fucarino.com | wordpress | https://fuscarino.com/ | 200 | 81 |
| GEXP | nixpacks | https://gexp.live/ | n/a | n/a |
| GSE - Map and Expand | static | https://mapandexpand.com/ | n/a | n/a |
| GSE - Teach and Affirm | static | https://teachandaffirm.com/ | 200 | 46 |
| Game Dev | nixpacks | https://game-dev.manifest-fts.com/ | 503 | 47 |
| Gimmee Power Guitar Cables | wordpress | https://gimmeepower.com/ | 200 | 210 |
| Gimmee Power Style Guide | railpack | https://gpbrand.mfts.link/ | 200 | 36 |
| Jengo Budget | nixpacks | https://www.jengobudget.com/ | 200 | 115 |
| Jongo | nixpacks | https://www.jongo.app/ | 200 | 101 |
| Jongo SaaS | nixpacks | https://saas.jongo.app/ | 200 | 50 |
| Khemic | railpack | https://khemic.com/ | 200 | 52 |
| LB Car Service | nixpacks | https://lbcarservice.com/ | 200 | 68 |
| LB Car Service (vercel mirror) | nixpacks | https://lb-car-service.manifest-fts.com/ | 200 | 45 |
| Little Guyana of Berea | railpack | https://lgob.mfts.link/ | 200 | 27 |
| MFTS Link | nixpacks | https://mfts-link.manifest-fts.com/ | 200 | 49 |
| Manifest Website | railpack | https://manifestfts.com/ | 200 | 52 |
| Millenion Fitness | nixpacks | https://millenionfitness.com/ | 200 | 248 |
| Millenion Fitness staging | nixpacks | https://zwrxg1fvuokwrelwtpbdajwi.mfts.link/ | 200 | 220 |
| Nereus.work | railpack | https://ifagpy5vfm6kw898shcmbbrf.mfts.link/ | 200 | 30 |
| Optum | nixpacks | https://optum.manifest-fts.com/ | 200 | 50 |
| Optum Pricer | nixpacks | https://optumpricer.manifest-fts.com/ | 200 | 58 |
| PL Coupons | nixpacks | https://pl-coupons.manifest-fts.com/ | 200 | 43 |
| PitsFinder | nixpacks | https://pitsfinder.mfts.link/ | 200 | 28 |
| Project Regen | nixpacks | https://project-regen.manifest-fts.com/ | 200 | 41 |
| Reviiba | nixpacks | https://reviiba.net/ | n/a | n/a |
| SOHPS Style Guide | railpack | https://sohps-style.mfts.link/ | 200 | 28 |
| South Orange Historical Preservation Society | wordpress | https://sohps.org/ | 200 | 80 |
| Super Distros v2 | static | https://superdistros.manifest-fts.com/ | 200 | 43 |
| Sushi Guide Lebanon | railpack | https://sushiguidelb.mfts.link/ | 200 | 30 |
| Sushi Guide Lebanon - WordPress API | wordpress | https://sushiapi.mfts.link/ | 200 | 103 |
| The Golf Lab HP | nixpacks | https://thegolflabhp.com/ | 200 | 47 |
| Threaddit Superdistros | nixpacks | https://threaddit.superdistros.com/ | n/a | n/a |
| Tom Tom Home Improvement | wordpress | https://tomtomhomeimprovements.com/ | 200 | 99 |
| Waterfall Keepers of NC | wordpress | https://waterfallkeepersofnc.org/ | 200 | 48 |
| a3th9r.com | nixpacks | https://a3th9r.com/ | 200 | 64 |
| aether-ash | railpack | https://aa.mfts.link/ | 200 | 25 |
| aptennis.org | wordpress | https://aptennis.org/ | 200 | 260 |
| archway | nixpacks | https://archway.mfts.link/ | 503 | 26 |
| empires | nixpacks | https://q38dolpyc9xpwvf2uqum671o.manifest-fts.com/ | 503 | 43 |
| freebling-app | nixpacks | https://freebling-app.manifest-fts.com/ | 200 | 49 |
| gardenstateequality.education | wordpress | https://gardenstateequality.education/ | 503 | 259 |
| gardenstateequality.org | wordpress | https://www.gardenstateequality.org/ | 200 | 479 |
| jongo-stage | railpack | https://stage.jongo.app/ | 200 | 68 |
| joyfeed.app | nixpacks | https://joyfeed.app/ | 200 | 91 |
| joyfeed.app staging | nixpacks | https://staging.joyfeed.manifest-fts.com/ | n/a | n/a |
| legacy-beauty | railpack | https://slgoxwqm3gkcaj1fz5d7u2oe.mfts.link/ | 200 | 30 |
| madeapp.recipes | nixpacks | https://madeapp.manifest-fts.com/ | 503 | 45 |
| manifestfts staging | nixpacks | https://staging.manifest-fts.com/ | 200 | 48 |
| manifestfts signal (feature branch) | railpack | https://staging.for-bonsai.com/ | 200 | 27 |
| manifestfts main | nixpacks | https://fts.manifest-fts.com/ | 200 | 44 |
| myw | wordpress | https://myw.mfts.link/ | 200 | 74 |
| project-atmos | nixpacks | https://project-atmos.manifest-fts.com/ | 200 | 40 |
| sanity-expo-native-app | nixpacks | https://sanity-expo-native-app.manifest-fts.com/ | 503 | 39 |
| staging-brand | nixpacks | https://brand.stage.manifest-fts.com/ | 200 | 28 |
| staging-gardenstateequality | wordpress | https://gardenstateequality.staging.mfts.link/ | 200 | 411 |
| staging-gse | wordpress | https://gse.staging.mfts.link/ | 200 | 414 |
| staging-testing | wordpress | https://myw.stage.mfts.link/ | n/a | n/a |
| staging.aptennis.org | wordpress | https://wordpress-yewe3w108jsomt4qllfmewgv.manifest-fts.com/ | 200 | 93 |
| staging.waterfallkeepersofnc-org | wordpress | https://wordpress-txgklff56ctvw936jrrnpbdf.manifest-fts.com/ | 200 | 342 |
| teach.lgbt | wordpress | https://teach.lgbt/ | 200 | 47 |
| waterfall-keepers (Next rebuild) | railpack | https://wfknc.mfts.link/ | 200 | 25 |

**Slowest live sites to address next** (as of 2026-12-13; done 2026-12-18, see below):
- gardenstateequality.org (479 ms public): no page cache.
- aptennis.org (260 ms): no page cache.
- gimmeepower.com (210 ms): WP Rocket is installed but the homepage is not
  served from cache. Cause: the plugin was deactivated and `WP_CACHE` was off.

## Page cache: gardenstateequality.org, aptennis.org, gimmeepower.com (2026-12-18)

WP Rocket 3.24, page cache only (all CSS/JS/image optimisation off), enabled with
`scripts/host/wordpress-rocket-page-cache.sh`. Public TTFB is the median of 5
runs from the Coolify host (`benchmark-public-ttfb.py`); origin is the second
anonymous request through the container's Apache (`wordpress-cache-test.py`).

| Site | Public before | Public after | Origin before | Origin after (cached) |
|---|---|---|---|---|
| https://www.gardenstateequality.org/ | 458 ms | 68 ms | 150-210 ms | 2-11 ms |
| https://aptennis.org/ | 259 ms | 44 ms | 195-230 ms | 2-8 ms |
| https://gimmeepower.com/ | 202 ms | 56 ms | 130-240 ms | 2-4 ms |
| https://gardenstateequality.staging.mfts.link/ | 429 ms | 34 ms | 135-180 ms | 2-6 ms |
| staging.aptennis.org | 100 ms | 56 ms | 80-125 ms | 2-10 ms |

Behaviour checks, before and after, per URL (home, 3 pages, 2 posts, 404,
search; on gimmeepower also shop, cart, checkout, my-account and a product).
Results are in `/root/wordpress-perf-backups/cache-tests/` on the client host.

| Check | Result after |
|---|---|
| Each URL serves its own title on the second (cached) request | Same titles as before on every URL |
| Request with a `wordpress_logged_in_*` cookie | Never cached (full render, 100-300 ms) |
| Mobile user agent | Separate mobile cache, same titles |
| 404 and search results | Never cached |
| WooCommerce cart, checkout, my-account | Never cached |
| Admin bar in any cached page | None |
| Cached HTML vs fresh render | Identical apart from nonces and the WP Rocket comment and generator tag |

Not yet measured: Lighthouse. Run it after deciding on any front-end
optimisation (see wordpress-performance.md).
