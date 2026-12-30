#!/usr/bin/env python3
"""Read-only WordPress incident follow-up recheck (24h/72h checkpoints).

For every *_wordpress-files volume on this host it checks, without executing
any site PHP:
  * core integrity: every file of the official release zip for the installed
    version is present and byte-identical (zips in --zips-dir);
  * core extras: files/dirs outside wp-content that are not in the release;
  * wp-content root PHP, MU plugins, root .htaccess/.user.ini, PHP in uploads,
    fake-theme shape (tiny style.css);
  * executable files (php/phtml/phar/.htaccess/.user.ini) created or changed
    (mtime or ctime) since --since, grouped by directory;
and, through each site's own database container (direct SQL, credentials read
inside the container and never printed):
  * administrators/editors, users registered since --since, application
    passwords, published/scheduled post counts, posts created or modified
    since --since, published posts with spam tokens, suspicious cron hooks.

Writes a root-only JSON report. Prints counts and paths, never file contents
or credentials.
"""
import argparse, datetime, glob, hashlib, json, os, re, subprocess, zipfile

VOL = "/var/lib/docker/volumes"
EXEC_RE = re.compile(r"\.(php\d?|phtml|phar|pht|phps)$|(^|/)\.htaccess$|(^|/)\.user\.ini$", re.I)
# wp-content/cache is NOT skipped for PHP: the 2026-12-20 waterfall drop lived in
# cache/background-css/. Only the cache's regenerated .htaccess files are skipped.
SKIP_CHANGED = re.compile(r"/wp-content/(uploads/(elementor|wpforms|smush-webp)|wflogs|upgrade-temp-backup)/"
                          r"|/wp-content/cache/.*\.htaccess$")
ALLOW_ROOT = {"wp-config.php", "wp-config-docker.php", ".htaccess", "wp-content", "robots.txt", ".user.ini",
              "favicon.ico", ".well-known", "ads.txt", "sitemap.xml", "BingSiteAuth.xml"}
SPAM = r"(casino|gacor|togel|slot online|judi|sbobet|viagra|cialis|pharmacy online|payday loan)"


def sha1(p):
    h = hashlib.sha1()
    with open(p, "rb") as f:
        for c in iter(lambda: f.read(1 << 20), b""):
            h.update(c)
    return h.hexdigest()


_zips = {}


def release(ver, zdir):
    if ver not in _zips:
        p = f"{zdir}/wordpress-{ver}.zip"
        if not os.path.exists(p):
            _zips[ver] = None
        else:
            z = zipfile.ZipFile(p)
            files, dirs = {}, set()
            for i in z.infolist():
                n = i.filename[len("wordpress/"):]
                if not n:
                    continue
                if n.endswith("/"):
                    dirs.add(n.rstrip("/"))
                    continue
                parts = n.split("/")
                for k in range(1, len(parts)):
                    dirs.add("/".join(parts[:k]))
                if not n.startswith("wp-content/"):
                    files[n] = hashlib.sha1(z.read(i)).hexdigest()
            _zips[ver] = (files, dirs)
    return _zips[ver]


