import { NextResponse } from "next/server";
import { SecurityService, ScanReportPayload } from "@/services/security/SecurityService";
import crypto from "crypto";
import { readBoundedRequestBody } from "@/lib/bounded-request-body";

function verifySignature(payload: Buffer, signature: string, secret: string): boolean {
  if (!/^[a-fA-F0-9]{64}$/.test(signature)) return false;
  const hmac = crypto.createHmac("sha256", secret);
  hmac.update(payload);
  const expectedSignature = hmac.digest("hex");
  return crypto.timingSafeEqual(Buffer.from(signature, "hex"), Buffer.from(expectedSignature, "hex"));
}

function isScanReportPayload(value: unknown): value is ScanReportPayload {
  if (typeof value !== "object" || value === null || Array.isArray(value)) return false;
  const payload = value as Record<string, unknown>;
  const strings = ["resourceId", "resourceType", "environment", "scanner", "scanType", "startTime", "endTime"];
  if (!strings.every(key => typeof payload[key] === "string" && payload[key].length > 0)) return false;
  if (payload.status !== "COMPLETED" && payload.status !== "FAILED") return false;
  if (typeof payload.timestamp !== "number" || !Number.isFinite(payload.timestamp)) return false;
  if (typeof payload.filesScanned !== "number" || !Number.isSafeInteger(payload.filesScanned) || payload.filesScanned < 0) return false;
  if (typeof payload.startTime !== "string" || typeof payload.endTime !== "string") return false;
  const start = Date.parse(payload.startTime);
  const end = Date.parse(payload.endTime);
  if (!Number.isFinite(start) || !Number.isFinite(end) || end < start) return false;
  if (payload.jobId !== undefined && typeof payload.jobId !== "string") return false;
  if (payload.errorDetails !== undefined && typeof payload.errorDetails !== "string") return false;
  if (payload.scannerMeta !== undefined &&
      (typeof payload.scannerMeta !== "object" || payload.scannerMeta === null || Array.isArray(payload.scannerMeta))) return false;
  if (!Array.isArray(payload.findings)) return false;
  return payload.findings.every((finding: unknown) => {
    if (typeof finding !== "object" || finding === null || Array.isArray(finding)) return false;
    const item = finding as Record<string, unknown>;
    return ["path", "signature", "actionTaken"].every(key => typeof item[key] === "string") &&
      typeof item.severity === "string" &&
      ["INFO", "LOW", "MEDIUM", "HIGH", "CRITICAL"].includes(item.severity);
  });
}

export async function POST(req: Request) {
  try {
    const secret = process.env.SCANNER_HMAC_SECRET;
    if (!secret?.trim()) {
      console.error("Security scan report rejected: SCANNER_HMAC_SECRET is not configured");
      return NextResponse.json({ error: "Security scanner authentication is not configured" }, { status: 503 });
    }
    const body = await readBoundedRequestBody(req, 2 * 1024 * 1024);
    if (!body.ok) {
      return NextResponse.json(
        { error: body.status === 413 ? "Scan report body too large" : "Invalid scan report body" },
        { status: body.status }
      );
    }
    const rawBody = body.body;
    const signature = req.headers.get("X-Scanner-Signature") || "";

    if (!verifySignature(rawBody, signature, secret)) {
      return NextResponse.json({ error: "Unauthorized: Invalid signature" }, { status: 401 });
    }

    let payload: unknown;
    try {
      payload = JSON.parse(new TextDecoder("utf-8", { fatal: true }).decode(rawBody));
    } catch {
      return NextResponse.json({ error: "Invalid JSON scan report" }, { status: 400 });
    }
    if (!isScanReportPayload(payload)) {
      return NextResponse.json({ error: "Invalid scan report payload" }, { status: 400 });
    }

    // Validate timestamp TTL (prevent replay attacks > 5 minutes old)
    const MAX_TTL_MS = 5 * 60 * 1000;
    if (Math.abs(Date.now() - payload.timestamp) > MAX_TTL_MS) {
      return NextResponse.json({ error: "Unauthorized: Payload expired" }, { status: 401 });
    }

    const securityService = new SecurityService();
    await securityService.processScanReport(payload);

    return NextResponse.json({ success: true, received: true });
  } catch (error: unknown) {
    console.error("Failed to process scan report:", error);
    return NextResponse.json({ error: "Internal Server Error" }, { status: 500 });
  }
}
