#!/usr/bin/env python3
"""Read-only WordPress IOC triage. Exit 0: no indicators, 1: review, 2: incomplete."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import datetime
import hashlib
from itertools import islice
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import time


PATTERNS = {
    "hidden-admin-backdoor": re.compile(rb"WORDPRESS_ADMIN_USER|_pre_user_id"),
    "legacy-theme-injection": re.compile(rb"eval/\*icf08\*/|\$GLOBALS\[['\"]cca1['\"]\]"),
    "request-xor-loader": re.compile(rb"hex2bin\s*\(\s*\$_REQUEST"),
    "cookie-code-loader": re.compile(
        rb"\$\w+\s*=\s*\$_COOKIE\s*;[\s\S]{0,1200}\$\w+\s*\(\s*[\"']{2}\s*,"
    ),
    "remote-theme-installer": re.compile(
        rb"getDirectoriesRecursive[\s\S]*base64_decode\s*\(\s*\$data\[['\"]data['\"]\]"
    ),
    "unapproved-publishing-plugin": re.compile(rb"DULAFLAL_FRAME_CODE"),
    "commented-eval-loader": re.compile(rb"eval/\*[a-z0-9]+\*/\s*\("),
    "encoded-include-loader": re.compile(rb"(?:include|require)\s+base64_decode\s*\("),
    "compressed-eval-review": re.compile(rb"gzinflate[\s\S]{0,2048}\beval\s*\("),
    "self-replicating-loader": re.compile(rb"WDG-CORE-(?:START|END)|\bwdg_core_src\b"),
    "php-lock-htaccess": re.compile(
        rb"<FilesMatch\s+['\"]\.\(py\|exe\|(?:phtml\|)?php\|PHP\|Php\|PHp\|pHp"
    ),
    "marker-post-decoder": re.compile(
        rb"\A\s*<!--[A-Za-z0-9]{6,}-->\s*<\?php[\s\S]{0,4096}\$_POST\s*\["
    ),
    # aptennis 2026-12-18: `$a = $_POST; if (isset($a['k'])) { $f = $a['x']; $p = $a['y']; $f(...$p); }`
    # injected at the top of active plugin files. No eval/base64, so other rules missed it.
    "request-variadic-call": re.compile(
        rb"\$\w+\s*=\s*\$_(?:POST|GET|REQUEST|COOKIE)\s*;[\s\S]{0,1200}?\$\w+\s*\(\s*\.\.\.\s*\$\w+\s*\)"
    ),
    # Loader that runs an image/text file as PHP, e.g. `include '/var/www/html/wp-content/5253c952.png';`
    "media-include-loader": re.compile(
        rb"<\?php[\s\S]{0,400}?\b(?:include|require)(?:_once)?\s*\(?\s*['\"][^'\"\n]+\.(?:png|jpe?g|gif|ico|bmp|webp|svg|txt)['\"]\s*\)?\s*;"
    ),
    # waterfall 2026-12-20: fake "Cache Enabler" 1.3.0 ("Site Tools") exposing a ce/v1 REST
    # command channel. The genuine KeyCDN plugin registers no REST namespace.
    "fake-cache-enabler-rest": re.compile(rb"['\"]ce/v1['\"]"),
    # Same incident: WP Rocket performance-hints beacon poisoned with a URL containing
    # `rel=stylesheet`, so lazy-background-CSS saved attacker PHP under wp-content/cache.
    "poisoned-rocket-hint": re.compile(rb"https?:\\?/\\?/[^\"'\s]{1,200}\.php\?[^\"'\s]{0,80}rel=stylesheet"),
}
EXECUTABLE_SUFFIXES = {".php", ".phtml", ".php3", ".php4", ".php5", ".php7", ".phar"}
# WordPress core web-root PHP plus the Docker image's config files. 2026-12-23 waterfall: a
# `../` beacon hint made WP Rocket save a shell as /wpr-<hex>.php in the web root.
CORE_ROOT_PHP = {"index.php", "wp-activate.php", "wp-blog-header.php", "wp-comments-post.php",
                 "wp-config-sample.php", "wp-config.php", "wp-config-docker.php", "wp-cron.php",
                 "wp-links-opml.php", "wp-load.php", "wp-login.php", "wp-mail.php", "wp-settings.php",
                 "wp-signup.php", "wp-trackback.php", "xmlrpc.php"}
# WP Rocket lazy-background-CSS writes `<saved file>.json` next to each file it fetched;
# a sidecar for an executable name means it saved remote content as PHP.
ROCKET_PHP_SIDECAR = re.compile(r"(?i)\.(php[0-9]*|phtml|phar)\.json$")
# Generated-content trees that must never hold executable PHP.
NO_EXEC_PREFIXES = ("wp-content/uploads/", "wp-content/cache/")
TINY_EVAL_STUB = re.compile(rb"(?m)^(?![ \t]*(?://|#|\*|/\*))[^\n]*\beval\s*\(")
TINY_STUB_BYTES = 600
SMALL_LOADER_BYTES = 2048
PHP_SUFFIXES = {".php", ".phtml", ".php3", ".php4", ".php5", ".php7", ".phar"}
MEDIA_SUFFIXES = {".gif", ".png", ".jpg", ".jpeg", ".webp", ".bmp", ".ico", ".tif", ".tiff",
                  ".mp3", ".mp4", ".flv", ".wav", ".avi", ".mov", ".zip", ".woff", ".woff2",
                  ".ttf", ".eot", ".pdf"}
DROPPER_OBFUSCATION = re.compile(
    rb"\beval\s*\(|base64_decode|gzinflate|str_rot13|(?:\\x[0-9a-fA-F]{2}){4}"
)
TEXT_SUFFIXES = {".php", ".phtml", ".php3", ".php4", ".php5", ".php7", ".phar",
                 ".inc", ".ico", ".js", ".html", ".ini"}
MAX_BYTES = 16 * 1024 * 1024
KNOWN_WEBSHELL_HASHES = {
    "437b723612f33d24462c6fcabe12108bd7b53c4b8447726dbed4a97d7fe5e9b0",
    "a7ff5bedca534d619e3169ad6108564b10793c4bede5b1fafaa5a0b8e8883ca0",
    "018dad7a49f10eedb707f57e1fdcf691dc50387844a9471c3e10b07c722e65c7",
    "d853b903255330d87db06c578a502ff33797d86e95e6ddde2195b31a847a4250",
    "0f23358587108c575f98ac2ba90f1a3eb7559e7fb44f15f39ffcef79a63d03c1",
    "046f1236d3b7599cca0f6c93648a4222b06920d72e3b6a6bd3026433caff3baf",
    # 2026-12-11 residual sweep: eval stubs, uploader shells and fake-plugin loaders.
    "7dd7ae96fe0bd37cb8aa32f618f31247704712fd4924a162a7e93309082a2f43",
    "1c69d4f463dd611455f7af3c69eb2f38727cedec0666342fecd707f41ee0ed2c",
    "4b596ea749e1645cb66c248637b32efe17a2777437571db3d570ecf2bc3c01aa",
    "602e153abc1ce8998dea2748ea64714e41168e7bdac3755988c45413299df7b2",
    "4f336a4d8e0a2d9b7a102ea5e544171a7ce9b8e813e798f59a96634a6dbf033b",
    "f8464cc2dfe15ce271fa7d99e44b8f144316e5817ed0a2e5e3ef4b4b5e7cae8d",
    "ff3fcda372fb9e97021a72106552be00e635a75785bafc470d1921b0bc3d96e5",
    "ccf5c269a922664e06b5819af56ccfa5fb590904002ac25fdd4730cd91949577",
    "3cc4c34f98ab34009256d59130324e10f7edec3558713b401f9987fa545db295",
    "5744391df3584f38067ca0bdd109f5f7b9a684fbc37c7a69304026bb6be9d731",
    "9e85bfd07624a0fa886cc9a72f9f45b03244cbe0c03d370917e69d0c9168a5fd",
    "a89daeb88b6bdb5cdbbf84cb1d8d0efa4a19be8601d5f173955ce8737abb6f95",
    "5ef9a9feac7b58c5acb8f97a126b145fad244690862dae616a0714243c873ea9",
    "af376b9c84a351856f6b6753217028320f6576198e00b58ed7a3ef8a95e96981",
    # Second residual sweep: cookie loaders, fake-theme loaders and a planted themes/index.php.
    "880ad16d560981561621a950d81e06bbd948e561cc414bee57faa417954b3d10",
    "72aba060dfbb7a57269fc9d6f656eddebb2de9c9649e5a2464f11c8e2f05ae4f",
    "b465f2398b9869f2192a4c5bc5c1b7d07acbdddcf1fa7f75a7a0207f80bf9a27",
    "cae56c1b639224f38508c6f0d2c42b65662305a4a7d70a3e2671c6fc7849eb7e",
    "de9f07d38c15bf3ee4f226e70947e3da00bd229fbd894348d82e493fded23524",
    # 2026-12-20 waterfall: fake Cache Enabler 1.3.0 plugin and WP Rocket cache drops.
    "35e064c783708843f11da69e534c982e05b3ffce65989d79f76dc2e2f92a2d88",
    "9c2847d659ca84fb0c58bb78e6b3aeafda992a10deeef0136036bbb9dcd35190",
    "f7db4e7d616f9bea943cbbd6c8f81567586d5938e1d979bad8eeedb422d89264",
    "0914a8562a509b24f4547347176e047e39545585315a933db019d728f1386f91",
    "07d6c3c0b11bbd921b52ba1135753f9a796c5eba7ddc4f6d2498b97580900648",
    "57f6776711eef0d87a3513aecb112be183a46674eb69824899c7a5566008d061",
    "dfd1ba5138e56b175dc9b0bdca6318e6d58ff08eb2151156bdbf6a6b8c1c4585",
    "0b1ac45d563b135beddc5d47b9cd2908eeeaf797735e26ee988d6b61ca4723fd",
    "292bb2e5e301024b807b39eb728ce5e99a982f301cb340a80869d4fec4ec7d07",
    # 2026-12-23 waterfall re-exploitation through the same WP Rocket chain.
    "8b09b2e00b86cc1102d093b2c8721e6175e8bf05158f9c0104cd3a4269930e86",
    "177b2e91bf1754b1da06b9e764c9bccf71897c9c957439c74fd18f673637d547",
    "41584ac82e5ee35462bbb66a3ab83063bb7fb557595ece2acb460fee121cb509",
}
EMPTY_INDEX = re.compile(rb"\A\s*<\?php\s*// Silence is golden\.?\s*(?:\?>)?\s*\Z")
NOT_FOUND_INDEX = (
    b"<?php\nheader( $_SERVER['SERVER_PROTOCOL'] . ' 404 Not Found' );\n"
    b"header( 'Status: 404 Not Found' );"
)


def scan_tree(root):
    root = Path(root)
    findings, errors = [], []
    files_scanned = 0
    if not root.is_dir() or root.is_symlink():
        raise ValueError("WordPress root must be an existing non-symlink directory")

    def walk_error(error):
        errors.append(str(error))

    # Only judge web-root PHP for an actual WordPress root.
    is_wordpress_root = (root / "wp-settings.php").is_file() or (root / "wp-load.php").is_file()

    for directory, dirs, files, dir_fd in os.fwalk(root, follow_symlinks=False, onerror=walk_error):
        for name in list(dirs):
            path = Path(directory) / name
            if path.is_symlink():
                findings.append({"path": path.relative_to(root).as_posix(),
                                 "rule": "symlink-review", "line": None})
                dirs.remove(name)
        for name in files:
            path = Path(directory) / name
            relative = path.relative_to(root).as_posix()
            if path.is_symlink():
                findings.append({"path": relative, "rule": "symlink-review", "line": None})
                continue
            if ROCKET_PHP_SIDECAR.search(name):
                findings.append({"path": relative, "rule": "rocket-php-sidecar", "line": None})
            if (is_wordpress_root and "/" not in relative
                    and Path(name).suffix.lower() in EXECUTABLE_SUFFIXES
                    and name not in CORE_ROOT_PHP):
                findings.append({"path": relative, "rule": "unexpected-root-php", "line": None})
            known_text = path.suffix.lower() in TEXT_SUFFIXES or name in {".htaccess", ".user.ini"}
            try:
                # Do not follow a symlink swapped in after the directory listing.
                fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=dir_fd)
                with os.fdopen(fd, "rb") as stream:
                    info = os.fstat(stream.fileno())
                    if not stat.S_ISREG(info.st_mode):
                        raise ValueError("not a regular file")
                    if not known_text:
                        prefix = stream.read(4096)
                        if re.search(rb"<\?php\b|<\?=\s*\$", prefix) is None:
                            continue
                        stream.seek(0)
                    if info.st_size > MAX_BYTES:
                        raise ValueError("exceeds 16 MiB scan limit")
                    data = stream.read(MAX_BYTES + 1)
                    if len(data) > MAX_BYTES:
                        raise ValueError("grew beyond scan limit")
                files_scanned += 1
                digest = hashlib.sha256(data).hexdigest()
                if digest in KNOWN_WEBSHELL_HASHES:
                    findings.append({"path": relative, "rule": "confirmed-webshell-hash",
                                     "line": 1, "sha256": digest})
                harmless_index = (
                    not data.strip()
                    or EMPTY_INDEX.fullmatch(data.replace(b"\r\n", b"\n")) is not None
                    or data.replace(b"\r\n", b"\n").strip() == NOT_FOUND_INDEX
                )
                if relative.startswith(NO_EXEC_PREFIXES) and not harmless_index and (
                    not known_text or path.suffix.lower() in EXECUTABLE_SUFFIXES
                ):
                    rule = ("executable-upload-review" if relative.startswith("wp-content/uploads/")
                            else "executable-cache-review")
                    findings.append({"path": relative, "rule": rule,
                                     "line": 1, "sha256": digest})
                suffix = path.suffix.lower()
                if suffix in MEDIA_SUFFIXES and re.search(rb"<\?php\b", data[:4096]):
                    findings.append({"path": relative, "rule": "php-in-media-file",
                                     "line": 1, "sha256": digest})
                if suffix in PHP_SUFFIXES:
                    parents = Path(relative).parts[:-1]
                    if (len(parents) >= 2 and parents[-1] == parents[-2]
                            and DROPPER_OBFUSCATION.search(data)):
                        findings.append({"path": relative, "rule": "nested-dropper-dir",
                                         "line": 1, "sha256": digest})
                    if len(data) <= TINY_STUB_BYTES and TINY_EVAL_STUB.search(data):
                        findings.append({"path": relative, "rule": "tiny-eval-stub",
                                         "line": 1, "sha256": digest})
                    if (len(data) <= SMALL_LOADER_BYTES and b"$_COOKIE" in data
                            and b"base64_decode" in data and re.search(rb"\bchr\s*\(", data)):
                        findings.append({"path": relative, "rule": "small-cookie-loader",
                                         "line": 1, "sha256": digest})
                if b"<?php" in data:
                    jumps = list(islice(re.finditer(
                        rb"\bgoto\s+[A-Za-z_][A-Za-z_0-9]*\s*;", data), 20))
                    if len(jumps) >= 20:
                        findings.append({"path": relative, "rule": "obfuscated-control-flow-review",
                                         "line": data[:jumps[0].start()].count(b"\n") + 1,
                                         "sha256": digest})
                for rule, pattern in PATTERNS.items():
                    if rule == "compressed-eval-review" and b"<?php" not in data:
                        continue
                    candidate = data
                    if rule == "compressed-eval-review":
                        candidate = re.sub(rb"(?m)^[ \t]*(?://|#)[^\n]*",
                                           lambda match: b" " * len(match.group()), data)
                    match = pattern.search(candidate)
                    if match:
                        findings.append({"path": relative, "rule": rule,
                                         "line": data[:match.start()].count(b"\n") + 1,
                                         "sha256": digest})
            except (OSError, ValueError) as error:
                errors.append(f"{relative}: {error}")
    return {"filesScanned": files_scanned, "findings": findings, "errors": errors}


def docker_json(*args):
    result = subprocess.run(["docker", *args], check=True, capture_output=True,
                            text=True, timeout=60)
    return json.loads(result.stdout)


def wordpress_containers():
    result = subprocess.run(["docker", "ps", "--format", "{{.Names}}"], check=True,
                            capture_output=True, text=True, timeout=60)
    names = [name for name in result.stdout.splitlines()
             if re.fullmatch(r"wordpress-[a-z0-9]{20,40}", name)]
    if not names:
        raise ValueError("No running WordPress containers discovered")
    return names


def wordpress_volume(name):
    container = docker_json("inspect", name)[0]
    mounts = [mount for mount in container["Mounts"]
              if mount["Destination"] == "/var/www/html"]
    if len(mounts) != 1 or mounts[0]["Type"] != "volume":
        raise ValueError("Expected one named WordPress volume; bind mounts require review")
    mount = mounts[0]
    volume = docker_json("volume", "inspect", mount["Name"])[0]
    source = Path(mount["Source"])
    if str(source) != volume["Mountpoint"] or source.name != "_data":
        raise ValueError("Volume mountpoint mismatch")
    if source.is_symlink() or source.resolve() != source:
        raise ValueError("Volume path contains a symlink")
    return mount["Name"], source


def validated_volume_path(volume_name):
    volume = docker_json("volume", "inspect", volume_name)[0]
    source = Path(volume["Mountpoint"])
    if source.name != "_data" or source.is_symlink() or source.resolve() != source:
        raise ValueError("Volume mountpoint is not a plain _data directory")
    return source


def orphan_wordpress_volumes():
    """WordPress file volumes with no container; dormant malware returns if reattached."""
    listed = subprocess.run(["docker", "volume", "ls", "--format", "{{.Name}}"], check=True,
                            capture_output=True, text=True, timeout=60).stdout.splitlines()
    candidates = [name for name in listed
                  if re.fullmatch(r"[a-z0-9]{20,40}_wordpress-files", name)]
    orphans = []
    for name in candidates:
        users = subprocess.run(["docker", "ps", "-a", "-q", "--filter", f"volume={name}"],
                               check=True, capture_output=True, text=True,
                               timeout=60).stdout.split()
        if not users:
            orphans.append(name)
    return orphans


def fleet_targets():
    """Yield (container-or-None, volume, root-or-None, error-or-None) for every site volume."""
    targets = []
    for name in wordpress_containers():
        try:
            volume, source = wordpress_volume(name)
            targets.append((name, volume, source, None))
        except (OSError, ValueError, KeyError, IndexError, subprocess.SubprocessError) as error:
            targets.append((name, None, None, str(error)))
    for volume in orphan_wordpress_volumes():
        try:
            targets.append((None, volume, validated_volume_path(volume), None))
        except (OSError, ValueError, KeyError, IndexError, subprocess.SubprocessError) as error:
            targets.append((None, volume, None, str(error)))
    return targets


def scan_fleet():
    sites = []
    for name, volume, source, error in fleet_targets():
        if error is None:
            try:
                site = scan_tree(source)
            except (OSError, ValueError) as scan_error:
                error = str(scan_error)
        if error is not None:
            site = {"filesScanned": 0, "findings": [], "errors": [error]}
        site["container"] = name
        site["volume"] = volume
        if name is None:
            site["orphanVolume"] = True
        sites.append(site)
    return sites


def antivirus_fleet(jobs=3, site_timeout=10800):
    version = subprocess.run(["clamscan", "--version"], check=True, capture_output=True,
                             text=True, timeout=30).stdout.strip()
    match = re.fullmatch(r"ClamAV [^/]+/\d+/(.+)", version)
    if not match:
        raise ValueError("ClamAV version/definition timestamp is unavailable")
    updated = datetime.datetime.strptime(match[1], "%a %b %d %H:%M:%S %Y").replace(
        tzinfo=datetime.timezone.utc)
    age = (datetime.datetime.now(datetime.timezone.utc) - updated).total_seconds()
    if age < -300 or age > 48 * 3600:
        raise ValueError("ClamAV definitions are stale or future-dated")
    started = time.monotonic()
    sites, work = [], []
    for name, volume, root, error in fleet_targets():
        site = {"container": name, "volume": volume, "filesScanned": None,
                "findings": [], "errors": [error] if error else []}
        if name is None:
            site["orphanVolume"] = True
        sites.append(site)
        if root is not None:
            work.append((site, root))
    with ThreadPoolExecutor(max_workers=max(1, jobs)) as pool:
        for site, result in zip([site for site, _ in work],
                                pool.map(lambda item: clamscan_site(item[1], site_timeout), work)):
            site.update(result)
    errors = [f"{site['volume'] or site['container']}: {error}"
              for site in sites for error in site["errors"]]
    findings = sum(len(site["findings"]) for site in sites)
    counts = [site["filesScanned"] for site in sites]
    code = 2 if errors else 1 if findings else 0
    return {
        "timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "status": "INCOMPLETE" if errors else "REVIEW_REQUIRED" if findings else "NO_INDICATORS",
        "scope": "ClamAV raw files; archive expansion deferred to offline review; not a clean-site certificate",
        "engine": version,
        "filesScanned": None if None in counts else sum(counts),
        "durationSeconds": round(time.monotonic() - started),
        "reviewOwner": "Jongo platform admins",
        "sites": sites,
        "errors": errors,
    }, code


def clamscan_site(root, timeout):
    """Scan one site volume so a slow site cannot void or misattribute other sites' results."""
    errors, findings = [], []
    try:
        result = subprocess.run(
            ["clamscan", "-r", "--infected", "--scan-archive=no",
             "--follow-dir-symlinks=0", "--follow-file-symlinks=0",
             "--max-filesize=1G", "--max-scansize=2G", "--alert-exceeds-max=yes",
             str(root)], capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired as error:
        output = error.stdout or ""
        stderr = error.stderr or ""
        result = subprocess.CompletedProcess(
            error.cmd, 2,
            stdout=output.decode(errors="replace") if isinstance(output, bytes) else output,
            stderr=stderr.decode(errors="replace") if isinstance(stderr, bytes) else stderr)
        errors.append(f"ClamAV exceeded {timeout} seconds; any retained findings are partial")
    for line in result.stdout.splitlines():
        found = re.fullmatch(r"(.+): (.+) FOUND", line)
        if not found:
            continue
        path, signature = found.groups()
        if signature.startswith("Heuristics.Limits.Exceeded."):
            errors.append(f"Scan limit: {path}: {signature}")
            continue
        if Path(path).is_relative_to(root):
            findings.append({"path": Path(path).relative_to(root).as_posix(),
                             "signature": signature})
        else:
            errors.append(f"Unattributed ClamAV finding: {path}")
    summary = re.search(r"(?m)^Scanned files:\s*(\d+)\s*$", result.stdout)
    if result.returncode not in (0, 1) or summary is None:
        errors.append("ClamAV failed or did not return a scan summary")
    if result.stderr.strip():
        errors.append(result.stderr.strip())
    if result.returncode == 1 and not findings and not errors:
        errors.append("ClamAV reported detections that could not be parsed")
    return {"filesScanned": int(summary[1]) if summary else None,
            "findings": findings, "errors": errors}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--fleet", action="store_true")
    group.add_argument("--root", type=Path, help="Local fixture or explicit offline site root")
    parser.add_argument("--antivirus", action="store_true",
                        help="Run current-definition ClamAV across the fleet (raw files, no archive expansion)")
    parser.add_argument("--av-jobs", type=int, default=3,
                        help="Concurrent per-site ClamAV processes (each loads ~1 GiB of signatures)")
    parser.add_argument("--av-site-timeout", type=int, default=10800,
                        help="Per-site ClamAV timeout in seconds")
    args = parser.parse_args()
    if args.antivirus and not args.fleet:
        parser.error("--antivirus requires --fleet")
    try:
        if args.antivirus:
            report, code = antivirus_fleet(args.av_jobs, args.av_site_timeout)
            print(json.dumps(report))
            if code:
                print("WordPress antivirus scan requires review by Jongo platform admins", file=sys.stderr)
            return code
        sites = scan_fleet() if args.fleet else [scan_tree(args.root)]
        errors = sum(len(site["errors"]) for site in sites)
        findings = sum(len(site["findings"]) for site in sites)
        code = 2 if errors else 1 if findings else 0
        report = {
            "timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat(),
            "status": "INCOMPLETE" if errors else "REVIEW_REQUIRED" if findings else "NO_INDICATORS",
            "scope": "Known file IOCs and executable uploads; not a malware-free certification",
            "reviewOwner": "Jongo platform admins",
            "sites": sites,
        }
    except (OSError, ValueError, KeyError, IndexError, subprocess.SubprocessError) as error:
        code = 2
        report = {"status": "INCOMPLETE", "errors": [str(error)]}
    print(json.dumps(report))
    if code:
        print("WordPress security scan requires review by Jongo platform admins", file=sys.stderr)
    return code


if __name__ == "__main__":
    sys.exit(main())
