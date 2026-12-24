#!/usr/bin/env python3
"""Offline archive-expanded ClamAV scan of every WordPress volume on this host.

The daily antivirus job scans raw files with archive expansion off. This scan
covers what it skips:
  * finds archives by magic bytes (zip/office/jar/phar-zip, gzip, bzip2, xz,
    7z, rar, tar) and by extension, so renamed archives are included;
  * unpacks All-in-One WP Migration `.wpress` files (a format ClamAV cannot
    open) into a root-only work directory;
  * runs one bounded `clamscan` over all of them (file list) with archive
    expansion on and limit hits reported (`--alert-exceeds-max`).

Read-only for the sites: it never modifies or quarantines volume files. The
work directory holds extracted copies and is removed at the end (pass
--keep-extracted to keep it). Prints paths, sizes, hashes and signature names
only, never file contents.

Exit codes: 0 no detections and complete; 1 detections; 2 incomplete (limit
hits, errors, timeouts, stale definitions).
"""
import argparse, datetime, glob, hashlib, json, os, re, shutil, subprocess, sys, time

VOLUMES = "/var/lib/docker/volumes"
EXTS = (".zip", ".gz", ".tgz", ".tar", ".bz2", ".xz", ".7z", ".rar", ".jar",
        ".phar", ".wpress", ".docx", ".xlsx", ".pptx", ".odt", ".ods", ".epub")
MAGIC = [(b"PK\x03\x04", "zip"), (b"\x1f\x8b", "gzip"), (b"BZh", "bzip2"),
         (b"\xfd7zXZ\x00", "xz"), (b"7z\xbc\xaf\x27\x1c", "7z"), (b"Rar!", "rar")]
WPRESS_HEADER = 4377  # name 255 + size 14 + mtime 12 + prefix 4096


def now():
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def kind_of(path):
    try:
        with open(path, "rb") as f:
            head = f.read(512)
    except OSError:
        return None
    for sig, name in MAGIC:
        if head.startswith(sig):
            return name
    if len(head) >= 262 and head[257:262] == b"ustar":
        return "tar"
    if path.lower().endswith(".wpress"):
        return "wpress"
    if path.lower().endswith(EXTS):
        return "ext-only"
    return None


def find_archives(roots, errors):
    found = []
    for root in roots:
        for d, dirs, files in os.walk(root, onerror=lambda e: errors.append(f"walk: {e}")):
            for name in files:
                p = os.path.join(d, name)
                if os.path.islink(p) or not os.path.isfile(p):
                    continue
                k = kind_of(p)
                if k:
                    found.append((p, k))
    return found


def extract_wpress(src, dest, errors):
    """Unpack a .wpress file. Rejects absolute/parent paths. Returns file count."""
    n = 0
    with open(src, "rb") as f:
        while True:
            hdr = f.read(WPRESS_HEADER)
            if len(hdr) < WPRESS_HEADER or hdr == b"\x00" * WPRESS_HEADER:
                break
            # Header fields are NUL-terminated; bytes after the first NUL may be garbage.
            field = lambda b: b.split(b"\x00", 1)[0]
            name = field(hdr[0:255]).decode("utf-8", "replace")
            try:
                size = int(field(hdr[255:269]) or b"0")
            except ValueError:
                errors.append(f"wpress bad header (size) at offset {f.tell() - WPRESS_HEADER} in {src}")
                break
            prefix = field(hdr[281:4377]).decode("utf-8", "replace")
            if not name:
                break  # AI1WM end-of-archive block (empty name)
            rel = os.path.normpath(os.path.join(prefix if prefix != "." else "", name))
            if rel.startswith("..") or os.path.isabs(rel):
                errors.append(f"wpress unsafe path skipped in {src}")
                f.seek(size, 1)
                continue
            out = os.path.join(dest, rel)
            os.makedirs(os.path.dirname(out), exist_ok=True)
            with open(out, "wb") as o:
                left = size
                while left:
                    chunk = f.read(min(left, 1 << 20))
                    if not chunk:
                        errors.append(f"wpress truncated: {src}")
                        break
                    o.write(chunk)
                    left -= len(chunk)
            n += 1
    return n


