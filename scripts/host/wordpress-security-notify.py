#!/usr/bin/env python3
"""Alert Jongo platform admins about WordPress fleet security events.

The alert goes through Jongo's own admin notification flow
(POST /api/internal/security/admin-alert, called from inside the Jongo
container on 127.0.0.1 with the container's machine token). Jongo resolves the
recipients from its platform admins, creates in-app notifications and sends
the branded email. Nobody is hardcoded here.

If that route is unavailable (not deployed yet, app down), the same container
sends a plain-text fallback email to the platform admins resolved from the
Jongo database, so a scan failure is never silent.

Two alert types:
- Scheduled scan alerts (default): statuses, counts, rule names, site IDs and
  standard triage next steps.
- Incident summaries (--payload-file): an operator-written account of what was
  done, current status and next steps for the reviewer.
Neither may contain file contents, payloads, credentials or customer content.

Usage:
  wordpress-security-notify.py --service-uuid UUID            # latest scan results
  wordpress-security-notify.py --service-uuid UUID --payload-file summary.json
  add --dry-run to print the payload without sending.
"""

import argparse
import collections
import json
import re
import subprocess
import sys
from pathlib import Path


IOC_LOG = Path("/var/log/jongo-wordpress-security-scan.jsonl")
AV_LOG = Path("/var/log/jongo-wordpress-antivirus-scan.jsonl")
POLICY_URL = "https://github.com/Manifest-FTS/jongo-os/blob/main/docs/wordpress-security-policy.md"

NODE_SCRIPT = r"""
const readStdin = () => new Promise(resolve => {
  let input = "";
  process.stdin.setEncoding("utf8");
  process.stdin.on("data", chunk => { input += chunk; });
  process.stdin.on("end", () => resolve(input));
});

function plain(text) {
  return text.replace(/\*\*(.+?)\*\*/g, "$1").replace(/\*(.+?)\*/g, "$1")
    .replace(/\[([^\]]+)\]\((https?:[^)]+)\)/g, "$1 ($2)");
}

async function viaJongo(payload) {
  const token = (process.env.BACKUP_RECONCILE_TOKEN || process.env.OWNERSHIP_SYNC_TOKEN || "").trim();
  if (!token) return { ok: false, error: "no machine token in container" };
  try {
    const response = await fetch(`http://127.0.0.1:${process.env.PORT || 3000}/api/internal/security/admin-alert`, {
      method: "POST",
      redirect: "manual",
      headers: { authorization: `Bearer ${token}`, "content-type": "application/json" },
      body: JSON.stringify(payload),
      signal: AbortSignal.timeout(90000)
    });
    const body = await response.json().catch(() => null);
    if (response.ok && body && (body.inAppCreated > 0 || body.emailSentCount > 0)) return { ok: true, body };
    return { ok: false, error: `admin-alert route HTTP ${response.status}` };
  } catch (error) {
    return { ok: false, error: error.message };
  }
}

async function viaFallbackEmail(payload) {
  if (!process.env.SMTP2GO_API_KEY || !process.env.SMTP_FROM) throw new Error("SMTP2GO is not configured");
  const { PrismaClient } = require("@prisma/client");
  const db = new PrismaClient();
  try {
    const seed = (process.env.BOOTSTRAP_ADMIN_EMAIL || "").trim().toLowerCase();
    const admins = await db.user.findMany({
      where: {
        deletedAt: null,
        OR: [
          { role: { in: ["super_admin", "admin"] } },
          { platformAdminGrant: { isNot: null } },
          ...(seed ? [{ email: { equals: seed, mode: "insensitive" } }] : [])
        ]
      },
      select: { email: true }
    });
    const to = [...new Set(admins.map(a => (a.email || "").trim()).filter(Boolean))];
    if (!to.length) throw new Error("no platform admins found");
    const lines = [plain(payload.message)];
    if (payload.rows?.length) lines.push(payload.rows.map(r => `${r.label}: ${r.value}`).join("\n"));
    if (payload.callout) lines.push([payload.callout.title, payload.callout.body].filter(Boolean).join("\n"));
    if (payload.actionLinkUrl) lines.push(`${payload.actionLinkLabel || "Details"}: ${payload.actionLinkUrl}`);
    lines.push("Sent by the host fallback because Jongo's admin alert route was unavailable.");
    let sent = 0;
    for (const address of to) {
      const response = await fetch("https://api.smtp2go.com/v3/email/send", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          api_key: process.env.SMTP2GO_API_KEY,
          to: [address],
          sender: process.env.SMTP_FROM_NAME ? `${process.env.SMTP_FROM_NAME} <${process.env.SMTP_FROM}>` : process.env.SMTP_FROM,
          subject: payload.subject,
          text_body: lines.join("\n\n")
        }),
        signal: AbortSignal.timeout(30000)
      });
      const body = await response.json().catch(() => null);
      if (response.ok && Number(body?.data?.succeeded ?? 0) === 1) sent += 1;
    }
    if (!sent) throw new Error("mail provider accepted no fallback emails");
    return { recipientCount: to.length, emailSentCount: sent };
  } finally {
    await db.$disconnect().catch(() => undefined);
  }
}

(async () => {
  const payload = JSON.parse(await readStdin());
  const primary = await viaJongo(payload);
  if (primary.ok) {
    console.log(JSON.stringify({ accepted: true, delivery: "jongo_admin_alert", ...primary.body }));
    return;
  }
  const fallback = await viaFallbackEmail(payload);
  console.log(JSON.stringify({ accepted: true, delivery: "fallback_email", routeError: primary.error, ...fallback }));
})().catch(error => {
  console.error(error.message);
  process.exit(1);
});
"""


