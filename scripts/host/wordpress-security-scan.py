#!/usr/bin/env python3
"""Read-only WordPress IOC triage. Exit 0: no indicators, 1: review, 2: incomplete."""

import argparse
import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys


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
}
TEXT_SUFFIXES = {".php", ".phtml", ".php3", ".php4", ".php5", ".php7", ".phar",
                 ".inc", ".ico", ".js", ".html", ".ini"}
MAX_BYTES = 16 * 1024 * 1024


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
            if path.suffix.lower() not in TEXT_SUFFIXES and name not in {".htaccess", ".user.ini"}:
                continue
            try:
                # Do not follow a symlink swapped in after the directory listing.
                fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=dir_fd)
                with os.fdopen(fd, "rb") as stream:
                    info = os.fstat(stream.fileno())
                    if not stat.S_ISREG(info.st_mode):
                        raise ValueError("not a regular file")
                    if info.st_size > MAX_BYTES:
                        raise ValueError("exceeds 16 MiB scan limit")
                    data = stream.read(MAX_BYTES + 1)
                    if len(data) > MAX_BYTES:
                        raise ValueError("grew beyond scan limit")
                files_scanned += 1
                digest = hashlib.sha256(data).hexdigest()
                if relative.startswith("wp-content/uploads/") and path.suffix.lower() in {
                    ".php", ".phtml", ".php3", ".php4", ".php5", ".php7", ".phar"
                }:
                    findings.append({"path": relative, "rule": "executable-upload-review",
                                     "line": 1, "sha256": digest})
                for rule, pattern in PATTERNS.items():
                    match = pattern.search(data)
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


def scan_fleet():
    result = subprocess.run(["docker", "ps", "--format", "{{.Names}}"], check=True,
                            capture_output=True, text=True, timeout=60)
    names = [name for name in result.stdout.splitlines()
             if re.fullmatch(r"wordpress-[a-z0-9]{20,40}", name)]
    if not names:
        raise ValueError("No running WordPress containers discovered")
    sites = []
    for name in names:
        try:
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
            site = scan_tree(source)
            site["container"] = name
            site["volume"] = mount["Name"]
            sites.append(site)
        except (OSError, ValueError, KeyError, IndexError, subprocess.SubprocessError) as error:
            sites.append({"container": name, "filesScanned": 0,
                          "findings": [], "errors": [str(error)]})
    return sites


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--fleet", action="store_true")
    group.add_argument("--root", type=Path, help="Local fixture or explicit offline site root")
    args = parser.parse_args()
    try:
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
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        code = 2
        report = {"status": "INCOMPLETE", "errors": [str(error)]}
    print(json.dumps(report))
    if code:
        print("WordPress security scan requires review: arunj@manifestfts.com", file=sys.stderr)
    return code


if __name__ == "__main__":
    sys.exit(main())