def clamscan(list_file, timeout):
    cmd = ["clamscan", "--recursive", "--scan-archive=yes", "--alert-exceeds-max=yes",
           "--max-filesize=2000M", "--max-scansize=4000M", "--max-files=200000",
           "--max-recursion=17", "--max-scantime=0", "--follow-dir-symlinks=0",
           "--follow-file-symlinks=0", "--infected", "--stdout", f"--file-list={list_file}"]
    t0 = time.time()
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return {"exit": "timeout", "seconds": round(time.time() - t0), "detections": [], "limits": [], "scanned": None}
    det, lim = [], []
    for line in p.stdout.splitlines():
        m = re.match(r"^(.*): (\S+) FOUND$", line)
        if m:
            (lim if "Heuristics.Limits" in m.group(2) else det).append({"path": m.group(1), "signature": m.group(2)})
    scanned = re.search(r"Scanned files: (\d+)", p.stdout)
    return {"exit": p.returncode, "seconds": round(time.time() - t0), "detections": det, "limits": lim,
            "scanned": int(scanned.group(1)) if scanned else None,
            "stderr": [l for l in p.stderr.splitlines() if l.strip()][:5]}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True, help="JSON report path (root-only dir)")
    ap.add_argument("--work", required=True, help="root-only work dir for .wpress extraction")
    ap.add_argument("--timeout", type=int, default=12600, help="bound for the single clamscan run (s)")
    ap.add_argument("--keep-extracted", action="store_true")
    a = ap.parse_args()

    report = {"started": now(), "scope": "Offline archive-expanded ClamAV scan of all *_wordpress-files volumes (running and orphan); not a malware-free certificate",
              "errors": [], "archives": []}
    ver = subprocess.run(["clamscan", "--version"], capture_output=True, text=True).stdout.strip()
    report["engine"] = ver
    m = re.search(r"/(\d+)/(.+)$", ver)
    if m:
        built = datetime.datetime.strptime(m.group(2).strip(), "%a %b %d %H:%M:%S %Y").replace(tzinfo=datetime.timezone.utc)
        age_h = (datetime.datetime.now(datetime.timezone.utc) - built).total_seconds() / 3600
        report["definitions"] = {"version": int(m.group(1)), "built": built.isoformat(), "age_hours": round(age_h, 1)}
        if age_h > 48:
            report["errors"].append("definitions older than 48 hours")
    else:
        report["errors"].append("could not read definition version")

    roots = sorted(glob.glob(f"{VOLUMES}/*_wordpress-files/_data"))
    report["volumes"] = [r.split("/")[-2] for r in roots]
    archives = find_archives(roots, report["errors"])
    os.makedirs(a.work, mode=0o700, exist_ok=True)
    targets, seen = [], {}
    for path, kind in archives:
        entry = {"path": path, "kind": kind, "size": os.path.getsize(path), "sha256": sha256(path)}
        if kind == "wpress":
            dest = os.path.join(a.work, entry["sha256"][:16])
            if entry["sha256"] in seen:
                entry["extracted_files"] = "identical to " + seen[entry["sha256"]]
            else:
                os.makedirs(dest, mode=0o700)
                try:
                    entry["extracted_files"] = extract_wpress(path, dest, report["errors"])
                except Exception as e:  # noqa: BLE001
                    report["errors"].append(f"wpress extract failed {path}: {e}")
                seen[entry["sha256"]] = path
                targets.append(dest)
                entry["extracted_to"] = "[extracted]/" + entry["sha256"][:16]
        else:
            targets.append(path)
        report["archives"].append(entry)
    list_file = os.path.join(a.work, "targets.txt")
    with open(list_file, "w") as f:
        f.write("\n".join(targets) + "\n")
    kinds = {}
    for x in report["archives"]:
        kinds[x["kind"]] = kinds.get(x["kind"], 0) + 1
    print(json.dumps({"archives": len(report["archives"]), "kinds": kinds, "targets": len(targets)}), flush=True)
    scan = clamscan(list_file, a.timeout)
    for d in scan["detections"] + scan["limits"]:
        d["path"] = d["path"].replace(a.work, "[extracted]")
    report["scan"] = scan
    if scan["exit"] not in (0, 1):
        report["errors"].append(f"clamscan exit {scan['exit']}")
    if not a.keep_extracted:
        shutil.rmtree(a.work, ignore_errors=True)
    det = len(report["scan"]["detections"])
    lim = len(report["scan"]["limits"])
    report.update({"finished": now(), "archives_scanned": len(report["archives"]),
                   "files_scanned": report["scan"]["scanned"], "seconds": report["scan"]["seconds"],
                   "detections": det, "limit_hits": lim,
                   "status": "FINDINGS" if det else ("INCOMPLETE" if (lim or report["errors"]) else "NO_INDICATORS")})
    old = os.umask(0o077)
    with open(a.out, "w") as f:
        json.dump(report, f, indent=1)
    os.umask(old)
    print(json.dumps({k: report[k] for k in ("status", "archives_scanned", "files_scanned", "detections", "limit_hits", "started", "finished")}))
    sys.exit(1 if det else (2 if report["status"] == "INCOMPLETE" else 0))


if __name__ == "__main__":
    main()
