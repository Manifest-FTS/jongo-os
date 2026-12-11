#!/usr/bin/env python3
"""Read-only WordPress IOC triage. Exit 0: no indicators, 1: review, 2: incomplete."""

import argparse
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
}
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
                if relative.startswith("wp-content/uploads/") and not harmless_index and (
                    not known_text or path.suffix.lower() in {
                        ".php", ".phtml", ".php3", ".php4", ".php5", ".php7", ".phar"
                    }
                ):
                    findings.append({"path": relative, "rule": "executable-upload-review",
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


def scan_fleet():
    sites = []
    for name in wordpress_containers():
        try:
            volume, source = wordpress_volume(name)
            site = scan_tree(source)
            site["container"] = name
            site["volume"] = volume
            sites.append(site)
        except (OSError, ValueError, KeyError, IndexError, subprocess.SubprocessError) as error:
            sites.append({"container": name, "filesScanned": 0,
                          "findings": [], "errors": [str(error)]})
    return sites


def antivirus_fleet():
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
    sites, roots = [], []
    for name in wordpress_containers():
        volume, root = wordpress_volume(name)
        roots.append(root)
        sites.append({"container": name, "volume": volume, "findings": [], "errors": []})
    started = time.monotonic()
    errors = []
    try:
        result = subprocess.run(
            ["clamscan", "-r", "--infected", "--scan-archive=no",
             "--follow-dir-symlinks=0", "--follow-file-symlinks=0",
             "--max-filesize=1G", "--max-scansize=2G", "--alert-exceeds-max=yes",
             *map(str, roots)], capture_output=True, text=True, timeout=1800)
    except subprocess.TimeoutExpired as error:
        output = error.stdout or ""
        stderr = error.stderr or ""
        result = subprocess.CompletedProcess(
            error.cmd, 2,
            stdout=output.decode(errors="replace") if isinstance(output, bytes) else output,
            stderr=stderr.decode(errors="replace") if isinstance(stderr, bytes) else stderr)
        errors.append("ClamAV exceeded 1800 seconds; any retained findings are partial")
    for line in result.stdout.splitlines():
        found = re.fullmatch(r"(.+): (.+) FOUND", line)
        if not found:
            continue
        path, signature = found.groups()
        if signature.startswith("Heuristics.Limits.Exceeded."):
            errors.append(f"Scan limit: {path}: {signature}")
            continue
        for site, root in zip(sites, roots):
            if Path(path).is_relative_to(root):
                site["findings"].append({
                    "path": Path(path).relative_to(root).as_posix(), "signature": signature
                })
                break
        else:
            errors.append(f"Unattributed ClamAV finding: {path}")
    summary = re.search(r"(?m)^Scanned files:\s*(\d+)\s*$", result.stdout)
    if result.returncode not in (0, 1) or summary is None:
        errors.append("ClamAV failed or did not return a scan summary")
    if result.stderr.strip():
        errors.append(result.stderr.strip())
    findings = sum(len(site["findings"]) for site in sites)
    if result.returncode == 1 and not findings and not errors:
        errors.append("ClamAV reported detections that could not be parsed")
    code = 2 if errors else 1 if findings else 0
    return {
        "timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "status": "INCOMPLETE" if errors else "REVIEW_REQUIRED" if findings else "NO_INDICATORS",
        "scope": "ClamAV raw files; archive expansion deferred to offline review; not a clean-site certificate",
        "engine": version,
        "filesScanned": int(summary[1]) if summary else None,
        "durationSeconds": round(time.monotonic() - started),
        "reviewOwner": "arunj@manifestfts.com",
        "sites": sites,
        "errors": errors,
    }, code


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--fleet", action="store_true")
    group.add_argument("--root", type=Path, help="Local fixture or explicit offline site root")
    parser.add_argument("--antivirus", action="store_true",
                        help="Run current-definition ClamAV across the fleet (raw files, no archive expansion)")
    args = parser.parse_args()
    if args.antivirus and not args.fleet:
        parser.error("--antivirus requires --fleet")
    try:
        if args.antivirus:
            report, code = antivirus_fleet()
            print(json.dumps(report))
            if code:
                print("WordPress antivirus scan requires review: arunj@manifestfts.com", file=sys.stderr)
            return code
        sites = scan_fleet() if args.fleet else [scan_tree(args.root)]
        errors = sum(len(site["errors"]) for site in sites)
        findings = sum(len(site["findings"]) for site in sites)
        code = 2 if errors else 1 if findings else 0
        report = {
            "timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat(),
            "status": "INCOMPLETE" if errors else "REVIEW_REQUIRED" if findings else "NO_INDICATORS",
            "scope": "Known file IOCs and executable uploads; not a malware-free certification",
            "reviewOwner": "arunj@manifestfts.com",
            "sites": sites,
        }
    except (OSError, ValueError, KeyError, IndexError, subprocess.SubprocessError) as error:
        code = 2
        report = {"status": "INCOMPLETE", "errors": [str(error)]}
    print(json.dumps(report))
    if code:
        print("WordPress security scan requires review: arunj@manifestfts.com", file=sys.stderr)
    return code


if __name__ == "__main__":
    sys.exit(main())
