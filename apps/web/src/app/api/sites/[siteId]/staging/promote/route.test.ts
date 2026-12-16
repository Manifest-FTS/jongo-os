import { beforeEach, expect, it, vi } from "vitest";

const mocks = vi.hoisted(() => ({
  auth: vi.fn(),
  getSiteWorkspace: vi.fn(),
  resolveSitePermissionSnapshot: vi.fn(),
  findFirst: vi.fn()
}));

vi.mock("@/lib/auth.config", () => ({ auth: mocks.auth }));
vi.mock("@/lib/repositories", () => ({ getSiteWorkspace: mocks.getSiteWorkspace }));
vi.mock("@/lib/permissions", () => ({ resolveSitePermissionSnapshot: mocks.resolveSitePermissionSnapshot }));
vi.mock("@/lib/db", () => ({ db: { site: { findFirst: mocks.findFirst } } }));

import { POST } from "./route";

beforeEach(() => {
  vi.resetAllMocks();
});

it("looks up only the authorized site, even when the viewer can access sibling sites", async () => {
  const id = "11111111-1111-4111-8111-111111111111";
  mocks.auth.mockResolvedValue({ user: { id: "viewer" } });
  mocks.getSiteWorkspace.mockResolvedValue({ id });
  mocks.resolveSitePermissionSnapshot.mockResolvedValue({ canPromoteStaging: true });
  mocks.findFirst.mockResolvedValue(null);

  const response = await POST(new Request("http://localhost", {
    method: "POST",
    body: JSON.stringify({ confirmationPhrase: "PROMOTE" })
  }), { params: Promise.resolve({ siteId: "requested-site" }) });

  expect(mocks.findFirst).toHaveBeenCalledTimes(1);
  expect(mocks.findFirst).toHaveBeenCalledWith(expect.objectContaining({
    where: expect.objectContaining({ id, deletedAt: null })
  }));
  expect(response.status).toBe(404);
});