def last_record(path):
    try:
        lines = [line for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
        return json.loads(lines[-1]) if lines else None
    except (OSError, ValueError):
        return None


def site_id(site):
    name = str(site.get("volume") or site.get("container") or "unknown")
    return re.sub(r"^wordpress-", "", name)[:6]


def summarize(record):
    if not record:
        return {"status": "MISSING", "timestamp": "", "findings": 0, "errors": 0, "rules": {}, "sites": [],
                "filesScanned": 0}
    rules = collections.Counter()
    flagged = []
    errors = len(record.get("errors") or [])
    for site in record.get("sites") or []:
        findings = site.get("findings") or []
        errors += len(site.get("errors") or [])
        rules.update(str(f.get("rule", "unknown")) for f in findings if isinstance(f, dict))
        if findings or site.get("errors"):
            flagged.append(site_id(site))
    return {
        "status": str(record.get("status", "UNKNOWN")),
        "timestamp": str(record.get("timestamp", "")),
        "findings": sum(rules.values()),
        "errors": errors,
        "rules": dict(rules.most_common(10)),
        "sites": sorted(set(flagged)),
        "filesScanned": record.get("filesScanned") or sum(
            int(s.get("filesScanned") or 0) for s in record.get("sites") or []),
    }


def build_scan_alert(ioc_record, av_record):
    ioc, av = summarize(ioc_record), summarize(av_record)
    found = ioc["findings"] + av["findings"]
    failed = bool(ioc["errors"] or av["errors"]) or any(
        s["status"] not in ("NO_INDICATORS", "INDICATORS_FOUND") for s in (ioc, av))
    if found:
        subject, tone = f"WordPress security scan found {found} indicator(s) - review needed", "danger"
    elif failed:
        subject, tone = "WordPress security scan failed - a failed scan is not clean", "warning"
    else:
        subject, tone = "WordPress security scan alert - review needed", "info"

    def line(name, s):
        rules = ", ".join(f"{rule} x{count}" for rule, count in s["rules"].items()) or "none"
        return (f"**{name}:** {s['status']} at {s['timestamp'] or 'unknown time'}; "
                f"{s['findings']} finding(s), {s['errors']} error(s); rules: {rules}")

    flagged = ioc["sites"] + [site for site in av["sites"] if site not in ioc["sites"]]
    message = "\n\n".join([
        "The scheduled WordPress fleet scan on the client-app host needs a platform admin to review it.",
        line("IOC scan", ioc),
        line("ClamAV scan", av),
        "**Next steps:** confirm each finding on the host before changing anything, quarantine with a "
        "manifest under /root/wordpress-incidents/, then rerun both scans. Follow the triage matrix in the "
        "WordPress security policy. Do not paste payloads into tickets, chat or email.",
    ])
    return {
        "subject": subject,
        "message": message,
        "tone": tone,
        "badgeLabel": "Security",
        "rows": [
            {"label": "Sites flagged", "value": ", ".join(flagged) or "none"},
            {"label": "Files scanned (IOC / AV)", "value": f"{ioc['filesScanned']} / {av['filesScanned']}"},
            {"label": "Host reports", "value": f"{IOC_LOG} and {AV_LOG} (root only)"},
        ],
        "callout": {"tone": tone, "title": "Metadata only",
                    "body": "No file contents, payloads, credentials or customer content are included."},
        "actionLinkLabel": "Open the WordPress security policy",
        "actionLinkUrl": POLICY_URL,
    }


def find_container(service_uuid):
    result = subprocess.run(["docker", "ps", "--format", "{{.Names}}"],
                            check=True, capture_output=True, text=True, timeout=30)
    names = [name for name in result.stdout.splitlines()
             if re.fullmatch(re.escape(service_uuid) + r"-[0-9]+", name)]
    if len(names) != 1:
        raise ValueError("Expected exactly one running Jongo production container")
    return names[0]


def send(container, payload):
    result = subprocess.run(["docker", "exec", "-i", "-w", "/app", container, "node", "-e", NODE_SCRIPT],
                            input=json.dumps(payload), capture_output=True, text=True, timeout=180)
    if result.returncode:
        raise ValueError(result.stderr.strip() or "notification script failed")
    lines = result.stdout.strip().splitlines()
    acknowledgment = json.loads(lines[-1]) if lines else None
    if not isinstance(acknowledgment, dict) or acknowledgment.get("accepted") is not True:
        raise ValueError("Notification did not return an acknowledgment")
    return acknowledgment


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--service-uuid", required=True)
    parser.add_argument("--payload-file", type=Path, help="send this alert JSON instead of the latest scan results")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    if not re.fullmatch(r"[a-z0-9]{20,40}", args.service_uuid):
        parser.error("A valid Jongo production service UUID is required")
    try:
        if args.payload_file:
            payload = json.loads(args.payload_file.read_text(encoding="utf-8"))
            if not isinstance(payload, dict) or not payload.get("subject") or not payload.get("message"):
                raise ValueError("Payload file needs subject and message")
        else:
            payload = build_scan_alert(last_record(IOC_LOG), last_record(AV_LOG))
        if args.dry_run:
            print(json.dumps(payload, indent=1))
            return 0
        print(json.dumps(send(find_container(args.service_uuid), payload)))
        return 0
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print("WordPress platform-admin notification failed: " + str(error), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
