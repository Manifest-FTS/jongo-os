import { beforeEach, describe, expect, it, vi } from "vitest";

const m = vi.hoisted(() => ({ create: vi.fn(), site: vi.fn(), dispatch: vi.fn() }));
vi.mock("@/lib/db", () => ({
  db: { securityScanResult: { create: m.create }, site: { findUnique: m.site } }
}));
vi.mock("../notifications/NotificationService", () => ({
  NotificationService: class {
    dispatchToOrganization = m.dispatch;
  }
}));
import { SecurityService, type ScanReportPayload } from "./SecurityService";

const report: ScanReportPayload = {
  resourceId: "site-1", resourceType: "site", environment: "production",
  scanner: "clamav", scanType: "malware", startTime: "2026-12-11T12:00:00Z",
  endTime: "2026-12-11T12:01:00Z", filesScanned: 0, findings: [],
  status: "FAILED", errorDetails: "Engine unavailable", timestamp: Date.now()
};
beforeEach(() => {
  vi.clearAllMocks();
  m.create.mockResolvedValue({ id: "scan-1" });
  m.site.mockResolvedValue({ organizationId: "org-1" });
  m.dispatch.mockResolvedValue(undefined);
});

describe("failed scan notification", () => {
  it("alerts the site organization even when a failed scan has no findings", async () => {
    await new SecurityService().processScanReport(report);
    expect(m.dispatch).toHaveBeenCalledWith("org-1", expect.objectContaining({
      severity: "HIGH", title: "Security scan failed in production environment",
      metadata: expect.objectContaining({ status: "FAILED", scanId: "scan-1" })
    }));
  });

  it("does not send a security alert for a completed no-finding report", async () => {
    await new SecurityService().processScanReport({ ...report, status: "COMPLETED", errorDetails: undefined });
    expect(m.create).toHaveBeenCalledOnce();
    expect(m.dispatch).not.toHaveBeenCalled();
  });
});
