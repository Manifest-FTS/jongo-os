#!/usr/bin/env python3
"""Verify WordPress plugins against official wordpress.org per-file checksums.

Read-only. Reports modified files and extra executable files inside plugins
that have published checksums; premium/custom plugins are listed as unverified.
Exit 0: all verifiable plugins match, 1: review required, 2: incomplete.
"""

import argparse
import hashlib
import json
from pathlib import Path
import re
import sys
import urllib.error
import urllib.request

CHECKSUM_URL = "https://downloads.wordpress.org/plugin-checksums/{slug}/{version}.json"
EXECUTABLE = re.compile(r"(?i)\.(php[0-9]*|phtml|phar|inc)$")
HEADER_VERSION = re.compile(rb"(?im)^[ \t/*#@]*Version:\s*([0-9A-Za-z.\-_]+)")


def plugin_version(plugin_dir):
    for candidate in sorted(plugin_dir.glob("*.php")):
        if candidate.is_symlink() or not candidate.is_file():
            continue
        head = candidate.read_bytes()[:8192]
        if b"Plugin Name:" in head:
            match = HEADER_VERSION.search(head)
            if match:
                return match[1].decode()
    return None


def fetch_checksums(slug, version, cache):
    key = (slug, version)
    if key not in cache:
        url = CHECKSUM_URL.format(slug=slug, version=version)
        try:
            with urllib.request.urlopen(url, timeout=30) as response:
                cache[key] = json.load(response).get("files", {})
        except urllib.error.HTTPError as error:
            if error.code != 404:
                raise
            cache[key] = None
    return cache[key]


def verify_plugin(plugin_dir, files):
    modified, extra = [], []
    for path in sorted(plugin_dir.rglob("*")):
        if path.is_symlink():
            extra.append(path.relative_to(plugin_dir).as_posix() + " (symlink)")
            continue
        if not path.is_file():
            continue
        relative = path.relative_to(plugin_dir).as_posix()
        expected = files.get(relative)
        if expected is None:
            if EXECUTABLE.search(relative):
                extra.append(relative)
            continue
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        wanted = expected.get("sha256")
        wanted = wanted if isinstance(wanted, list) else [wanted]
        if digest not in wanted:
            modified.append(relative)
    return modified, extra


def verify_site(root, cache):
    plugins_dir = root / "wp-content" / "plugins"
    report = {"verified": [], "unverified": [], "review": [], "errors": []}
    if not plugins_dir.is_dir():
        report["errors"].append("wp-content/plugins not found")
        return report
    for plugin_dir in sorted(p for p in plugins_dir.iterdir() if p.is_dir()):
        slug = plugin_dir.name
        try:
            version = plugin_version(plugin_dir)
            files = fetch_checksums(slug, version, cache) if version else None
            if not files:
                report["unverified"].append(f"{slug} {version or '?'}")
                continue
            modified, extra = verify_plugin(plugin_dir, files)
            if modified or extra:
                report["review"].append({"plugin": slug, "version": version,
                                         "modified": modified[:50], "extraExecutable": extra[:50]})
            else:
                report["verified"].append(f"{slug} {version}")
        except (OSError, ValueError, urllib.error.URLError) as error:
            report["errors"].append(f"{slug}: {error}")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("roots", nargs="+", type=Path, help="WordPress document roots")
    args = parser.parse_args()
    cache, sites, code = {}, {}, 0
    for root in args.roots:
        site = verify_site(root, cache)
        sites[str(root)] = site
        if site["errors"]:
            code = 2
        elif site["review"] and code == 0:
            code = 1
    print(json.dumps({"scope": "wordpress.org plugin checksums; premium/custom plugins unverified",
                      "reviewOwner": "Jongo platform admins", "sites": sites}, indent=1))
    return code


if __name__ == "__main__":
    sys.exit(main())
