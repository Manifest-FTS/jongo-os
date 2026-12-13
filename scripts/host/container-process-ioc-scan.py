#!/usr/bin/env python3
"""Read-only scan of host and container processes for cryptominer/backdoor IOCs.

Covers what the WordPress file scans cannot see: running payloads inside any
container (Next.js, Node, WordPress, databases). It found the 2026-12-13
millenion-fitness compromise pattern (React2Shell RCE -> memfd miner disguised
as redis-server, tor in /var/lib/.kworkerd, fake [kworker] watchdog in /var/tmp).

Rules (metadata only, nothing is executed or modified):
- memfd_exe:           binary runs from an anonymous memfd
- tmp_exe:             binary runs from /tmp, /var/tmp, /dev/shm or /run/shm
- hidden_system_dir:   binary runs from a dot-directory under a system path
- kthread_masquerade:  process claims to be a kernel thread ([kworker/...]) but has an executable
- miner_name:          executable or command name matches known miner/botnet tooling
- tor_in_container:    a tor binary is running inside an app container

Prints one JSON line per run. With --alert, new findings (not alerted before)
are sent to Jongo platform admins through wordpress-security-notify.py.
Exit codes: 0 clean, 3 findings, 2 scan error.
"""

import argparse
import datetime
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path


STATE = Path("/var/lib/jongo/process-ioc-alerted.json")
NOTIFY = Path("/usr/local/lib/jongo/wordpress-security-notify.py")
POLICY_URL = "https://github.com/Manifest-FTS/jongo-os/blob/main/docs/wordpress-security-policy.md"

TMP_PREFIXES = ("/tmp/", "/var/tmp/", "/dev/shm/", "/run/shm/")
SYSTEM_ROOTS = ("/var/", "/usr/", "/etc/", "/lib/", "/lib64/", "/opt/", "/bin/", "/sbin/", "/boot/", "/dev/", "/run/", "/srv/")
MINER_RE = re.compile(
    r"xmrig|xmr-stak|kdevtmpfsi|kinsing|minerd|cpuminer|nbminer|lolminer|t-rex|kworkerd|c3pool|supportxmr|stratum\+",
    re.IGNORECASE)
CONTAINER_RE = re.compile(r"(?:docker[-/]|/docker/)([0-9a-f]{64})")


def classify(exe, cmdline, comm, in_container):
    """Return the IOC rule names matched by one process."""
    rules = []
    if exe.startswith("/memfd:"):
        rules.append("memfd_exe")
    if exe.startswith(TMP_PREFIXES):
        rules.append("tmp_exe")
    dirs = exe.split("/")[1:-1]
    if exe.startswith(SYSTEM_ROOTS) and any(d.startswith(".") for d in dirs):
        rules.append("hidden_system_dir")
    first = cmdline.split(" ", 1)[0] if cmdline else ""
    if first.startswith("[") or comm.startswith("kworker") or cmdline.startswith("kworker"):
        rules.append("kthread_masquerade")
    names = " ".join([os.path.basename(exe.replace(" (deleted)", "")), comm, first])
    if MINER_RE.search(names) or MINER_RE.search(exe):
        rules.append("miner_name")
    if in_container and os.path.basename(exe.replace(" (deleted)", "")) == "tor":
        rules.append("tor_in_container")
    return rules


def read(path):
    try:
        return Path(path).read_bytes()
    except OSError:
        return None


def container_names():
    out = subprocess.run(["docker", "ps", "--no-trunc", "--format", "{{.ID}} {{.Names}}"],
                         capture_output=True, text=True, check=True, timeout=60).stdout
    return dict(line.split(" ", 1) for line in out.splitlines() if " " in line)


def scan(proc=Path("/proc")):
    names = container_names()
    findings = []
    for entry in proc.iterdir():
        if not entry.name.isdigit():
            continue
        try:
            exe = os.readlink(entry / "exe")
        except OSError:
            continue  # kernel thread or exited
        raw = read(entry / "cmdline") or b""
        cmdline = raw.replace(b"\0", b" ").decode("utf-8", "replace").strip()[:200]
        comm = (read(entry / "comm") or b"").decode("utf-8", "replace").strip()
        match = CONTAINER_RE.search((read(entry / "cgroup") or b"").decode("utf-8", "replace"))
        container = names.get(match.group(1), match.group(1)[:12]) if match else None
        rules = classify(exe, cmdline, comm, container is not None)
        if rules:
            findings.append({"pid": int(entry.name), "container": container or "host",
                             "exe": exe, "cmdline": cmdline, "rules": rules})
    return findings


def fingerprint(finding):
    return f"{finding['container']}|{finding['exe']}|{','.join(finding['rules'])}"


def build_alert(findings, host):
    lines = [f"• **{f['container']}**: {', '.join(f['rules'])} (`{f['exe']}`, pid {f['pid']})" for f in findings[:20]]
    message = (
        f"The process IOC scan on **{host}** found running processes that match cryptominer or backdoor "
        "patterns. This usually means an application in that container was remotely exploited.\n\n"
        "**Findings**\n" + "\n".join(lines) + "\n\n"
        "**Next steps**\n"
        "1. Preserve evidence: copy the binaries from /proc/<pid>/exe, note network connections (`nsenter -t <pid> -n ss -tnp`).\n"
        "2. Contain: kill the watchdog first, then the payloads; block the remote IPs in DOCKER-USER.\n"
        "3. Find and patch the entry point (framework/CVE), then redeploy the app so the container filesystem is rebuilt.\n"
        "4. Rotate every secret in that container's environment.\n"
        "Follow the container compromise section of the WordPress security policy.")
    return {"subject": f"Running malware detected on {host}", "message": message, "tone": "critical",
            "badgeLabel": "Security", "actionLinkLabel": "Open response policy", "actionLinkUrl": POLICY_URL}


def alert(findings, service_uuid, host):
    try:
        seen = set(json.loads(STATE.read_text()))
    except (OSError, ValueError):
        seen = set()
    new = [f for f in findings if fingerprint(f) not in seen]
    if not new:
        return 0
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as handle:
        json.dump(build_alert(new, host), handle)
    try:
        result = subprocess.run([sys.executable, str(NOTIFY), "--service-uuid", service_uuid,
                                 "--payload-file", handle.name], timeout=300)
    finally:
        os.unlink(handle.name)
    if result.returncode == 0:
        STATE.parent.mkdir(parents=True, exist_ok=True)
        STATE.write_text(json.dumps(sorted(seen | {fingerprint(f) for f in new})))
    return result.returncode


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--alert", action="store_true", help="notify Jongo platform admins about new findings")
    parser.add_argument("--service-uuid", default=os.environ.get("JONGO_SERVICE_UUID", ""))
    args = parser.parse_args()
    host = os.uname().nodename
    record = {"ts": datetime.datetime.now(datetime.timezone.utc).isoformat(), "host": host}
    try:
        findings = scan()
    except (OSError, subprocess.SubprocessError) as error:
        record.update(status="error", error=str(error))
        print(json.dumps(record), flush=True)
        return 2
    record.update(status="findings" if findings else "ok", findings=findings)
    print(json.dumps(record), flush=True)
    if findings and args.alert:
        if not args.service_uuid:
            print("no --service-uuid / JONGO_SERVICE_UUID for alerting", file=sys.stderr)
            return 2
        if alert(findings, args.service_uuid, host) != 0:
            print("admin alert failed", file=sys.stderr)
            return 2
    return 3 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
