#!/bin/bash
set -euo pipefail

SITE_ID=""
ENV="production"
TARGET_DIR="/var/www/html"

while [[ "$#" -gt 0 ]]; do
    case $1 in
        --site-id) SITE_ID="${2:?Missing --site-id value}"; shift ;;
        --env) ENV="${2:?Missing --env value}"; shift ;;
        --target-dir) TARGET_DIR="${2:?Missing --target-dir value}"; shift ;;
        *) echo "Unknown parameter passed: $1"; exit 1 ;;
    esac
    shift
done

if [[ -z "$SITE_ID" || -z "${JONGO_OS_API_URL:-}" || -z "${SCANNER_HMAC_SECRET:-}" ]]; then
    echo "Missing required environment variables or arguments."
    exit 1
fi

for tool in python3 curl timeout; do
    command -v "$tool" >/dev/null || { echo "Required tool is unavailable: $tool" >&2; exit 2; }
done
OUTPUT=$(mktemp)
ERRORS=$(mktemp)
trap 'rm -f "$OUTPUT" "$ERRORS"' EXIT
export SITE_ID ENV
export START_TIME
START_TIME=$(date -u +"%Y-%m-%dT%H:%M:%SZ")
SCAN_EXIT=0
timeout --signal=TERM --kill-after=10s 1800s clamscan -r --infected \
    --follow-dir-symlinks=0 --follow-file-symlinks=0 \
    --alert-exceeds-max=yes "$TARGET_DIR" >"$OUTPUT" 2>"$ERRORS" || SCAN_EXIT=$?
SCANNER_VERSION=""
if SCANNER_VERSION=$(timeout --signal=TERM --kill-after=5s 30s clamscan --version 2>>"$ERRORS"); then
    export SCANNER_VERSION
else
    echo "Could not determine ClamAV definition version." >>"$ERRORS"
    export SCANNER_VERSION
fi

JSON_PAYLOAD=$(python3 - "$OUTPUT" "$ERRORS" "$SCAN_EXIT" <<'PY'
import datetime
import json
import os
import pathlib
import re
import sys
import time

output = pathlib.Path(sys.argv[1]).read_text()
errors = pathlib.Path(sys.argv[2]).read_text().strip()
code = int(sys.argv[3])
findings = []
limits = []
for line in output.splitlines():
    found = re.fullmatch(r"(.+): (.+) FOUND", line)
    if found:
        path, signature = found.groups()
        if signature.startswith("Heuristics.Limits.Exceeded."):
            limits.append(line)
        else:
            findings.append({"path": path, "signature": signature,
                             "severity": "HIGH", "actionTaken": "LOGGED"})
summary = re.search(r"(?m)^Scanned files:\s*(\d+)\s*$", output)
version = os.environ["SCANNER_VERSION"]
version_match = re.fullmatch(r"ClamAV [^/]+/\d+/(.+)", version)
freshness_error = ""
if version_match:
    try:
        updated = datetime.datetime.strptime(version_match[1], "%a %b %d %H:%M:%S %Y").replace(tzinfo=datetime.timezone.utc)
        age = (datetime.datetime.now(datetime.timezone.utc) - updated).total_seconds()
        if age < -300 or age > 48 * 3600:
            freshness_error = "ClamAV definitions are stale or future-dated."
    except ValueError:
        freshness_error = "ClamAV definition timestamp is invalid."
else:
    freshness_error = "ClamAV definition timestamp is unavailable."
errors = "\n".join(item for item in [errors, freshness_error] if item)
failed = code not in (0, 1) or summary is None or bool(errors) or bool(limits)
if code == 1 and not findings and not limits:
    failed = True
payload = {
    "resourceId": os.environ["SITE_ID"], "resourceType": "site",
    "environment": os.environ["ENV"], "scanner": "clamav", "scanType": "malware",
    "scannerMeta": {"engineVersion": version},
    "startTime": os.environ["START_TIME"],
    "endTime": datetime.datetime.now(datetime.timezone.utc).isoformat(),
    "filesScanned": int(summary[1]) if summary else 0,
    "findings": findings, "status": "FAILED" if failed else "COMPLETED",
    "timestamp": int(time.time() * 1000)
}
if failed:
    payload["errorDetails"] = errors or "\n".join(limits) or f"ClamAV incomplete; exit {code}"
print(json.dumps(payload), end="")
PY
)
SIGNATURE=$(printf '%s' "$JSON_PAYLOAD" | python3 -c 'import hashlib,hmac,os,sys; print(hmac.new(os.environ["SCANNER_HMAC_SECRET"].encode(), sys.stdin.buffer.read(), hashlib.sha256).hexdigest())')
REPLY=$(curl --fail-with-body --show-error --silent --connect-timeout 15 --max-time 60 \
     -X POST "$JONGO_OS_API_URL/api/internal/v1/security/scan-report" \
     -H "Content-Type: application/json" \
     -H "X-Scanner-Signature: $SIGNATURE" \
     --data-binary "$JSON_PAYLOAD")
python3 -c 'import json,sys; p=json.load(sys.stdin); sys.exit(0 if isinstance(p,dict) and p.get("success") is True else "Scan report was not acknowledged")' <<<"$REPLY"

if [[ "$(python3 -c 'import json,sys; print(json.load(sys.stdin)["status"])' <<<"$JSON_PAYLOAD")" == FAILED ]]; then
    echo "Incomplete scan reported; review is required." >&2
    exit 2
fi
echo "Scan reported; detections require review."
exit "$SCAN_EXIT"