def file_checks(root, ver, since, zdir):
    r = {"version": ver}
    rel = release(ver, zdir)
    if not rel:
        r["core"] = "NO_RELEASE_ZIP"
    else:
        files, dirs = rel
        missing, mismatch = [], []
        for n, h in files.items():
            p = f"{root}/{n}"
            if not os.path.isfile(p):
                if n not in ("wp-config-sample.php",):
                    missing.append(n)
            elif sha1(p) != h:
                mismatch.append(n)
        extras = []
        for top in os.listdir(root):
            if top in ("wp-admin", "wp-includes"):
                for d, ds, fs in os.walk(f"{root}/{top}"):
                    rd = d[len(root) + 1:]
                    if rd not in dirs:
                        extras.append(rd + "/")
                        ds[:] = []
                        continue
                    extras += [f"{rd}/{f}" for f in fs if f"{rd}/{f}" not in files]
            elif top not in files and top not in ALLOW_ROOT and not top.startswith("google") \
                    and not re.match(r"^[a-f0-9]{32}\.txt$", top):
                extras.append(top + ("/" if os.path.isdir(f"{root}/{top}") else ""))
        r["core"] = {"checked": len(files), "missing": missing, "mismatch": mismatch, "extras": extras}
    wc = f"{root}/wp-content"
    r["wp_content_root_php"] = sorted(f for f in os.listdir(wc) if f.lower().endswith(".php")) if os.path.isdir(wc) else []
    mu = f"{wc}/mu-plugins"
    r["mu_plugins"] = sorted(os.listdir(mu)) if os.path.isdir(mu) else []
    ht = f"{root}/.htaccess"
    if os.path.isfile(ht):
        t = open(ht, "rb").read()
        r["root_htaccess"] = {"sha1": sha1(ht), "lock_pattern": bool(re.search(rb"suspected\)\$|<FilesMatch[^>]*\\.\(ph", t, re.I))}
    r["user_ini"] = os.path.isfile(f"{root}/.user.ini")
    up = f"{wc}/uploads"
    r["uploads_exec"] = []
    for d, ds, fs in os.walk(up):
        for f in fs:
            if EXEC_RE.search(f) and f not in ("index.php",):
                r["uploads_exec"].append(os.path.join(d, f)[len(root) + 1:])
            elif f == "index.php" and os.path.getsize(os.path.join(d, f)) > 64:
                r["uploads_exec"].append(os.path.join(d, f)[len(root) + 1:] + " (non-empty index.php)")
    th = f"{wc}/themes"
    r["themes"] = []
    for t in sorted(os.listdir(th)) if os.path.isdir(th) else []:
        s = f"{th}/{t}/style.css"
        r["themes"].append({"slug": t, "style_bytes": os.path.getsize(s) if os.path.isfile(s) else None})
    changed = {}
    for d, ds, fs in os.walk(root):
        for f in fs:
            p = os.path.join(d, f)
            if not EXEC_RE.search(p) or SKIP_CHANGED.search(p) or os.path.islink(p):
                continue
            st = os.lstat(p)
            if max(st.st_mtime, st.st_ctime) >= since:
                key = "/".join(p[len(root) + 1:].split("/")[:3])
                changed[key] = changed.get(key, 0) + 1
    r["changed_exec_since"] = dict(sorted(changed.items()))
    return r


