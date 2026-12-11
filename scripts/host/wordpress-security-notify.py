#!/usr/bin/env python3
"""Send a metadata-only incident alert through the existing Jongo mail provider."""

import argparse
import json
import re
import subprocess
import sys


NODE_SCRIPT = r"""
(async () => {
  if (!process.env.SMTP2GO_API_KEY || !process.env.SMTP_FROM) {
    throw new Error("Existing SMTP2GO provider is not configured");
  }
  const response = await fetch("https://api.smtp2go.com/v3/email/send", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      api_key: process.env.SMTP2GO_API_KEY,
      to: ["arunj@manifestfts.com"],
      sender: process.env.SMTP_FROM,
      subject: "WordPress fleet security scan requires review",
      text_body: "A scheduled WordPress fleet security scan found indicators or failed. " +
        "Review the client-app host's jongo-wordpress-security-scan.service and " +
        "jongo-wordpress-antivirus-scan.service, and the root-only reports in " +
        "/var/log/jongo-wordpress-security-scan.jsonl and " +
        "/var/log/jongo-wordpress-antivirus-scan.jsonl. " +
        "Confirm findings before remediation; a failed scan is not clean. " +
        "No customer content, credentials, file contents or payloads are included."
    }),
    signal: AbortSignal.timeout(30000)
  });
  const payload = await response.json();
  if (!response.ok || Number(payload?.data?.succeeded ?? 0) !== 1) {
    throw new Error("Mail provider did not accept the alert; HTTP " + response.status);
  }
  console.log(JSON.stringify({ accepted: true, provider: "smtp2go_api" }));
})().catch(error => {
  console.error(error.message);
  process.exit(1);
});
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--service-uuid", required=True)
    args = parser.parse_args()
    if not re.fullmatch(r"[a-z0-9]{20,40}", args.service_uuid):
        parser.error("A valid Jongo production service UUID is required")
    try:
        result = subprocess.run(["docker", "ps", "--format", "{{.Names}}"],
                                check=True, capture_output=True, text=True, timeout=30)
        names = [name for name in result.stdout.splitlines()
                 if re.fullmatch(re.escape(args.service_uuid) + r"-[0-9]+", name)]
        if len(names) != 1:
            raise ValueError("Expected exactly one running Jongo production container")
        result = subprocess.run(["docker", "exec", "-i", names[0], "node"],
                                input=NODE_SCRIPT, capture_output=True, text=True, timeout=60)
        if result.returncode:
            print("WordPress reviewer notification failed: " + result.stderr.strip(), file=sys.stderr)
            return 2
        acknowledgment = json.loads(result.stdout)
        if not isinstance(acknowledgment, dict) or acknowledgment.get("accepted") is not True:
            raise ValueError("Notification did not return provider acknowledgment")
        print(result.stdout.strip())
        return 0
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print("WordPress reviewer notification failed: " + str(error), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
