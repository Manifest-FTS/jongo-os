import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { createHmac } from "crypto";

const m = vi.hoisted(() => ({ processScanReport: vi.fn() }));
vi.mock("@/services/security/SecurityService", () => ({
  SecurityService: class {
    processScanReport = m.processScanReport;
  }
}));
import { POST } from "./route";

const secret = "test-only-scanner-secret";
const payload = () => ({
  resourceId: "site-1",
  resourceType: "site",
  environment: "production",
  scanner: "clamav",
  scanType: "malware",
  startTime: new Date().toISOString(),
  endTime: new Date().toISOString(),
  filesScanned: 10,
  findings: [],
  status: "COMPLETED",
  timestamp: Date.now()
});
const request = (value: unknown, signature?: string, signingSecret = secret) => {
  const body = typeof value === "string" ? value : JSON.stringify(value);
  return new Request("http://localhost/api/internal/v1/security/scan-report", {
    method: "POST",
    body,
    headers: { "X-Scanner-Signature": signature ?? createHmac("sha256", signingSecret).update(body).digest("hex") }
  });
};

beforeEach(() => {
  vi.clearAllMocks();
  vi.stubEnv("SCANNER_HMAC_SECRET", secret);
  m.processScanReport.mockResolvedValue(undefined);
});
afterEach(() => vi.unstubAllEnvs());

describe("scan report authentication and input validation", () => {
  it("fails closed without a configured secret", async () => {
    vi.stubEnv("SCANNER_HMAC_SECRET", "");
    const response = await POST(request(payload(), undefined, "dev-secret-key-change-me"));
    expect(response.status).toBe(503);
    expect(m.processScanReport).not.toHaveBeenCalled();
  });

  it.each(["short", "g".repeat(64), "0".repeat(64)])("rejects malformed or invalid signatures: %s", async signature => {
    expect((await POST(request(payload(), signature))).status).toBe(401);
    expect(m.processScanReport).not.toHaveBeenCalled();
  });

  it.each([-360_000, 360_000])("rejects expired and far-future timestamps: %s", async offset => {
    expect((await POST(request({ ...payload(), timestamp: Date.now() + offset }))).status).toBe(401);
    expect(m.processScanReport).not.toHaveBeenCalled();
  });

  it.each(["not-json", { timestamp: Date.now() }, { ...payload(), filesScanned: -1 },
    { ...payload(), findings: [{ severity: "INVALID" }] },
    { ...payload(), findings: [{ severity: { toString: "not-a-function" } }] }])("rejects invalid signed payloads", async value => {
    expect((await POST(request(value))).status).toBe(400);
    expect(m.processScanReport).not.toHaveBeenCalled();
  });

  it("processes valid signed completed and failed reports", async () => {
    expect((await POST(request(payload()))).status).toBe(200);
    expect((await POST(request({ ...payload(), status: "FAILED", errorDetails: "Engine unavailable" }))).status).toBe(200);
    expect(m.processScanReport).toHaveBeenCalledTimes(2);
  });

  it("bounds actual streamed bytes despite a misleading Content-Length", async () => {
    const req = request("x".repeat(2 * 1024 * 1024 + 1));
    req.headers.set("Content-Length", "1");
    expect((await POST(req)).status).toBe(413);
    expect(m.processScanReport).not.toHaveBeenCalled();
  });

  it("accepts a valid signed report at the exact two MiB boundary", async () => {
    const value = { ...payload(), padding: "" };
    value.padding = "x".repeat(2 * 1024 * 1024 - Buffer.byteLength(JSON.stringify(value)));
    expect((await POST(request(value))).status).toBe(200);
    expect(m.processScanReport).toHaveBeenCalledOnce();
  });
});
