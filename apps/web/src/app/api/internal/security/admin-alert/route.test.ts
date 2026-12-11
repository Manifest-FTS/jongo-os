import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const m = vi.hoisted(() => ({ notify: vi.fn() }));
vi.mock("@/lib/platform-admin-alerts", () => ({ notifyPlatformAdmins: m.notify }));
import { POST } from "./route";

const token = "test-only-ops-token";
const request = (body: unknown, headers: Record<string, string> = {}, host = "127.0.0.1:3000") =>
  new Request(`http://${host}/api/internal/security/admin-alert`, {
    method: "POST",
    body: typeof body === "string" ? body : JSON.stringify(body),
    headers: { authorization: `Bearer ${token}`, host, ...headers }
  });
const valid = { subject: "IOC scan found 2 files", message: "Review the manifest.", tone: "danger" };

beforeEach(() => {
  vi.clearAllMocks();
  vi.stubEnv("BACKUP_RECONCILE_TOKEN", token);
  vi.stubEnv("OPS_TOKEN_ALLOW_REMOTE", "");
  m.notify.mockResolvedValue({ recipientCount: 2, inAppCreated: 2, emailSentCount: 2, emailFailedCount: 0, emailSkippedCount: 0 });
});
afterEach(() => vi.unstubAllEnvs());

describe("admin alert route", () => {
  it("rejects a wrong token and proxied requests even with the right token", async () => {
    expect((await POST(request(valid, { authorization: "Bearer nope" }))).status).toBe(401);
    expect((await POST(request(valid, { "x-real-ip": "203.0.113.9" }))).status).toBe(401);
    expect((await POST(request(valid, {}, "jongo.example.com"))).status).toBe(401);
    expect(m.notify).not.toHaveBeenCalled();
  });

  it.each([
    "not-json",
    [],
    { message: "missing subject" },
    { ...valid, rows: [{ label: "only label" }] },
    { ...valid, callout: { title: "no body" } }
  ])("rejects invalid payloads: %j", async (body) => {
    expect((await POST(request(body))).status).toBe(400);
    expect(m.notify).not.toHaveBeenCalled();
  });

  it("notifies platform admins and drops non-https action links", async () => {
    const response = await POST(
      request({ ...valid, rows: [{ label: "Files", value: "2" }], actionLinkLabel: "Open", actionLinkUrl: "javascript:alert(1)" })
    );
    expect(response.status).toBe(200);
    expect(m.notify).toHaveBeenCalledWith(
      expect.objectContaining({ subject: valid.subject, tone: "danger", rows: [{ label: "Files", value: "2" }], actionLinkUrl: undefined })
    );
  });

  it("returns 502 when nothing was delivered so the host notifier can fall back", async () => {
    m.notify.mockResolvedValue({ recipientCount: 0, inAppCreated: 0, emailSentCount: 0, emailFailedCount: 0, emailSkippedCount: 0 });
    expect((await POST(request(valid))).status).toBe(502);
  });
});