def db_checks(uuid, prefix, since_sql):
    db = next((n for n in (f"mariadb-{uuid}", f"mysql-{uuid}") if subprocess.run(
        ["docker", "inspect", n], capture_output=True).returncode == 0), None)
    if not db:
        return {"error": "no db container"}
    p = prefix

    def q(sql):
        cmd = ["docker", "exec", "-e", f"Q={sql}", db, "sh", "-c",
               'C=$(command -v mariadb || command -v mysql); '
               'PW="${MYSQL_ROOT_PASSWORD:-${MARIADB_ROOT_PASSWORD}}"; '
               'DB="${MYSQL_DATABASE:-${MARIADB_DATABASE:-wordpress}}"; '
               '"$C" -uroot -p"$PW" -N -B "$DB" -e "$Q" 2>&1 | grep -v "Using a password on the command line"']
        out = subprocess.run(cmd, capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=120).stdout
        if "ERROR" in out[:200]:
            raise RuntimeError(out.strip().splitlines()[0][:160])
        return [l.split("\t") for l in out.splitlines() if l.strip()]

    r = {}
    try:
        r["privileged_users"] = [dict(zip(("id", "login", "email", "registered", "caps"), row)) for row in q(
            f"SELECT u.ID,u.user_login,u.user_email,u.user_registered,m.meta_value FROM {p}users u JOIN {p}usermeta m "
            f"ON m.user_id=u.ID AND m.meta_key='{p}capabilities' WHERE m.meta_value LIKE '%administrator%' OR m.meta_value LIKE '%editor%' ORDER BY u.ID")]
        r["capability_rows_per_user_gt1"] = q(
            f"SELECT user_id,COUNT(*) FROM {p}usermeta WHERE meta_key LIKE '%capabilities' GROUP BY user_id HAVING COUNT(*)>1")
        r["users_registered_since"] = q(
            f"SELECT ID,user_login,user_registered FROM {p}users WHERE user_registered>='{since_sql}'")
        r["app_passwords"] = q(f"SELECT user_id,LENGTH(meta_value) FROM {p}usermeta WHERE meta_key='_application_passwords' AND meta_value NOT IN ('','a:0:{{}}')")
        r["posts_by_status"] = dict((s, int(n)) for s, n in q(
            f"SELECT post_status,COUNT(*) FROM {p}posts WHERE post_type='post' GROUP BY post_status"))
        r["scheduled_any_type"] = int(q(f"SELECT COUNT(*) FROM {p}posts WHERE post_status='future'")[0][0])
        r["created_since"] = q(
            f"SELECT post_type,post_status,COUNT(*) FROM {p}posts WHERE post_date_gmt>='{since_sql}' AND post_type NOT IN "
            f"('revision','customize_changeset','oembed_cache','wp_global_styles','scheduled-action','shop_order_placehold','nav_menu_item') GROUP BY post_type,post_status")
        r["published_spam_token_posts"] = q(
            f"SELECT ID,post_type,post_date_gmt FROM {p}posts WHERE post_status='publish' AND post_type IN ('post','page') "
            f"AND (post_title REGEXP '{SPAM}' OR post_content REGEXP '{SPAM}') LIMIT 20")
        cron = q(f"SELECT option_value FROM {p}options WHERE option_name='cron'")
        hooks = sorted(set(re.findall(r's:\d+:"([^"]+)";a:', cron[0][0]))) if cron else []
        hooks = [h for h in hooks if not re.fullmatch(r"[a-f0-9]{32}", h)]  # md5(args) keys, not hook names
        r["cron_hooks"] = len(hooks)
        r["cron_hooks_suspicious"] = [h for h in hooks if re.search(r"eval|base64|^[a-z0-9]{10,}$|^wp_[a-f0-9]{6,}", h, re.I)]
        r["active_plugins"] = q(f"SELECT option_value FROM {p}options WHERE option_name='active_plugins'")[0][0].count('.php"')
    except Exception as e:  # noqa: BLE001
        r["error"] = str(e)
    return r


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--since", required=True, help="UTC ISO time, e.g. 2026-12-18T03:00:00")
    ap.add_argument("--zips-dir", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    since_dt = datetime.datetime.fromisoformat(a.since).replace(tzinfo=datetime.timezone.utc)
    since, since_sql = since_dt.timestamp(), since_dt.strftime("%Y-%m-%d %H:%M:%S")
    running = set(subprocess.run(["docker", "ps", "--format", "{{.Names}}"], capture_output=True, text=True).stdout.split())
    rep = {"started": datetime.datetime.now(datetime.timezone.utc).isoformat(), "since": a.since, "sites": {}}
    for root in sorted(glob.glob(f"{VOL}/*_wordpress-files/_data")):
        uuid = root.split("/")[-2].split("_")[0]
        try:
            ver = re.search(r"\$wp_version = '([^']+)'", open(f"{root}/wp-includes/version.php").read()).group(1)
        except Exception:  # noqa: BLE001
            rep["sites"][uuid] = {"error": "no version.php"}
            continue
        cfg = open(f"{root}/wp-config.php", errors="replace").read() if os.path.isfile(f"{root}/wp-config.php") else ""
        m = re.search(r"\$table_prefix\s*=\s*(?:getenv_docker\([^,]+,\s*)?'([^']+)'", cfg)
        prefix = m.group(1) if m else "wp_"
        s = {"running": f"wordpress-{uuid}" in running, "prefix": prefix,
             "disallow_file_edit": bool(re.search(r"DISALLOW_FILE_EDIT['\"]\s*,\s*true", cfg))}
        s.update(file_checks(root, ver, since, a.zips_dir))
        s["db"] = db_checks(uuid, prefix, since_sql) if s["running"] else "not running (orphan volume)"
        rep["sites"][uuid] = s
        c = s["core"] if isinstance(s["core"], dict) else {}
        d = s["db"] if isinstance(s["db"], dict) else {}
        print(json.dumps({"site": uuid, "ver": ver, "core_checked": c.get("checked"), "missing": len(c.get("missing", [])),
                          "mismatch": len(c.get("mismatch", [])), "extras": c.get("extras"),
                          "wpc_php": s["wp_content_root_php"], "mu": s["mu_plugins"], "uploads_exec": len(s["uploads_exec"]),
                          "changed": sum(s["changed_exec_since"].values()), "admins": len(d.get("privileged_users", [])),
                          "new_users": len(d.get("users_registered_since", [])), "app_pw": len(d.get("app_passwords", [])),
                          "future": d.get("scheduled_any_type"), "spam": len(d.get("published_spam_token_posts", [])),
                          "cron_susp": d.get("cron_hooks_suspicious"), "db_err": d.get("error"), "dfe": s["disallow_file_edit"]}), flush=True)
    rep["finished"] = datetime.datetime.now(datetime.timezone.utc).isoformat()
    old = os.umask(0o077)
    with open(a.out, "w") as f:
        json.dump(rep, f, indent=1)
    os.umask(old)


if __name__ == "__main__":
    main()
