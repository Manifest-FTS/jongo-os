#!/usr/bin/env python3
"""Push the backup watchdog's result to the external dead-man monitor.

Runs as ExecStopPost of jongo-backup-watchdog.service, so it runs after every
watchdog attempt, including crashes and timeouts. systemd provides
SERVICE_RESULT, EXIT_CODE and EXIT_STATUS. A clean run pushes "up"; anything
else pushes "down" so the monitor alerts at once. If the timer stops, the host
goes down or this script cannot run, no push arrives and the monitor alerts on
the missed heartbeat instead.

The push URL (JONGO_BACKUP_KUMA_PUSH_URL) holds a secret token: never log it.
This script always exits 0 so it cannot change the watchdog unit's result.
"""

import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request


def status_for(env):
    result = env.get("SERVICE_RESULT", "")
    code = env.get("EXIT_CODE", "")
    status = env.get("EXIT_STATUS", "")
    if result == "success":
        return "up", "Backup watchdog ran successfully"
    detail = ", ".join(part for part in (
        f"result={result or 'unknown'}",
        f"exit={code}" if code else "",
        f"status={status}" if status else "",
    ) if part)
    return "down", f"Backup watchdog failed ({detail})"


def push_url(base, status, message):
    parts = urllib.parse.urlsplit(base)
    if parts.scheme != "https" or not parts.netloc or "/api/push/" not in parts.path:
        raise ValueError("JONGO_BACKUP_KUMA_PUSH_URL must be an https Uptime Kuma push URL")
    query = urllib.parse.urlencode({"status": status, "msg": message[:200], "ping": ""})
    return urllib.parse.urlunsplit((parts.scheme, parts.netloc, parts.path, query, ""))


def push(url, opener=urllib.request.urlopen, attempts=3, delay=5):
    last = "no attempt"
    for attempt in range(attempts):
        try:
            with opener(urllib.request.Request(url, headers={"User-Agent": "jongo-backup-heartbeat"}),
                        timeout=15) as response:
                body = response.read(2000).decode("utf-8", "replace")
                if response.status == 200 and '"ok":true' in body.replace(" ", ""):
                    return True, "accepted"
                last = f"HTTP {response.status}"
        except urllib.error.HTTPError as error:
            last = f"HTTP {error.code}"
        except (urllib.error.URLError, OSError) as error:
            last = type(error).__name__
        if attempt + 1 < attempts:
            time.sleep(delay)
    return False, last


def main(env=os.environ):
    base = env.get("JONGO_BACKUP_KUMA_PUSH_URL", "").strip()
    if not base:
        print("Backup heartbeat: JONGO_BACKUP_KUMA_PUSH_URL is not set; nothing pushed", file=sys.stderr)
        return 0
    status, message = status_for(env)
    try:
        ok, detail = push(push_url(base, status, message))
    except ValueError as error:
        print(f"Backup heartbeat: {error}", file=sys.stderr)
        return 0
    print(f"Backup heartbeat: pushed {status} ({detail})" if ok
          else f"Backup heartbeat: push of {status} failed ({detail})", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
