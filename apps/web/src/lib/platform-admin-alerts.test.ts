import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const m = vi.hoisted(() => ({
  findUsers: vi.fn(),
  createMany: vi.fn(),
  findPrefs: vi.fn(),
  send: vi.fn()
}));
vi.mock("./db", () => ({
  getDb: async () => ({
    user: { findMany: m.findUsers },
    notification: { createMany: m.createMany },
    userProfileSettings: { findMany: m.findPrefs }
  })
}));
vi.mock("./email", () => ({ sendTransactionalEmail: m.send }));
import { notifyPlatformAdmins, resolvePlatformAdminRecipients } from "./platform-admin-alerts";

beforeEach(() => {
  vi.clearAllMocks();
  vi.stubEnv("BOOTSTRAP_ADMIN_EMAIL", "Owner@Example.com");
  m.findUsers.mockResolvedValue([
    { id: "u1", email: "owner@example.com" },
    { id: "u2", email: "reviewer@example.com" },
    { id: "u2", email: "reviewer@example.com" },
    { id: "u3", email: null }
  ]);
  m.createMany.mockResolvedValue({ count: 2 });
  m.findPrefs.mockResolvedValue([{ userId: "u2", emailNotificationsEnabled: false }]);
  m.send.mockResolvedValue({ sent: true, provider: "smtp2go" });
});
afterEach(() => vi.unstubAllEnvs());

describe("platform admin alerts", () => {
  it("resolves admins by role, grant or bootstrap email and drops duplicates or missing emails", async () => {
    expect(await resolvePlatformAdminRecipients()).toEqual([
      { userId: "u1", email: "owner@example.com" },
      { userId: "u2", email: "reviewer@example.com" }
    ]);
    const where = m.findUsers.mock.calls[0][0].where;
    expect(where.deletedAt).toBeNull();
    expect(where.OR).toEqual([
      { role: { in: ["super_admin", "admin"] } },
      { platformAdminGrant: { isNot: null } },
      { email: { equals: "owner@example.com", mode: "insensitive" } }
    ]);
  });

  it("creates in-app alerts for every admin and emails only those who did not opt out", async () => {
    const result = await notifyPlatformAdmins({
      subject: "WordPress malware contained",
      message: "**Done.** Review https://github.com/example/pr",
      tone: "warning",
      rows: [{ label: "Quarantined", value: "976 files" }],
      actionLinkLabel: "Open PR",
      actionLinkUrl: "https://github.com/example/pr"
    });
    expect(m.createMany.mock.calls[0][0].data.map((row: any) => row.userId)).toEqual(["u1", "u2"]);
    expect(m.send).toHaveBeenCalledTimes(1);
    const email = m.send.mock.calls[0][0];
    expect(email.to).toBe("owner@example.com");
    expect(email.html).toContain("Jongo platform admin");
    expect(email.text).toContain("Quarantined: 976 files");
    expect(email.text).toContain("Open PR: https://github.com/example/pr");
    expect(result).toMatchObject({ recipientCount: 2, inAppCreated: 2, emailSentCount: 1, emailSkippedCount: 1 });
  });

  it("never throws when the transport or database fails", async () => {
    m.send.mockRejectedValue(new Error("smtp down"));
    m.createMany.mockRejectedValue(new Error("db down"));
    m.findPrefs.mockResolvedValue([]);
    const result = await notifyPlatformAdmins({ subject: "s", message: "m" });
    expect(result).toMatchObject({ inAppCreated: 0, emailSentCount: 0, emailFailedCount: 2 });
    expect(result.error).toContain("db down");
  });
});
