#!/usr/bin/env python3
"""Per-URL and logged-in page-cache test for one WordPress container.
Usage: wordpress-cache-test.py <container> <label>   (writes /root/wordpress-perf-backups/cache-tests/<container>-<label>.json)
Requests go to the container's own Apache (origin), bypassing Traefik/Cloudflare.
"""
import json, os, re, subprocess, sys, time

C, LABEL = sys.argv[1], sys.argv[2]
OUT = "/root/wordpress-perf-backups/cache-tests"; os.makedirs(OUT, mode=0o700, exist_ok=True)

LIST_PHP = r"""<?php
$_SERVER['HTTP_HOST']='localhost'; define('WP_USE_THEMES', false); require '/var/www/html/wp-load.php';
$u = [['home', home_url('/')]];
foreach (get_posts(['post_type'=>'page','numberposts'=>3,'post_status'=>'publish','orderby'=>'modified']) as $p) $u[] = ['page', get_permalink($p)];
foreach (get_posts(['post_type'=>'post','numberposts'=>2,'post_status'=>'publish']) as $p) $u[] = ['post', get_permalink($p)];
if (function_exists('wc_get_page_id')) {
  foreach (['shop','cart','checkout','myaccount'] as $k) { $id = wc_get_page_id($k); if ($id > 0) $u[] = ["woo-$k", get_permalink($id)]; }
  foreach (get_posts(['post_type'=>'product','numberposts'=>1,'post_status'=>'publish']) as $p) $u[] = ['product', get_permalink($p)];
}
$u[] = ['404', home_url('/jongo-cache-test-404-' . time() . '/')];
$u[] = ['search', home_url('/?s=jongo')];
echo json_encode(['host' => parse_url(home_url(), PHP_URL_HOST), 'cookiehash' => COOKIEHASH, 'urls' => $u]);
"""
def sh(args, inp=None):
    return subprocess.run(args, input=inp, capture_output=True, text=True, errors="replace").stdout

meta = json.loads(sh(["docker", "exec", "-i", "-u", "www-data", C, "php"], LIST_PHP).strip().splitlines()[-1])
HOST = meta["host"]; LOGGED = f"wordpress_logged_in_{meta['cookiehash']}=jongo-cache-test"
MOBILE = "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 Mobile/15E148 Safari/604.1"
DESKTOP = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/131 Safari/537.36"

def fetch(url, ua=DESKTOP, cookie=None):
    path = re.sub(r"^https?://[^/]+", "", url) or "/"
    cmd = ["docker", "exec", C, "curl", "-s", "-D", "-", "-o", "-", "-w", "\n@@TTFB=%{time_starttransfer} CODE=%{http_code}",
           "-H", f"Host: {HOST}", "-H", "X-Forwarded-Proto: https", "-H", f"User-Agent: {ua}", "-H", "Accept-Encoding: identity"]
    if cookie: cmd += ["-H", f"Cookie: {cookie}"]
    raw = sh(cmd + [f"http://127.0.0.1{path}"])
    m = re.search(r"@@TTFB=([\d.]+) CODE=(\d+)", raw)
    head, _, body = raw.partition("\n\n")
    title = re.search(r"<title[^>]*>(.*?)</title>", body, re.S | re.I)
    return {
        "code": int(m.group(2)) if m else 0, "ttfb_ms": round(float(m.group(1)) * 1000) if m else None,
        "title": (title.group(1).strip()[:80] if title else None),
        "php": bool(re.search(r"^x-powered-by:\s*php", head, re.I | re.M)),
        "static": bool(re.search(r"^(etag|last-modified):", head, re.I | re.M)),
        "rocket_footprint": "This website is like a Rocket" in body,
        "admin_bar": 'id="wpadminbar"' in body,
        "location": (re.search(r"^location:\s*(\S+)", head, re.I | re.M) or [None, None])[1],
    }

def cached(r):  # static file via .htaccess, or WP Rocket advanced-cache.php hit (footprint, no WP render)
    return r["code"] == 200 and ((r["static"] and not r["php"]) or (r["rocket_footprint"] and r["ttfb_ms"] is not None and r["ttfb_ms"] < 40))

rows = []
for kind, url in meta["urls"]:
    a = fetch(url); time.sleep(0.5); b = fetch(url)
    lg = fetch(url, cookie=LOGGED); mo1 = fetch(url, ua=MOBILE); mo2 = fetch(url, ua=MOBILE)
    rows.append({"kind": kind, "url": url, "anon1": a, "anon2": b, "logged_in_cookie": lg, "mobile2": mo2,
                 "mobile_title_matches": mo2["title"] == b["title"]})

titles = {}
for r in rows:
    if r["anon2"]["code"] == 200: titles.setdefault(r["anon2"]["title"], []).append(r["url"])
summary = {
    "container": C, "host": HOST, "label": LABEL, "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    "distinct_titles_ok": all(len(v) == 1 for k, v in titles.items() if k) or "duplicate titles: " + json.dumps({k: v for k, v in titles.items() if len(v) > 1}),
    "anon2_cached": [r["kind"] for r in rows if cached(r["anon2"])],
    "logged_in_cached": [r["kind"] for r in rows if cached(r["logged_in_cookie"])],
    "woo_cached": [r["kind"] for r in rows if r["kind"].startswith("woo-") and r["kind"] != "woo-shop" and (cached(r["anon2"]) or r["anon2"]["rocket_footprint"])],
    "error_or_404_cached": [r["kind"] for r in rows if r["kind"] in ("404", "search") and (cached(r["anon2"]) or r["anon2"]["rocket_footprint"])],
    "admin_bar_anywhere": [r["kind"] for r in rows if r["anon2"]["admin_bar"] or r["mobile2"]["admin_bar"]],
}
json.dump({"summary": summary, "rows": rows}, open(f"{OUT}/{C}-{LABEL}.json", "w"), indent=1)
print(json.dumps(summary))
print(f"{'kind':10} {'code':>4} {'anon1':>6} {'anon2':>6} {'login':>6} {'mob':>6}  cached(a2/login/mob)  title")
for r in rows:
    a, b, l, m = r["anon1"], r["anon2"], r["logged_in_cookie"], r["mobile2"]
    print(f"{r['kind']:10} {b['code']:>4} {a['ttfb_ms']:>6} {b['ttfb_ms']:>6} {l['ttfb_ms']:>6} {m['ttfb_ms']:>6}  "
          f"{'Y' if cached(b) else '-'}/{'Y' if cached(l) else '-'}/{'Y' if cached(m) else '-'}{'' if r['mobile_title_matches'] else ' MOBILE-TITLE-DIFF'}"
          f"{' FP' if b['rocket_footprint'] else ''}  {(b['title'] or b['location'] or '')[:60]}")
