#!/usr/bin/env python3
"""Measure public TTFB for every Coolify-managed site and print markdown rows.

Run on the Coolify host (needs `docker exec coolify-db`). Output rows are meant to be
appended to docs/performance-benchmarks.md so each project keeps a dated history.

    python3 benchmark-public-ttfb.py [--runs 5] [--filter waterfall]
"""
import argparse
import datetime as dt
import statistics
import subprocess
import sys

INTERNAL_SUFFIXES = (".manifest-fts.com", ".mfts.link")

QUERY = """
select 'app', a.name, a.fqdn, a.build_pack from applications a
 where a.deleted_at is null and coalesce(a.fqdn,'') <> ''
union all
select 'wordpress', sv.name, sa.fqdn, 'wordpress' from service_applications sa
 join services sv on sv.id = sa.service_id
 where sv.deleted_at is null and coalesce(sa.fqdn,'') <> '' and sa.name = 'wordpress'
order by 2
"""


def primary_url(fqdn):
    urls = [u.strip().rstrip("/") for u in fqdn.split(",") if u.strip()]
    public = [u for u in urls if not u.split("://", 1)[-1].split(":")[0].endswith(INTERNAL_SUFFIXES)]
    return (public or urls)[0] + "/"


def measure(url, runs):
    samples, code = [], "000"
    for _ in range(runs):
        out = subprocess.run(
            ["curl", "-s", "-o", "/dev/null", "-L", "--max-time", "20",
             "-A", "Mozilla/5.0 (X11; Linux x86_64) Chrome/120 JongoBenchmark",
             "-w", "%{http_code} %{time_starttransfer}", url],
            capture_output=True, text=True,
        ).stdout.split()
        if len(out) == 2 and out[0] != "000":
            code = out[0]
            samples.append(float(out[1]))
    return code, (statistics.median(samples) if samples else None)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--runs", type=int, default=5)
    p.add_argument("--filter", default="")
    args = p.parse_args()

    rows = subprocess.run(
        ["docker", "exec", "coolify-db", "psql", "-U", "coolify", "-d", "coolify", "-AtF", "\t", "-c", QUERY],
        capture_output=True, text=True, check=True,
    ).stdout.splitlines()

    stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    print("| Timestamp | Project | Type | URL | HTTP | Median TTFB (ms) |")
    print("|---|---|---|---|---|---|")
    for row in rows:
        kind, name, fqdn, pack = row.split("\t")
        if args.filter and args.filter.lower() not in (name + fqdn).lower():
            continue
        url = primary_url(fqdn)
        code, ttfb = measure(url, args.runs)
        ms = f"{ttfb * 1000:.0f}" if ttfb is not None else "n/a"
        print(f"| {stamp} | {name} | {pack} | {url} | {code} | {ms} |", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
