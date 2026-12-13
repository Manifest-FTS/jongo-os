import { NextResponse } from "next/server";
import { safeEqual } from "@/lib/safe-equal";
import { opsTokenOriginAllowed } from "@/lib/ops-request";
import { readBoundedRequestBody } from "@/lib/bounded-request-body";
import type { EmailTone } from "@/lib/email-layout";

export const runtime = "nodejs";

/**
 * POST /api/internal/security/admin-alert — machine token, local requests only.
 *
 * Lets host security tooling (WordPress IOC/AV scans, incident summaries) alert
 * every Jongo platform admin through the branded in-app + email flow instead of
 * mailing a hardcoded address. The host notifier runs this from inside the
 * Jongo container against 127.0.0.1, so a leaked token is useless remotely.
 */
const MAX_BODY_BYTES = 64 * 1024;
const TONES = new Set<EmailTone>(["success", "danger", "warning", "info"]);

function hasMachineToken(request: Request): boolean {
  const provided = (request.headers.get("authorization") ?? "").replace(/^Bearer\s+/i, "").trim();
  if (!provided || !opsTokenOriginAllowed(request.headers)) return false;
  return [process.env.BACKUP_RECONCILE_TOKEN, process.env.OWNERSHIP_SYNC_TOKEN].some(
    (token) => Boolean(token?.trim()) && safeEqual(provided, token!.trim())
  );
}

function text(value: unknown, max: number): string | undefined {
  if (typeof value !== "string") return undefined;
  const trimmed = value.trim();
  return trimmed && trimmed.length <= max ? trimmed : undefined;
}

function httpsUrl(value: unknown): string | undefined {
  const raw = text(value, 2048);
  if (!raw) return undefined;
  try {
    return new URL(raw).protocol === "https:" ? raw : undefined;
  } catch {
    return undefined;
  }
}

export async function POST(request: Request) {
  if (!hasMachineToken(request)) {
    return NextResponse.json({ error: "Unauthorized" }, { status: 401 });
  }

  const read = await readBoundedRequestBody(request, MAX_BODY_BYTES);
  if (!read.ok) return NextResponse.json({ error: "Invalid body" }, { status: read.status });
  let body: Record<string, unknown>;
  try {
    const parsed = JSON.parse(read.body.toString("utf8"));
    if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) throw new Error("not an object");
    body = parsed;
  } catch {
    return NextResponse.json({ error: "Body must be a JSON object" }, { status: 400 });
  }

  const subject = text(body.subject, 200);
  const message = text(body.message, 20_000);
  if (!subject || !message) {
    return NextResponse.json({ error: "subject (max 200) and message (max 20000) are required" }, { status: 400 });
  }
  const tone = TONES.has(body.tone as EmailTone) ? (body.tone as EmailTone) : "info";

  if (body.rows !== undefined && (!Array.isArray(body.rows) || body.rows.length > 25)) {
    return NextResponse.json({ error: "rows must be an array of at most 25 items" }, { status: 400 });
  }
  const rows: { label: string; value: string }[] = [];
  for (const row of (body.rows as unknown[] | undefined) ?? []) {
    const label = text((row as any)?.label, 80);
    const value = text((row as any)?.value, 500);
    if (!label || !value) return NextResponse.json({ error: "Each row needs a label and value" }, { status: 400 });
    rows.push({ label, value });
  }

  const rawCallout = body.callout as Record<string, unknown> | undefined;
  const calloutBody = rawCallout ? text(rawCallout.body, 2000) : undefined;
  if (rawCallout && !calloutBody) return NextResponse.json({ error: "callout.body is required" }, { status: 400 });
  const callout = calloutBody
    ? {
        tone: TONES.has(rawCallout!.tone as EmailTone) ? (rawCallout!.tone as EmailTone) : tone,
        title: text(rawCallout!.title, 200),
        body: calloutBody
      }
    : undefined;

  const actionLinkUrl = httpsUrl(body.actionLinkUrl);
  const actionLinkLabel = actionLinkUrl ? text(body.actionLinkLabel, 80) : undefined;

  const { notifyPlatformAdmins } = await import("@/lib/platform-admin-alerts");
  const result = await notifyPlatformAdmins({
    subject,
    message,
    tone,
    badgeLabel: text(body.badgeLabel, 40) ?? "Security",
    rows: rows.length ? rows : undefined,
    callout,
    actionLinkLabel,
    actionLinkUrl: actionLinkLabel ? actionLinkUrl : undefined
  });

  if (result.inAppCreated === 0 && result.emailSentCount === 0) {
    console.error("[admin-alert] not delivered", result);
    return NextResponse.json(result, { status: 502 });
  }
  return NextResponse.json(result);
}
