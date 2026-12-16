import { NextResponse } from "next/server";
import { progressResponse, wantsProgress, withStep } from "@/lib/progress";
import { remedy } from "@/lib/remedies";
import { auth } from "@/lib/auth.config";
import { isPlatformAdminUser } from "@/lib/rbac";
import {
  applyCoolifyApplicationDomain,
  buildStagingSyncDryRunPlan,
  deriveCoolifyStagingDomainFromProduction,
  getCoolifyAppBackupInventory,
  destroyCoolifyApplication,
  getCoolifyAppStagingCapability,
  triggerCoolifyDeploy,
  provisionCoolifyStagingFromProduction
} from "@/lib/coolify";
import { waitForStagingCapabilityToClear } from "@/lib/staging-capability-clear";
import { writeStagingTargetPin } from "@/lib/staging-target-pin";
import { claimStagingCopyForSite } from "@/lib/staging-target-reconcile";
import {
  preserveResolvedStagingCapability,
  resolveStagingSyncReadiness
} from "@/lib/staging-capability-refresh";
import { importLinkedCoolifyProjectSites } from "@/lib/coolify-project-import";
import { getBackupReadiness, getPathPreflight } from "@/lib/deploy-guards";
import { retryOnceAfterRateLimitError } from "@/lib/rate-limit-retry";
import { getSiteWorkspace } from "@/lib/repositories";
import { StagingProvisioningPipeline } from "@/orchestration/staging";
import { safeEqual } from "@/lib/safe-equal";
import { readOnlyDenial } from "@/lib/read-only-guard";

/**
 * Relaxed discovery is for provisioning only, not promotion readiness.
 *
 * provisionCoolifyStagingFromProduction() CREATES the staging resource under
 * relaxed matching, but the route used to re-probe with strict matching. The
 * audit log shows the cost exactly: stagingCandidateCount 1,
 * stagingMatchedCandidateCount 0 — the service had just been created (POST
 * /api/v1/services -> 201) and was then invisible, so applicationUuid stayed
 * empty and BOTH the domain application and the deploy were skipped. Staging
 * came up undeployed on a generated host, every time.
 *
 */
const STAGING_MATCH = { relaxedTargetMatch: true } as const;

/**
 * Identity questions get the strict rule.
 *
 * Relaxed matching will adopt a resource whose name merely CONTAINS this app's,
 * and will adopt the only resource in a staging environment regardless of its
 * name. That is fine for showing staging that exists, and wrong for the two
 * decisions below, both of which act on the answer:
 *
 *   - "does this app already have staging?" — a false yes attaches the app to a
 *     NEIGHBOUR's staging site and then syncs production content into it, which
 *     is how adding staging for one app started showing another app's values;
 *   - "is old staging still present?" — a false yes blocks re-enable on someone
 *     else's resource.
 *
 * When strict finds nothing, staging is PROVISIONED. Creating a new staging site
 * is recoverable; writing into another client's is not.
 */
const STAGING_IDENTITY_MATCH = { relaxedTargetMatch: false } as const;

type Params = { params: Promise<{ siteId: string }> };

type StagingContentProbe = {
  checked: boolean;
  freshInstallDetected: boolean;
  checkedUrl?: string;
  finalUrl?: string;
  statusCode?: number;
  note?: string;
};

type AutoContentSyncResult = {
  attempted: boolean;
  ok: boolean;
  reason:
    | "completed"
    | "missing_config"
    | "missing_identifiers"
    | "command_failed"
    | "timed_out"
    | "not_required";
  message: string;
  responseTail?: string;
};

type CoolifyDomainSyncAttempt = {
  method: "PATCH" | "POST";
  path: string;
  body: Record<string, unknown>;
};

type CoolifyDomainSyncResult = {
  ok: boolean;
  status?: number;
  message: string;
};

function sleep(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

/**
 * Tell the app's team a staging site now exists.
 *
 * Both creation paths (adopting a staging resource Coolify already had, and
 * provisioning a new one) end here, so the email cannot be wired to one and
 * forgotten on the other. Never throws: staging is already created by this point
 * and a mail failure must not turn that into an error response.
 */
async function notifyStagingCreated(params: {
  siteDbId: string;
  stagingUrl?: string | null;
  productionUrl?: string | null;
  contentSynced: boolean;
  actorEmail?: string | null;
}): Promise<void> {
  try {
    const { notifyBackupEvent } = await import("@/lib/site-notify");
    // The client's own verified domain is THE staging link when there is one;
    // the .mfts.link address is only the fallback.
    const { primaryStagingUrl } = await import("@/lib/staging-domains");
    const stagingUrl = (await primaryStagingUrl(params.siteDbId, params.stagingUrl).catch(() => undefined)) ?? params.stagingUrl ?? null;
    const { primaryProductionUrl } = await import("@/lib/production-domains");
    const productionUrl = (await primaryProductionUrl(params.siteDbId)) ?? params.productionUrl ?? null;
    await notifyBackupEvent({
      siteId: params.siteDbId,
      event: "staging_created",
      stagingUrl,
      productionUrl,
      contentSynced: params.contentSynced,
      actorEmail: params.actorEmail ?? null
    });
  } catch (error) {
    console.error("[jongo] staging_created notification failed", error);
  }
}


function tailLines(value: string, count = 12): string {
  return value
    .split(/\r?\n/)
    .map((line) => line.trimEnd())
    .filter(Boolean)
    .slice(-count)
    .join("\n");
}

async function runAutoContentSync(params: {
  siteId: string;
  productionServiceUuid: string;
  stagingServiceUuid: string;
  stagingUrl: string;
  requestBaseUrl?: string;
  direction?: "production-to-staging" | "staging-to-production";
}): Promise<AutoContentSyncResult> {
  // Opt-in stays as before (the setting must exist); the call itself goes to
  // this app locally when the setting names this app's own endpoint.
  const automationConfigured = Boolean((process.env.STAGING_SYNC_AUTOMATION_URL || "").trim());
  const { stagingSyncAutomationUrl } = await import("@/lib/local-app-url");
  const automationUrl = automationConfigured ? stagingSyncAutomationUrl() : "";
  const token = (process.env.OWNERSHIP_SYNC_TOKEN || "").trim();

  if (!automationUrl) {
    return {
      attempted: false,
      ok: false,
      reason: "missing_config",
      message: "Automatic content sync is not configured (missing STAGING_SYNC_AUTOMATION_URL)."
    };
  }

  if (!params.productionServiceUuid || !params.stagingServiceUuid || !params.stagingUrl) {
    return {
      attempted: false,
      ok: false,
      reason: "missing_identifiers",
      message: "Automatic content sync was skipped due to missing staging/prod identifiers."
    };
  }

  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), 120_000);
  const baseUrl = params.requestBaseUrl?.trim() || process.env.APP_BASE_URL || "http://localhost:3000";

  try {
    const response = await fetch(automationUrl, {
      method: "POST",
      signal: controller.signal,
      redirect: "manual",
      headers: {
        "content-type": "application/json",
        ...(token ? { authorization: `Bearer ${token}` } : {})
      },
      body: JSON.stringify({
        siteId: params.siteId,
        productionServiceUuid: params.productionServiceUuid,
        stagingServiceUuid: params.stagingServiceUuid,
        stagingUrl: params.stagingUrl,
        direction: params.direction ?? "production-to-staging",
        appBaseUrl: baseUrl,
        mode: "apply"
      })
    });

    const responseText = await response.text();
    const responseTail = tailLines(responseText, 10);
    clearTimeout(timeout);

    if (response.status >= 300 && response.status < 400) {
      return {
        attempted: true,
        ok: false,
        reason: "command_failed",
        message: `Automatic content sync request redirected (${response.status}).`,
        responseTail: response.headers.get("location") ?? responseTail
      };
    }

    if (!response.ok) {
      return {
        attempted: true,
        ok: false,
        reason: "command_failed",
        message: `Automatic content sync request failed (${response.status}).`,
        responseTail
      };
    }

    return {
      attempted: true,
      ok: true,
      reason: "completed",
      message: "Automatic content sync completed.",
      responseTail
    };
  } catch (error) {
    clearTimeout(timeout);
    const timedOut = error instanceof Error && error.name === "AbortError";
    return {
      attempted: true,
      ok: false,
      reason: timedOut ? "timed_out" : "command_failed",
      message: timedOut ? "Automatic content sync timed out." : "Automatic content sync failed."
    };
  }
}

function hasOpsToken(req: Request): boolean {
  const configured = process.env.OWNERSHIP_SYNC_TOKEN?.trim() || "";
  const authHeader = req.headers.get("authorization") ?? "";
  const provided = authHeader.replace(/^Bearer\s+/i, "").trim();
  return Boolean(configured && provided && safeEqual(configured, provided));
}

async function runCoolifyDomainSyncAttempt(attempt: CoolifyDomainSyncAttempt): Promise<CoolifyDomainSyncResult> {
  const baseUrl = process.env.COOLIFY_API_BASE_URL?.trim();
  const token = process.env.COOLIFY_API_TOKEN?.trim();

  if (!baseUrl || !token) {
    return {
      ok: false,
      message: "Coolify API credentials are missing on this server."
    };
  }

  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), Number(process.env.COOLIFY_TIMEOUT_MS ?? 8000));

  try {
    const response = await fetch(`${baseUrl}${attempt.path}`, {
      method: attempt.method,
      cache: "no-store",
      headers: {
        Accept: "application/json",
        "Content-Type": "application/json",
        Authorization: `Bearer ${token}`
      },
      body: JSON.stringify(attempt.body),
      signal: controller.signal
    });

    if (response.ok) {
      return {
        ok: true,
        status: response.status,
        message: "Staging domains updated."
      };
    }

    let bodyMessage = "";
    try {
      const payload = await response.json() as Record<string, unknown>;
      const message = typeof payload.message === "string" ? payload.message : "";
      const errors = payload.errors ? JSON.stringify(payload.errors) : "";
      const conflicts = payload.conflicts ? JSON.stringify(payload.conflicts) : "";
      bodyMessage = [message, errors, conflicts].filter(Boolean).join(" ").trim();
    } catch {
      try {
        bodyMessage = (await response.text()).trim();
      } catch {
        bodyMessage = "";
      }
    }

    return {
      ok: false,
      status: response.status,
      message: bodyMessage || `Coolify returned HTTP ${response.status} while updating staging domains.`
    };
  } catch (error) {
    const isTimeout = error instanceof Error && error.name === "AbortError";
    return {
      ok: false,
      message: isTimeout
        ? "Coolify API timed out while updating staging domains."
        : "Could not reach the Coolify API while updating staging domains."
    };
  } finally {
    clearTimeout(timeout);
  }
}

async function resolveCoolifyServiceApplicationNames(serviceUuid: string): Promise<string[]> {
  const baseUrl = process.env.COOLIFY_API_BASE_URL?.trim();
  const token = process.env.COOLIFY_API_TOKEN?.trim();

  if (!baseUrl || !token) {
    return [];
  }

  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), Number(process.env.COOLIFY_TIMEOUT_MS ?? 8000));

  try {
    const response = await fetch(`${baseUrl}/api/v1/services/${encodeURIComponent(serviceUuid)}`, {
      method: "GET",
      cache: "no-store",
      headers: {
        Accept: "application/json",
        Authorization: `Bearer ${token}`
      },
      signal: controller.signal
    });

    if (!response.ok) {
      return [];
    }

    const payload = await response.json() as Record<string, unknown>;
    const applications = Array.isArray(payload.applications)
      ? payload.applications.filter((entry): entry is Record<string, unknown> => typeof entry === "object" && entry !== null)
      : [];
    const names = applications
      .map((application) => {
        const candidate = application.name;
        return typeof candidate === "string" ? candidate.trim() : "";
      })
      .filter((value) => value.length > 0);

    return [...new Set(names)];
  } catch {
    return [];
  } finally {
    clearTimeout(timeout);
  }
}


function isUuid(value: string): boolean {
  return /^[0-9a-f]{8}-[0-9a-f]{4}-[1-5][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i.test(value);
}

function normalizeEmail(value?: string | null): string {
  return value?.trim().toLowerCase() ?? "";
}

async function hasBootstrapGlobalAccess(session: Awaited<ReturnType<typeof auth>>): Promise<boolean> {
  return isPlatformAdminUser(session?.user?.id);
}

function buildSiteIdentityWhere(siteId: string) {
  const normalizedSiteId = decodeURIComponent(siteId).trim();

  if (!normalizedSiteId) {
    return {
      slug: siteId,
      deletedAt: null
    };
  }

  if (isUuid(normalizedSiteId)) {
    return {
      OR: [
        { id: normalizedSiteId },
        { slug: normalizedSiteId },
        { coolifyServiceUuid: normalizedSiteId },
        { coolifyServiceId: normalizedSiteId }
      ],
      deletedAt: null
    };
  }

  return {
    slug: normalizedSiteId,
    deletedAt: null
  };
}

function isPrismaSchemaMismatchError(error: unknown): boolean {
  if (!error || typeof error !== "object") {
    return false;
  }

  const e = error as { code?: string; message?: string; meta?: { message?: string } };
  const message = `${e.message ?? ""} ${e.meta?.message ?? ""}`.toLowerCase();

  return (
    e.code === "P2022" ||
    (message.includes("column") && message.includes("does not exist")) ||
    (message.includes("the column") && message.includes("does not exist"))
  );
}

async function tryAutoImportMappedCoolifySite(params: {
  db: any;
  siteId: string;
  session: Awaited<ReturnType<typeof auth>>;
  bootstrapGlobalAccess: boolean;
  authorizedByToken: boolean;
}): Promise<{ imported: boolean; resolvedIdentity?: string }> {
  const sessionUserId = params.session?.user?.id;
  const viewer = {
    userId: sessionUserId,
    email: params.session?.user?.email
  };

  const workspace = await getSiteWorkspace(params.siteId, viewer);
  if (!workspace || workspace.source !== "coolify") {
    return { imported: false };
  }

  const resolvedIdentity = workspace.coolifyServiceUuid?.trim() || workspace.id?.trim() || undefined;
  const coolifyProjectId = workspace.coolifyProjectId?.trim();
  if (!coolifyProjectId) {
    return { imported: false, resolvedIdentity };
  }

  const candidateOrg = await params.db.organization.findFirst({
    where: {
      deletedAt: null,
      OR: [
        { coolifyProjectId },
        {
          coolifyProjectLinks: {
            some: {
              coolifyProjectId,
              deletedAt: null
            }
          }
        }
      ]
    },
    select: {
      id: true,
      ownerId: true,
      collaborators: sessionUserId
        ? {
            where: {
              userId: sessionUserId,
              deletedAt: null
            },
            select: { id: true },
            take: 1
          }
        : {
            where: { deletedAt: null },
            select: { id: true },
            take: 1
          }
    }
  });

  if (!candidateOrg) {
    return { imported: false, resolvedIdentity };
  }

  const allowedByOwnership = Boolean(
    sessionUserId && (
      candidateOrg.ownerId === sessionUserId ||
      candidateOrg.collaborators.length > 0
    )
  );

  if (!params.authorizedByToken && !params.bootstrapGlobalAccess && !allowedByOwnership) {
    return { imported: false, resolvedIdentity };
  }

  try {
    await importLinkedCoolifyProjectSites(candidateOrg.id);
    return { imported: true, resolvedIdentity };
  } catch (error) {
    console.error("[staging] automatic Coolify site import failed", {
      siteId: params.siteId,
      coolifyProjectId,
      organizationId: candidateOrg.id,
      error
    });
    return { imported: false, resolvedIdentity };
  }
}

let hasCheckedTemporaryDomainColumns = false;
let temporaryDomainColumnsAvailable = false;

async function hasTemporaryDomainColumns(db: any): Promise<boolean> {
  if (hasCheckedTemporaryDomainColumns) {
    return temporaryDomainColumnsAvailable;
  }

  try {
    const columns = await db.$queryRaw<Array<{ columnName: string }>>`
      select column_name as "columnName"
      from information_schema.columns
      where table_schema = 'public'
        and table_name = 'Site'
        and column_name in ('temporaryDomainSlug', 'temporaryDomainSuffix')
    `;

    const available = new Set(columns.map((column: { columnName: string }) => column.columnName));
    temporaryDomainColumnsAvailable =
      available.has("temporaryDomainSlug") && available.has("temporaryDomainSuffix");
    hasCheckedTemporaryDomainColumns = true;
    return temporaryDomainColumnsAvailable;
  } catch {
    hasCheckedTemporaryDomainColumns = true;
    temporaryDomainColumnsAvailable = false;
    return false;
  }
}

function stagingTargetLabel(resourceKind?: string): "application" | "service" {
  return resourceKind === "service" ? "service" : "application";
}

function isLikelyWordPressInstallUrl(value?: string): boolean {
  if (!value) {
    return false;
  }

  return /\/wp-admin\/install\.php(?:[?#]|$)/i.test(value);
}

function normalizeProbeBaseUrl(url?: string): string | null {
  if (!url) {
    return null;
  }

  const trimmed = url.trim();
  if (!trimmed) {
    return null;
  }

  const withProtocol = /^https?:\/\//i.test(trimmed) ? trimmed : `https://${trimmed}`;
  try {
    return new URL(withProtocol).toString();
  } catch {
    return null;
  }
}

async function probeStagingContent(stagingUrl?: string): Promise<StagingContentProbe> {
  const normalizedBaseUrl = normalizeProbeBaseUrl(stagingUrl);
  if (!normalizedBaseUrl) {
    return {
      checked: false,
      freshInstallDetected: false,
      note: "staging_url_unavailable"
    };
  }

  const candidates = [
    normalizedBaseUrl,
    new URL("/wp-admin/install.php", normalizedBaseUrl).toString()
  ];

  for (const candidate of candidates) {
    try {
      const response = await fetch(candidate, {
        method: "GET",
        redirect: "follow",
        cache: "no-store",
        headers: {
          "user-agent": "jongo-staging-content-probe/1.0"
        }
      });

      const finalUrl = response.url;
      const freshInstallDetected =
        isLikelyWordPressInstallUrl(finalUrl) ||
        (response.status === 200 && isLikelyWordPressInstallUrl(candidate));

      return {
        checked: true,
        freshInstallDetected,
        checkedUrl: candidate,
        finalUrl,
        statusCode: response.status,
        note: freshInstallDetected ? "wordpress_install_screen_detected" : "ok"
      };
    } catch {
      // Continue to fallback probe candidate.
    }
  }

  return {
    checked: false,
    freshInstallDetected: false,
    checkedUrl: normalizedBaseUrl,
    note: "probe_failed"
  };
}

function buildStagingProbeCandidates(params: {
  preferredStagingDomain?: string;
  stagingUrl?: string;
  fqdn?: string;
}): string[] {
  const candidates = [
    params.stagingUrl,
    ...(params.fqdn ? params.fqdn.split(",").map((value) => value.trim()) : []),
    params.preferredStagingDomain
  ]
    .map((value) => value?.trim() ?? "")
    .filter(Boolean);

  return [...new Set(candidates)];
}

function toHostname(value?: string): string | undefined {
  if (!value) {
    return undefined;
  }

  const trimmed = value.trim();
  if (!trimmed) {
    return undefined;
  }

  const withProtocol = /^https?:\/\//i.test(trimmed) ? trimmed : `https://${trimmed}`;
  try {
    const parsed = new URL(withProtocol);
    return parsed.hostname.trim().toLowerCase() || undefined;
  } catch {
    return undefined;
  }
}

function extractHostList(raw?: string): string[] {
  if (!raw) {
    return [];
  }

  const hosts = raw
    .split(",")
    .map((entry) => toHostname(entry))
    .filter((entry): entry is string => Boolean(entry));

  return [...new Set(hosts)];
}

function buildPreferredDomainConvergence(params: {
  preferredStagingDomain?: string;
  capabilityFqdn?: string;
  capabilityStagingUrl?: string;
}): {
  preferredHost?: string;
  reportedHosts: string[];
  converged: boolean;
} {
  const preferredHost = toHostname(params.preferredStagingDomain);
  const reportedHosts = [...new Set([
    ...extractHostList(params.capabilityFqdn),
    ...extractHostList(params.capabilityStagingUrl)
  ])];

  return {
    preferredHost,
    reportedHosts,
    converged: preferredHost ? reportedHosts.includes(preferredHost) : true
  };
}

function mergeActionHints(primary?: string | null, secondary?: string | null): string | null {
  const first = primary?.trim();
  const second = secondary?.trim();

  if (first && second) {
    return `${first} ${second}`;
  }

  return first ?? second ?? null;
}

async function probeStagingContentAcrossCandidates(candidates: string[]): Promise<{
  probe: StagingContentProbe;
  checkedCandidates: string[];
  matchedCandidate?: string;
}> {
  const checkedCandidates: string[] = [];
  let firstCheckedProbe: StagingContentProbe | null = null;
  let firstCheckedCandidate: string | undefined;

  for (const candidate of candidates) {
    checkedCandidates.push(candidate);
    const probe = await probeStagingContent(candidate);

    if (probe.checked && !firstCheckedProbe) {
      firstCheckedProbe = probe;
      firstCheckedCandidate = candidate;
    }

    if (probe.freshInstallDetected) {
      return {
        probe,
        checkedCandidates,
        matchedCandidate: candidate
      };
    }
  }

  if (firstCheckedProbe) {
    return {
      probe: firstCheckedProbe,
      checkedCandidates,
      matchedCandidate: firstCheckedCandidate
    };
  }

  return {
    probe: {
      checked: false,
      freshInstallDetected: false,
      note: "probe_failed"
    },
    checkedCandidates
  };
}

async function recordStagingAuditLog(params: {
  organizationId: string;
  actorId?: string;
  actionType: string;
  resourceId: string;
  details: Record<string, unknown>;
  req: Request;
}) {
  const { db } = await import("@/lib/db");
  await db.auditLog.create({
    data: {
      organizationId: params.organizationId,
      actorId: params.actorId ?? null,
      action: "site_updated",
      resourceType: "site_staging",
      resourceId: params.resourceId,
      details: {
        actionType: params.actionType,
        ...params.details
      },
      ipAddress: params.req.headers.get("x-forwarded-for") ?? params.req.headers.get("x-real-ip") ?? "unknown",
      userAgent: params.req.headers.get("user-agent") ?? undefined
    }
  });
}

async function tryRecordStagingAuditLog(params: {
  organizationId: string;
  actorId?: string;
  actionType: string;
  resourceId: string;
  details: Record<string, unknown>;
  req: Request;
}) {
  try {
    await recordStagingAuditLog(params);
  } catch (error) {
    console.error("[staging] Failed to write staging audit log", {
      actionType: params.actionType,
      resourceId: params.resourceId,
      error
    });
  }
}

export async function GET(_req: Request, { params }: Params) {
  const authorizedByToken = hasOpsToken(_req);
  const session = await auth();
  const bootstrapGlobalAccess = await hasBootstrapGlobalAccess(session);
  if (!session?.user?.id && !authorizedByToken) {
    return NextResponse.json({ error: "Unauthorized" }, { status: 401 });
  }

  const { siteId } = await params;
  const { db } = await import("@/lib/db");

  const lookupWhere = (resolvedSiteId: string) => (
    authorizedByToken || bootstrapGlobalAccess
      ? {
          ...buildSiteIdentityWhere(resolvedSiteId)
        }
      : {
          AND: [buildSiteIdentityWhere(resolvedSiteId)],
          OR: [
            {
              organization: {
                deletedAt: null,
                OR: [
                  { ownerId: session!.user!.id },
                  { collaborators: { some: { userId: session!.user!.id, deletedAt: null } } }
                ]
              }
            },
            { collaborators: { some: { userId: session!.user!.id, deletedAt: null } } }
          ]
        }
  );

  let site = await db.site.findFirst({
    where: lookupWhere(siteId),
    select: {
      id: true,
      slug: true,
      name: true,
      stagingEnabled: true,
      coolifyServiceUuid: true,
      coolifyProjectId: true
    }
  });

  if (!site) {
    const importResult = await tryAutoImportMappedCoolifySite({
      db,
      siteId,
      session,
      bootstrapGlobalAccess,
      authorizedByToken
    });

    if (importResult.imported) {
      site = await db.site.findFirst({
        where: lookupWhere(siteId),
        select: {
          id: true,
          slug: true,
          name: true,
          stagingEnabled: true,
          coolifyServiceUuid: true,
          coolifyProjectId: true
        }
      });

      if (!site && importResult.resolvedIdentity) {
        site = await db.site.findFirst({
          where: lookupWhere(importResult.resolvedIdentity),
          select: {
            id: true,
            slug: true,
            name: true,
            stagingEnabled: true,
            coolifyServiceUuid: true,
            coolifyProjectId: true
          }
        });
      }
    }
  }

  if (!site) {
    return NextResponse.json({ error: "Not found or insufficient permissions" }, { status: 404 });
  }

  let temporaryDomainSlug: string | null = null;
  let temporaryDomainSuffix: string | null = null;
  if (await hasTemporaryDomainColumns(db)) {
    try {
      const temporaryDomainValues = await db.site.findUnique({
        where: { id: site.id },
        select: {
          temporaryDomainSlug: true
        }
      });
      temporaryDomainSlug = temporaryDomainValues?.temporaryDomainSlug ?? null;
    } catch (error) {
      if (!isPrismaSchemaMismatchError(error)) {
        throw error;
      }

      hasCheckedTemporaryDomainColumns = true;
      temporaryDomainColumnsAvailable = false;
    }
  }

  const appUuid = site.coolifyServiceUuid?.trim() || "";
  const projectId = site.coolifyProjectId?.trim() || undefined;

  const [stagingCapability, backupInventory] = appUuid
    ? await Promise.all([
        getCoolifyAppStagingCapability(appUuid, projectId, { relaxedTargetMatch: false }),
        getCoolifyAppBackupInventory(appUuid)
      ])
    : [null, null];

  const stagingConfigured = Boolean(site.stagingEnabled && stagingCapability?.detected && stagingCapability?.applicationUuid);
  const lastBackup = await db.siteBackup.findFirst({
    where: { siteId: site.id, status: "success" },
    orderBy: { completedAt: "desc" },
    select: { completedAt: true }
  });
  const backupReadiness = getBackupReadiness(backupInventory, appUuid || undefined, {
    lastSuccessAt: lastBackup?.completedAt ?? null
  });
  const productionToStaging = getPathPreflight("production-to-staging", backupReadiness, stagingConfigured);
  const stagingToProduction = getPathPreflight("staging-to-production", backupReadiness, stagingConfigured);
  const coolifyTelemetryUnavailable = Boolean(
    appUuid && (
      stagingCapability?.note === "fetch_error" ||
      backupInventory?.note === "fetch_error" ||
      backupInventory?.note === "backup_telemetry_unavailable"
    )
  );

  const dryRunPlan =
    stagingConfigured && appUuid && stagingCapability
      ? await buildStagingSyncDryRunPlan(appUuid, site.name ?? site.slug ?? site.id, stagingCapability)
      : null;
  const stagingContentProbe = await probeStagingContent(stagingCapability?.stagingUrl);

  const actualSyncChecks = [
    "Staging is configured and target is attached.",
    "Production-to-staging preflight is healthy.",
    "Dry-run plan resolves target, database behavior, and files behavior.",
    "Current pass scope allows real file+DB production sync testing for this resource type."
  ];

  const actualSyncBlockers: string[] = [];
  if (!stagingConfigured) {
    actualSyncBlockers.push("Staging is not fully configured.");
  }
  if (stagingCapability?.status !== "healthy") {
    actualSyncBlockers.push("Staging target is not healthy yet.");
  }
  if (productionToStaging.tone !== "healthy") {
    actualSyncBlockers.push(`Preflight is not healthy: ${productionToStaging.detail}`);
  }
  if (!dryRunPlan?.target) {
    actualSyncBlockers.push("Dry-run plan does not resolve a staging target.");
  }
  if (dryRunPlan?.databaseBehavior && dryRunPlan.databaseBehavior !== "snapshot-then-overwrite") {
    actualSyncBlockers.push(`Unexpected database behavior: ${dryRunPlan.databaseBehavior}.`);
  }
  if (dryRunPlan?.filesBehavior && dryRunPlan.filesBehavior !== "rsync-overwrite") {
    actualSyncBlockers.push(`Unexpected files behavior: ${dryRunPlan.filesBehavior}.`);
  }
  if (stagingContentProbe.freshInstallDetected) {
    actualSyncBlockers.push("Staging content still appears to be a fresh WordPress install (install.php detected). Run a production-to-staging content sync before live sync testing.");
  }
  const actualSyncReady = actualSyncBlockers.length === 0;
  const actualSyncTestReadiness = {
    ready: actualSyncReady,
    tone: (actualSyncReady ? "healthy" : "error") as "healthy" | "error",
    label: actualSyncReady ? "Ready" : "Not ready",
    summary: actualSyncReady
      ? "Prerequisites are satisfied for a controlled production file+DB sync test."
      : "Do not run live production file+DB sync testing yet.",
    blockers: actualSyncBlockers,
    checks: actualSyncChecks
  };

  const readyForSyncTesting = Boolean(
    stagingConfigured &&
    stagingCapability?.status === "healthy" &&
    !backupReadiness.locked &&
    dryRunPlan?.target &&
    actualSyncReady
  );

  const blockers: string[] = [];
  if (!site.stagingEnabled) {
    blockers.push("Staging is disabled in Jongo for this app.");
  }
  if (!appUuid) {
    blockers.push("This app isn't linked to a running site yet.");
  }
  if (site.stagingEnabled && appUuid && coolifyTelemetryUnavailable) {
    blockers.push("Couldn't reach the server to check staging just now. Staging detection may be incomplete.");
  } else if (!stagingCapability?.detected) {
    blockers.push("No staging copy is detected yet.");
  }
  if (site.stagingEnabled && stagingCapability?.detected && !stagingCapability?.applicationUuid) {
    blockers.push(`Staging environment exists but no staging ${stagingTargetLabel(stagingCapability?.resourceKind)} target is attached yet.`);
  }
  if (site.stagingEnabled && stagingCapability?.detected && stagingCapability?.applicationUuid && stagingCapability.status !== "healthy") {
    blockers.push("The staging copy is attached but not running.");
  }
  if (backupReadiness.locked) {
    blockers.push(backupReadiness.reason ?? "Backup readiness is not satisfied.");
  }
  if (stagingConfigured && dryRunPlan && !dryRunPlan.target) {
    blockers.push("Dry-run sync plan could not resolve a staging target.");
  }

  const suggestedActions: string[] = [];
  if (!site.stagingEnabled) {
    suggestedActions.push("Turn staging on. Jongo creates the staging copy automatically.");
  }
  if (site.stagingEnabled && appUuid && coolifyTelemetryUnavailable) {
    suggestedActions.push("Refresh in a minute; the server didn't answer the staging check.");
  } else if (site.stagingEnabled && appUuid && !stagingCapability?.detected) {
    suggestedActions.push("Staging is on but not detected yet. Use Try again to set it up again.");
  }
  if (site.stagingEnabled && stagingCapability?.detected && !stagingCapability?.applicationUuid) {
    const targetLabel = stagingTargetLabel(stagingCapability?.resourceKind);
    suggestedActions.push(`Use Try again so Jongo attaches a staging ${targetLabel}; sync and promote need one.`);
  }
  if (site.stagingEnabled && stagingCapability?.detected && stagingCapability?.applicationUuid && stagingCapability.status !== "healthy") {
    suggestedActions.push("Use Restart staging, then refresh this page.");
  }
  if (!appUuid) {
    suggestedActions.push("Link this app to its running site in app settings so staging can be set up.");
  }
  if (backupReadiness.locked) {
    suggestedActions.push(backupReadiness.nextStep ?? "Fix backup readiness blockers before sync testing.");
  }
  if (readyForSyncTesting) {
    suggestedActions.push("Check staging content, then promote or sync from this page.");
  }

  return NextResponse.json({
    site: {
      id: site.id,
      slug: site.slug,
      name: site.name,
      coolifyServiceUuid: site.coolifyServiceUuid,
      coolifyProjectId: site.coolifyProjectId,
      temporaryDomainSlug,
      temporaryDomainSuffix
    },
    generatedAt: new Date().toISOString(),
    stagingEnabled: site.stagingEnabled,
    stagingConfigured,
    readyForSyncTesting,
    blockers,
    suggestedActions,
    backupReadiness,
    actualSyncTestReadiness,
    preflight: {
      productionToStaging,
      stagingToProduction
    },
    stagingCapability,
    stagingContentProbe,
    dryRunPlan,
    toggleInProgress: await findActiveStagingToggle(site.id)
  });
}

const STAGING_TOGGLE_KIND = "site.staging.toggle";
/** A toggle that has run this long died with its server; it no longer blocks. */
const STAGING_TOGGLE_STALE_MS = 30 * 60 * 1000;

type ActiveStagingToggle = { operationId: string; enabled: boolean; startedAt: string };

async function findActiveStagingToggle(siteId: string): Promise<ActiveStagingToggle | null> {
  try {
    const { db } = await import("@/lib/db");
    const active = await db.operation.findFirst({
      where: { kind: STAGING_TOGGLE_KIND, resourceType: "site", resourceId: siteId, status: { in: ["queued", "running"] } },
      orderBy: { createdAt: "desc" },
      select: { id: true, input: true, createdAt: true, startedAt: true }
    });
    if (!active) return null;
    const since = active.startedAt ?? active.createdAt;
    if (Date.now() - since.getTime() > STAGING_TOGGLE_STALE_MS) return null;
    return { operationId: active.id, enabled: Boolean((active.input as { enabled?: unknown } | null)?.enabled), startedAt: since.toISOString() };
  } catch {
    return null;
  }
}

/**
 * Turn staging on or off. One change per app at a time: a second click, tab
 * or person gets "already in progress" instead of building a second copy.
 * With Accept: application/x-ndjson each step streams to the browser as it
 * happens (the work carries on if the browser leaves).
 */
export async function POST(req: Request, context: Params) {
  const readOnly = await readOnlyDenial(context);
  if (readOnly) return readOnly;
  const run = () => toggleStagingOnce(req, context);
  return wantsProgress(req) ? progressResponse(run) : run();
}

async function toggleStagingOnce(req: Request, context: Params): Promise<Response> {
  const authorizedByToken = hasOpsToken(req);
  const session = await auth();
  if (!session?.user?.id && !authorizedByToken) {
    return NextResponse.json({ error: "Unauthorized" }, { status: 401 });
  }
  const actorId = session?.user?.id;
  const { siteId } = await context.params;

  // Creating or destroying a staging environment (burnExisting throws the
  // current copy away) is an admin action. This checked only for a session.
  if (!authorizedByToken && actorId) {
    const { getSiteWorkspace } = await import("@/lib/repositories");
    const { resolveSitePermissionSnapshot } = await import("@/lib/permissions");
    const workspace = await getSiteWorkspace(siteId, { userId: actorId, email: session?.user?.email });
    if (!workspace) {
      return NextResponse.json({ error: "Not found or insufficient permissions" }, { status: 404 });
    }
    const permissions = await resolveSitePermissionSnapshot({
      siteId,
      workspace,
      viewer: { userId: actorId, email: session?.user?.email }
    });
    if (!permissions.canManageStagingEnvironment) {
      return NextResponse.json(
        { error: "Only organisation admins can create or remove a staging environment." },
        { status: 403 }
      );
    }
  }

  const body = (await req.clone().json().catch(() => null)) as { enabled?: unknown } | null;
  const { db } = await import("@/lib/db");
  const site = typeof body?.enabled === "boolean"
    ? await db.site.findFirst({ where: buildSiteIdentityWhere(siteId), select: { id: true, organizationId: true } })
    : null;
  // Bad input, or an app the main handler imports on first use: no lock to take.
  if (!site) return runStagingToggle(req, context);

  const { createOrJoinActiveOperation, failOperation, startOperation, succeedOperation } = await import("@/lib/operations");
  const lock = () => createOrJoinActiveOperation(
    {
      kind: STAGING_TOGGLE_KIND,
      organizationId: site.organizationId,
      actorId: actorId ?? null,
      resourceType: "site",
      resourceId: site.id,
      input: { enabled: body!.enabled }
    },
    { lockKey: `${STAGING_TOGGLE_KIND}:${site.id}` }
  );
  let { operation, created } = await lock();
  if (!created) {
    const since = (operation.startedAt ?? operation.createdAt) as Date;
    if (Date.now() - new Date(since).getTime() > STAGING_TOGGLE_STALE_MS) {
      await failOperation(operation.id, "This staging change stopped before it finished.");
      ({ operation, created } = await lock());
    }
  }
  if (!created) {
    const turningOn = Boolean((operation.input as { enabled?: unknown } | null)?.enabled);
    return NextResponse.json(
      {
        error: turningOn
          ? "Staging is already being set up for this app. It shows here as soon as it's ready."
          : "Staging is already being turned off for this app.",
        inProgress: true,
        toggleInProgress: { operationId: operation.id, enabled: turningOn, startedAt: new Date((operation.startedAt ?? operation.createdAt) as Date).toISOString() }
      },
      { status: 409 }
    );
  }

  await startOperation(operation.id);
  try {
    const response = await runStagingToggle(req, context);
    const payload = (await response.clone().json().catch(() => ({}))) as { error?: unknown; message?: unknown };
    if (response.ok) {
      await succeedOperation(operation.id, { status: response.status });
    } else {
      const reason = typeof payload.error === "string" ? payload.error : typeof payload.message === "string" ? payload.message : "";
      await failOperation(operation.id, reason || `Staging change didn't finish (HTTP ${response.status}).`);
    }
    return response;
  } catch (error) {
    await failOperation(operation.id, "Staging change didn't finish.").catch(() => false);
    throw error;
  }
}

async function runStagingToggle(req: Request, { params }: Params) {
  const authorizedByToken = hasOpsToken(req);
  const session = await auth();
  const bootstrapGlobalAccess = await hasBootstrapGlobalAccess(session);
  if (!session?.user?.id && !authorizedByToken) {
    return NextResponse.json({ error: "Unauthorized" }, { status: 401 });
  }

  const actorId = session?.user?.id;

  const { siteId } = await params;

  // replaceExisting (enable only): remove a leftover staging copy of this app
  // first, instead of refusing, so one click both cleans up and turns on.
  let body: { enabled?: boolean; burnExisting?: boolean; replaceExisting?: boolean; stagingServerUuid?: string };
  try {
    body = await req.json();
  } catch {
    return NextResponse.json({ error: "Invalid JSON" }, { status: 400 });
  }

  if (typeof body.enabled !== "boolean") {
    return NextResponse.json({ error: "'enabled' must be boolean" }, { status: 400 });
  }

  try {

  const { db } = await import("@/lib/db");
  const siteSelect = {
    id: true,
    organizationId: true,
    slug: true,
    name: true,
    stagingEnabled: true,
    coolifyServiceUuid: true,
    coolifyProjectId: true,
    organization: {
      select: {
        id: true,
        ownerId: true,
        collaborators: session?.user?.id
          ? { where: { userId: session.user.id }, select: { role: true } }
          : { select: { role: true }, take: 1 }
      }
    }
  };

  const siteWhere =
    authorizedByToken || bootstrapGlobalAccess
      ? {
          where: {
            ...buildSiteIdentityWhere(siteId)
          }
        }
      : {
          where: {
            AND: [buildSiteIdentityWhere(siteId)],
            OR: [
              {
                organization: {
                  deletedAt: null,
                  OR: [
                    { ownerId: session!.user!.id },
                    { collaborators: { some: { userId: session!.user!.id, deletedAt: null } } }
                  ]
                }
              },
              { collaborators: { some: { userId: session!.user!.id, deletedAt: null } } }
            ]
          }
        };

  let site = await db.site.findFirst({ ...siteWhere, select: siteSelect });

  if (!site) {
    const importResult = await tryAutoImportMappedCoolifySite({
      db,
      siteId,
      session,
      bootstrapGlobalAccess,
      authorizedByToken
    });

    if (importResult.imported) {
      site = await db.site.findFirst({ ...siteWhere, select: siteSelect });

      if (!site && importResult.resolvedIdentity) {
        const retryWhere =
          authorizedByToken || bootstrapGlobalAccess
            ? {
                where: {
                  ...buildSiteIdentityWhere(importResult.resolvedIdentity)
                }
              }
            : {
                where: {
                  AND: [buildSiteIdentityWhere(importResult.resolvedIdentity)],
                  OR: [
                    {
                      organization: {
                        deletedAt: null,
                        OR: [
                          { ownerId: session!.user!.id },
                          { collaborators: { some: { userId: session!.user!.id, deletedAt: null } } }
                        ]
                      }
                    },
                    { collaborators: { some: { userId: session!.user!.id, deletedAt: null } } }
                  ]
                }
              };

        site = await db.site.findFirst({ ...retryWhere, select: siteSelect });
      }
    }
  }

  if (!site) {
    return NextResponse.json({ error: "Not found or insufficient permissions" }, { status: 404 });
  }

  const appUuid = site.coolifyServiceUuid?.trim() || "";
  const projectId = site.coolifyProjectId?.trim() || undefined;
  let temporaryDomainSlug: string | null = null;
  if (await hasTemporaryDomainColumns(db)) {
    try {
      const temporaryDomainValues = await db.site.findUnique({
        where: { id: site.id },
        select: {
          temporaryDomainSlug: true
        }
      });
      temporaryDomainSlug = temporaryDomainValues?.temporaryDomainSlug ?? null;
    } catch (error) {
      if (!isPrismaSchemaMismatchError(error)) {
        throw error;
      }

      hasCheckedTemporaryDomainColumns = true;
      temporaryDomainColumnsAvailable = false;
    }
  }

  if (body.enabled) {
    // If this app already has a copy (by Jongo's own history, an exact name,
    // or as the only copy of a one-app project), record it first. Enabling
    // then re-attaches it instead of locking the switch or building a
    // duplicate, without waiting for the hourly reconcile.
    if (appUuid) {
      await claimStagingCopyForSite(db, site.id);
    }

    if (!site.stagingEnabled && appUuid) {
      // This app's own recorded copy is not residue: turning staging back on
      // re-attaches it (the existing-target path below). The lock is only for a
      // copy Jongo did not record, typically one whose removal is still running.
      const firstLook = await withStep("check", "Checking for an existing staging copy", () => getCoolifyAppStagingCapability(appUuid, projectId, STAGING_IDENTITY_MATCH));
      let residualCapability = firstLook.pinned
        ? null
        : await waitForStagingCapabilityToClear(async () => {
            return await getCoolifyAppStagingCapability(appUuid, projectId, STAGING_IDENTITY_MATCH);
          }, 6, 1500);
      // Strict match only (STAGING_IDENTITY_MATCH): the same rule that picks
      // what disabling deletes, so this never removes another app's copy.
      if (residualCapability?.applicationUuid && body.replaceExisting) {
        const leftoverUuid = residualCapability.applicationUuid;
        const leftoverKind = residualCapability.resourceKind;
        const removed = await withStep(
          "remove",
          "Removing the old staging copy",
          () => destroyCoolifyApplication(leftoverUuid, leftoverKind),
          (result) => result.ok
        );
        await tryRecordStagingAuditLog({
          organizationId: site.organizationId,
          actorId,
          actionType: removed.ok ? "staging_leftover_removed" : "staging_leftover_remove_failed",
          resourceId: site.id,
          details: { stagingUuid: leftoverUuid, message: removed.message ?? null },
          req
        });
        if (removed.ok) {
          residualCapability = await withStep("cleared", "Waiting for the old copy to disappear", () =>
            waitForStagingCapabilityToClear(async () => {
              return await getCoolifyAppStagingCapability(appUuid, projectId, STAGING_IDENTITY_MATCH);
            }, 12, 2500)
          , (left) => !left.applicationUuid);
        }
      }
      if (residualCapability?.applicationUuid) {
        const targetLabel = stagingTargetLabel(residualCapability.resourceKind);
        return NextResponse.json({
          error: "An old staging copy of this app still exists, so a new one can't be created yet.",
          actionHint: `Remove the old staging ${targetLabel === "service" ? "copy" : "app"}, then turn staging on.`,
          remedy: remedy("retry_staging_cleanup")
        }, { status: 409 });
      }
    }

    await db.site.update({
      where: { id: site.id },
      data: { stagingEnabled: true },
      select: { id: true }
    });

    const enableAuditDetails: Record<string, unknown> = {
      enabled: true,
      appUuid: appUuid || null
    };

    if (!appUuid) {
      await tryRecordStagingAuditLog({
        organizationId: site.organizationId,
        actorId,
        actionType: "staging_enable_requested",
        resourceId: site.id,
        details: enableAuditDetails,
        req
      });

      return NextResponse.json({
        enabled: true,
        stagedDetected: false,
        message: "Staging enabled in Jongo. Link a service UUID to provision or detect staging."
      });
    }

    // Strict: only THIS app's own staging counterpart counts as "already exists".
    // Anything else and we provision, rather than adopting a stranger.
    const currentCapability = await getCoolifyAppStagingCapability(appUuid, projectId, STAGING_IDENTITY_MATCH);
    const currentStagingTargetResolved = Boolean(currentCapability.detected && currentCapability.applicationUuid);
    if (currentStagingTargetResolved) {
      // Only a strict or recorded match reaches here, so it is safe to record.
      if (currentCapability.applicationUuid) {
        await writeStagingTargetPin(site.id, currentCapability.applicationUuid);
      }
      // A copy made before staging databases existed still uses production's
      // database: give it its own (once; later syncs re-copy).
      if (currentCapability.applicationUuid && currentCapability.resourceKind === "application") {
        const hasOwn = await (db as any).stagingDatabase.count({ where: { siteId: site.id, status: { not: "removed" } } }).catch(() => 1);
        if (hasOwn === 0) {
          const { ensureStagingDatabases } = await import("@/lib/staging-databases");
          await withStep("databases", "Copying databases to staging", () => ensureStagingDatabases(site.id).catch((error) => console.error("[staging] staging databases failed", error)));
        }
      }
      let capabilityAfterExistingCheck = currentCapability;
      let currentStagingRunning = capabilityAfterExistingCheck.status === "healthy";
      let stagingDeployTriggered = false;

      let stagingDomainApplied = false;

      const preferredStagingDomain = await deriveCoolifyStagingDomainFromProduction(appUuid, {
        siteSlug: temporaryDomainSlug ?? site.slug ?? site.id,
        siteName: site.name
        // Deliberately NO domainSuffix. temporaryDomainSuffix is the
        // PRODUCTION temporary-domain suffix ("Preferred Domain" in app
        // settings); passing it here derived staging URLs on the production
        // apex — site.manifest-fts.com instead of site.staging.mfts.link.
        // Staging's suffix is STAGING_DOMAIN_SUFFIX, which the derive falls
        // back to on its own. There is no per-site staging suffix today; if
        // one is added, it belongs here — the production one never does.
      });

      if (capabilityAfterExistingCheck.resourceKind === "service" && capabilityAfterExistingCheck.applicationUuid && preferredStagingDomain) {
        const pipeline = new StagingProvisioningPipeline({
          serviceUuid: capabilityAfterExistingCheck.applicationUuid,
          desiredDomain: preferredStagingDomain
        });
        const result = await pipeline.execute();
        stagingDomainApplied = result.success;
        stagingDeployTriggered = result.success;
      } else if (capabilityAfterExistingCheck.resourceKind === "application" && capabilityAfterExistingCheck.applicationUuid && preferredStagingDomain) {
        stagingDomainApplied = await withStep("address", "Setting the staging address", () => applyCoolifyApplicationDomain(capabilityAfterExistingCheck.applicationUuid!, preferredStagingDomain), (applied) => Boolean(applied));
        try {
          await withStep("deploy", "Deploying staging", () => triggerCoolifyDeploy(capabilityAfterExistingCheck.applicationUuid!, "staging"));
          stagingDeployTriggered = true;
        } catch { }
      }

      if (capabilityAfterExistingCheck.applicationUuid && !currentStagingRunning && !stagingDeployTriggered) {
        try {
          await withStep("deploy", "Deploying staging", () => triggerCoolifyDeploy(capabilityAfterExistingCheck.applicationUuid!, "staging"));
          stagingDeployTriggered = true;
          const refreshedCapability = await getCoolifyAppStagingCapability(appUuid, projectId, STAGING_IDENTITY_MATCH);
          capabilityAfterExistingCheck = refreshedCapability;
          currentStagingRunning = refreshedCapability.status === "healthy";
        } catch { }
      }

      const requestBaseUrl = (() => {
        try {
          return new URL(req.url).origin;
        } catch {
          return process.env.APP_BASE_URL || "";
        }
      })();
      
      const domainConvergence = buildPreferredDomainConvergence({
        preferredStagingDomain,
        capabilityFqdn: capabilityAfterExistingCheck.fqdn,
        capabilityStagingUrl: capabilityAfterExistingCheck.stagingUrl
      });
      const preferredDomainPendingHint = preferredStagingDomain && !domainConvergence.converged
        ? `Preferred staging URL ${preferredStagingDomain} is not active yet. Coolify is still serving ${domainConvergence.reportedHosts[0] ? `https://${domainConvergence.reportedHosts[0]}` : "a generated staging host"}.`
        : null;
      const probeCandidates = buildStagingProbeCandidates({
        preferredStagingDomain,
        stagingUrl: capabilityAfterExistingCheck.stagingUrl,
        fqdn: capabilityAfterExistingCheck.fqdn
      });
      const stagingProbeResult = await withStep("probe", "Checking staging responds", () => probeStagingContentAcrossCandidates(probeCandidates));
      const freshInstallDetected = stagingProbeResult.probe.freshInstallDetected;
      const probeUnavailable = !stagingProbeResult.probe.checked;
      const requiresContentSync = freshInstallDetected || probeUnavailable;
      const autoSyncStagingUrl = (
        stagingProbeResult.matchedCandidate ||
        preferredStagingDomain ||
        capabilityAfterExistingCheck.stagingUrl ||
        capabilityAfterExistingCheck.fqdn?.split(",")[0]?.trim() ||
        ""
      ).trim();

      let autoContentSync: AutoContentSyncResult = {
        attempted: false,
        ok: false,
        reason: "not_required",
        message: "Automatic content sync not required."
      };

      if (requiresContentSync && capabilityAfterExistingCheck.applicationUuid) {
        autoContentSync = await withStep("content", "Copying content to staging", () => runAutoContentSync({
          siteId: site.id,
          productionServiceUuid: appUuid,
          stagingServiceUuid: capabilityAfterExistingCheck.applicationUuid!,
          stagingUrl: autoSyncStagingUrl,
          requestBaseUrl,
          direction: "production-to-staging"
        }));
      }

      await notifyStagingCreated({
        siteDbId: site.id,
        stagingUrl: autoSyncStagingUrl ?? preferredStagingDomain ?? null,
        productionUrl: site.name ?? null,
        contentSynced: !freshInstallDetected,
        actorEmail: session?.user?.email ?? null
      });

      await tryRecordStagingAuditLog({
        organizationId: site.organizationId,
        actorId,
        actionType: "staging_enable_existing",
        resourceId: site.id,
        details: {
          ...enableAuditDetails,
          stagedDetected: true,
          provisioned: false,
          manualProvisionRequired: false,
          preferredStagingDomain: preferredStagingDomain ?? null,
          stagingDomainApplied,
          stagingDeployTriggered,
          preferredStagingHost: domainConvergence.preferredHost ?? null,
          reportedStagingHosts: domainConvergence.reportedHosts,
          preferredStagingDomainConverged: domainConvergence.converged,
          probeCandidates,
          checkedProbeCandidates: stagingProbeResult.checkedCandidates,
          stagingContentProbe: stagingProbeResult.probe,
          contentSyncReason: freshInstallDetected
            ? "fresh_install_detected"
            : (probeUnavailable ? "probe_failed" : "not_required"),
          capability: capabilityAfterExistingCheck,
          autoContentSync
        },
        req
      });

      const targetLabel = stagingTargetLabel(capabilityAfterExistingCheck?.resourceKind);
      return NextResponse.json({
        enabled: true,
        stagedDetected: true,
        stagingCreationAttempted: false,
        stagingCreationRequestAccepted: false,
        stagingTargetResolved: true,
        preferredStagingDomain,
        preferredStagingUrl: preferredStagingDomain,
        preferredStagingDomainConverged: domainConvergence.converged,
        reportedStagingHosts: domainConvergence.reportedHosts,
        stagingDomainApplied,
        stagingDeployTriggered,
        stagingRunning: currentStagingRunning,
        stagingContentProbe: stagingProbeResult.probe,
        actionHint: mergeActionHints(
          requiresContentSync && !autoContentSync.ok
          ? (freshInstallDetected
            ? "Staging appears to be a fresh install. Automatic content sync did not complete. Retry content sync from Operations."
            : "Staging content could not be verified, so Jongo attempted a conservative sync fallback. Retry content sync from Operations if redirects persist.")
          : currentStagingRunning
            ? null
            : `Staging ${targetLabel} is attached and still coming online. Refresh in a moment.`,
          preferredDomainPendingHint
        ),
        message: currentStagingRunning
          ? `Staging ${targetLabel} is already detected.`
          : `Staging ${targetLabel} is detected and still coming online. Refresh in a moment.`,
        autoContentSync,
        capability: capabilityAfterExistingCheck
      });
    }

    const preferredStagingDomain = await deriveCoolifyStagingDomainFromProduction(appUuid, {
      siteSlug: temporaryDomainSlug ?? site.slug ?? site.id,
      siteName: site.name
      // See the note on the other call site: the production suffix must not
      // leak into staging URLs.
    });
    const provisionResult = await withStep("create", "Creating the staging copy", () => provisionCoolifyStagingFromProduction(appUuid, preferredStagingDomain, projectId, {
      serverUuid: typeof body.stagingServerUuid === "string" ? body.stagingServerUuid.trim() : null
    }), (result) => result.ok !== false);

    // Record the new copy before looking anything up, so the lookups below find
    // it by uuid instead of by name.
    if (provisionResult.resourceUuid) {
      await writeStagingTargetPin(site.id, provisionResult.resourceUuid);
    }

    // Apps get their own staging database (copy of production's) before the
    // first deploy, so the staging build never points at production's data.
    let stagingDatabases: Awaited<ReturnType<typeof import("@/lib/staging-databases").ensureStagingDatabases>> | null = null;
    if (provisionResult.resourceUuid && provisionResult.resourceKind === "application") {
      const { ensureStagingDatabases } = await import("@/lib/staging-databases");
      stagingDatabases = await withStep("databases", "Copying databases to staging", () => ensureStagingDatabases(site.id).catch((error) => {
        console.error("[staging] staging databases failed", error);
        return { ok: false, message: "Staging's own database couldn't be set up yet. Use Try again.", databases: 0, copying: 0, shared: [] };
      }));
    }

    let capabilityAfterProvision: Awaited<ReturnType<typeof getCoolifyAppStagingCapability>>;
    if (provisionResult.resourceUuid) {
      capabilityAfterProvision = {
        detected: true,
        resourceKind: provisionResult.resourceKind ?? "service",
        applicationUuid: provisionResult.resourceUuid,
        status: "unknown",
        note: "provision_response",
        checkedAt: new Date().toISOString()
      };
      try {
        const refreshedCapability = await retryOnceAfterRateLimitError(() =>
          getCoolifyAppStagingCapability(appUuid, projectId, STAGING_IDENTITY_MATCH)
        );
        capabilityAfterProvision = preserveResolvedStagingCapability(
          capabilityAfterProvision,
          refreshedCapability
        );
      } catch {
        // The create response UUID is authoritative enough to apply the
        // preferred domain, start the service, and sync content. A transient
        // inventory read must not undo a successful creation response.
      }
    } else {
      capabilityAfterProvision = await retryOnceAfterRateLimitError(() =>
        getCoolifyAppStagingCapability(appUuid, projectId, STAGING_IDENTITY_MATCH)
      );
    }
    if (!capabilityAfterProvision.applicationUuid) {
      for (const retryDelayMs of [250, 500]) {
        await sleep(retryDelayMs);
        const retriedCapability = await retryOnceAfterRateLimitError(() =>
          getCoolifyAppStagingCapability(appUuid, projectId, STAGING_IDENTITY_MATCH)
        );
        capabilityAfterProvision = retriedCapability;
        if (retriedCapability.applicationUuid) {
          break;
        }
      }
    }

    const stagingTargetResolved = Boolean(capabilityAfterProvision.detected && capabilityAfterProvision.applicationUuid);

    // Strict lookups above, never the relaxed rule: relaxed matching adopts "the
    // only copy in the staging environment" even when it belongs to another
    // app, and this path then applies our staging address to it and records it
    // (Bonsai was attached to manifestfts' copy that way on 2026-10-07).
    // Record the copy by the uuid Coolify returned when creating it: the one
    // answer here that is not a name guess. Without it the next disable cannot
    // find this copy, and the next enable builds another.
    if (provisionResult.resourceUuid) {
      await writeStagingTargetPin(site.id, provisionResult.resourceUuid);
    }

    let stagingDomainApplied = false;
    let stagingDeployTriggered = false;
    // Why the deploy did not happen. Without this, a Coolify error and "we
    // never tried" both surface as stagingDeployTriggered:false, which is what
    // made this fail silently — the caller could see that staging was not
    // running but had nothing to act on.
    let stagingDeployError: string | null = null;

    if (preferredStagingDomain && capabilityAfterProvision.applicationUuid) {
      if (capabilityAfterProvision.resourceKind === "service") {
        const pipeline = new StagingProvisioningPipeline({
          serviceUuid: capabilityAfterProvision.applicationUuid,
          desiredDomain: preferredStagingDomain
        });
        const result = await pipeline.execute();
        stagingDomainApplied = result.success;
        stagingDeployTriggered = result.success;
      } else if (capabilityAfterProvision.resourceKind === "application") {
        stagingDomainApplied = await withStep("address", "Setting the staging address", () => applyCoolifyApplicationDomain(
          capabilityAfterProvision.applicationUuid!,
          preferredStagingDomain
        ), (applied) => Boolean(applied));
        try {
          await withStep("deploy", "Deploying staging", () => triggerCoolifyDeploy(capabilityAfterProvision.applicationUuid!, "staging"));
          stagingDeployTriggered = true;
        } catch (error) {
          stagingDeployError = error instanceof Error ? error.message : "Coolify rejected the staging deploy.";
        }
      }
    }

    if (capabilityAfterProvision.applicationUuid && capabilityAfterProvision.status !== "healthy" && !stagingDeployTriggered) {
      try {
        await withStep("deploy", "Deploying staging", () => triggerCoolifyDeploy(capabilityAfterProvision.applicationUuid!, "staging"));
        stagingDeployTriggered = true;
        stagingDeployError = null;
        const refreshedCapability = await getCoolifyAppStagingCapability(appUuid, projectId, STAGING_IDENTITY_MATCH);
        capabilityAfterProvision = preserveResolvedStagingCapability(capabilityAfterProvision, refreshedCapability);
      } catch (error) {
        stagingDeployError = error instanceof Error ? error.message : "Coolify rejected the staging deploy.";
      }
    } else if (!capabilityAfterProvision.applicationUuid && !stagingDeployTriggered) {
      // Nothing to deploy: Coolify has not surfaced the staging resource yet.
      // Naming that is the difference between "retry in a moment" and "this is
      // broken", which the caller previously had no way to tell apart.
      stagingDeployError =
        "Coolify has not reported the staging resource yet, so no deploy could be started. Retry shortly.";
    }

    const targetLabel = stagingTargetLabel(capabilityAfterProvision?.resourceKind);
    const manualProvisionRequired = !stagingTargetResolved;
    const stagingRunning = capabilityAfterProvision.status === "healthy";
    const createdNewService = provisionResult.reason === "service_created" || provisionResult.reason === "request_sent";
    const environmentOnlyProvisioned = provisionResult.reason === "environment_created";
    
    const requestBaseUrl = (() => {
      try {
        return new URL(req.url).origin;
      } catch {
        return process.env.APP_BASE_URL || "";
      }
    })();
    
    const domainConvergence = buildPreferredDomainConvergence({
      preferredStagingDomain,
      capabilityFqdn: capabilityAfterProvision.fqdn,
      capabilityStagingUrl: capabilityAfterProvision.stagingUrl
    });
    
    const preferredDomainPendingHint = preferredStagingDomain && !domainConvergence.converged
      ? `Preferred staging URL ${preferredStagingDomain} is not active yet. Coolify is still serving ${domainConvergence.reportedHosts[0] ? `https://${domainConvergence.reportedHosts[0]}` : "a generated staging host"}.`
      : null;
      
    const probeCandidates = buildStagingProbeCandidates({
      preferredStagingDomain,
      stagingUrl: capabilityAfterProvision.stagingUrl,
      fqdn: capabilityAfterProvision.fqdn
    });
    const stagingProbeResult = await withStep("probe", "Checking staging responds", () => probeStagingContentAcrossCandidates(probeCandidates));
    const freshInstallDetected = stagingProbeResult.probe.freshInstallDetected;
    const probeUnavailable = !stagingProbeResult.probe.checked;
    const requiresContentSync = createdNewService || freshInstallDetected || probeUnavailable;
    const contentSyncReason = createdNewService
      ? "service_created"
      : (freshInstallDetected ? "fresh_install_detected" : (probeUnavailable ? "probe_failed" : "not_required"));

    const autoSyncStagingUrl = (
      stagingProbeResult.matchedCandidate ||
      preferredStagingDomain ||
      capabilityAfterProvision.stagingUrl ||
      capabilityAfterProvision.fqdn?.split(",")[0]?.trim() ||
      ""
    ).trim();

    let autoContentSync: AutoContentSyncResult = {
      attempted: false,
      ok: false,
      reason: resolveStagingSyncReadiness(requiresContentSync, capabilityAfterProvision.applicationUuid) === "missing_target"
        ? "missing_identifiers"
        : "not_required",
      message: resolveStagingSyncReadiness(requiresContentSync, capabilityAfterProvision.applicationUuid) === "missing_target"
        ? "Automatic content sync is required, but Coolify did not report the staging target UUID. Retry from Staging Actions."
        : "Automatic content sync not required."
    };

    if (requiresContentSync && capabilityAfterProvision.applicationUuid) {
      autoContentSync = await withStep("content", "Copying content to staging", () => runAutoContentSync({
        siteId: site.id,
        productionServiceUuid: appUuid,
        stagingServiceUuid: capabilityAfterProvision.applicationUuid!,
        stagingUrl: autoSyncStagingUrl,
        requestBaseUrl,
        direction: "production-to-staging"
      }));
    }

    await notifyStagingCreated({
      siteDbId: site.id,
      stagingUrl: autoSyncStagingUrl ?? preferredStagingDomain ?? null,
      productionUrl: site.name ?? null,
      contentSynced: Boolean(contentSyncReason),
      actorEmail: session?.user?.email ?? null
    });

    await tryRecordStagingAuditLog({
      organizationId: site.organizationId,
      actorId,
      actionType: "staging_enable_provision",
      resourceId: site.id,
      details: {
        ...enableAuditDetails,
        stagedDetected: stagingTargetResolved,
        provisioned: provisionResult.ok,
        manualProvisionRequired: !stagingTargetResolved,
        provisioningReason: provisionResult.reason ?? null,
        preferredStagingDomain: preferredStagingDomain ?? null,
        stagingDomainApplied,
        stagingDeployTriggered,
        stagingDeployError,
        preferredStagingHost: domainConvergence.preferredHost ?? null,
        reportedStagingHosts: domainConvergence.reportedHosts,
        preferredStagingDomainConverged: domainConvergence.converged,
        probeCandidates,
        checkedProbeCandidates: stagingProbeResult.checkedCandidates,
        stagingContentProbe: stagingProbeResult.probe,
        capability: capabilityAfterProvision,
        provisioningMessage: provisionResult.message,
        provisioningAttempts: provisionResult.attempts ?? [],
        contentSyncReason,
        autoContentSync
      },
      req
    });

    const actionHint = mergeActionHints(
      manualProvisionRequired
      ? (provisionResult.ok
        ? (environmentOnlyProvisioned
          ? "The staging environment exists, but the staging copy isn't attached yet. Refresh in a few minutes, or use Try again."
          : "Staging is still being set up. Refresh in a few minutes.")
          : provisionResult.reason === "auto_provision_unsupported"
            ? "Staging isn't available for this kind of app yet."
            : provisionResult.reason === "server_choice_needed"
              ? provisionResult.message
              : "Staging setup didn't finish. Use Try again.")
      : requiresContentSync
        ? (autoContentSync.ok
          ? "Staging content sync completed automatically. Refresh in a moment."
          : freshInstallDetected
            ? "Staging appears as a fresh install. Automatic content sync did not complete. Retry content sync from Operations."
            : "Staging content could not be verified. Automatic content sync did not complete. Retry content sync from Operations.")
      : !stagingRunning
        ? `Staging ${targetLabel} is attached and still coming online. Refresh in a moment.`
      : null,
      preferredDomainPendingHint
    );
    const enableMessage = manualProvisionRequired
      ? (provisionResult.ok
        ? (environmentOnlyProvisioned
          ? "Staging is being set up. It appears here in a few minutes."
          : "Staging is being set up. It appears here in a few minutes.")
          : provisionResult.reason === "auto_provision_unsupported"
            ? "Staging is turned on, but it isn't available for this kind of app yet."
            : "Staging is turned on, but setting up the staging copy didn't finish.")
      : (requiresContentSync && autoContentSync.ok)
        ? "Staging content sync completed automatically."
      : !stagingRunning
        ? `Staging ${targetLabel} is detected and still coming online.`
      : (provisionResult.ok
          ? provisionResult.message
          : `Staging is enabled in Jongo and a staging ${targetLabel} target is detected.`);

    return NextResponse.json({
      enabled: true,
      stagedDetected: stagingTargetResolved,
      stagingCreationAttempted: true,
      stagingCreationRequestAccepted: Boolean(provisionResult.ok),
      stagingTargetResolved,
      provisioned: provisionResult.ok,
      manualProvisionRequired,
      provisioningReason: provisionResult.reason ?? null,
      actionHint,
      preferredStagingDomain,
      preferredStagingUrl: preferredStagingDomain,
      preferredStagingDomainConverged: domainConvergence.converged,
      reportedStagingHosts: domainConvergence.reportedHosts,
      stagingDomainApplied,
      stagingDeployTriggered,
      stagingDeployError,
      stagingRunning,
      stagingContentProbe: stagingProbeResult.probe,
      autoContentSync,
      message: stagingDatabases?.message ? `${enableMessage} ${stagingDatabases.message}` : enableMessage,
      stagingDatabases,
      serverChoices: provisionResult.serverChoices ?? null,
      remedy: stagingDatabases && !stagingDatabases.ok
        ? remedy("retry_staging_database")
        : manualProvisionRequired && (environmentOnlyProvisioned || (!provisionResult.ok && provisionResult.reason !== "auto_provision_unsupported" && provisionResult.reason !== "server_choice_needed"))
        ? remedy("retry_staging_provision")
        : null,
      provisioningAttempts: provisionResult.attempts ?? [],
      capability: capabilityAfterProvision
    });
  }

  let destroyResult: { ok: boolean; message: string } | null = null;
  let capability = null as Awaited<ReturnType<typeof getCoolifyAppStagingCapability>> | null;
  let destroyedTargetCount = 0;

  await db.site.update({
    where: { id: site.id },
    data: { stagingEnabled: false },
    select: { id: true }
  });

  if (appUuid) {
    try {
      capability = await retryOnceAfterRateLimitError(() =>
        getCoolifyAppStagingCapability(
          appUuid,
          projectId,
          // Strict: this picks what gets DELETED. Provisioning is strict too now,
          // and the copy it creates is recorded by uuid (found first under any
          // rule). The relaxed rule's lone-candidate fallback could select
          // another app's copy and destroy it.
          STAGING_IDENTITY_MATCH
        )
      );
    } catch {
      capability = null;
    }
    const shouldDestroy = Boolean(body.burnExisting) && Boolean(capability?.detected && capability?.applicationUuid);
    if (shouldDestroy && capability?.applicationUuid) {
      const removeUuid = capability.applicationUuid;
      const removeKind = capability.resourceKind;
      try {
        const result = await withStep("remove", "Removing the staging copy", () => destroyCoolifyApplication(removeUuid, removeKind), (result) => result.ok);
        const lastDestroyMessage = result.message;

        if (result.ok) {
          destroyedTargetCount = 1;
          await sleep(500);
        }

        // Relaxed here too, and for a sharper reason than symmetry: this probe
        // decides whether the destroy SUCCEEDED. Under strict matching a
        // resource that survived deletion but is only findable via relaxed
        // matching reads as "no longer attached", turning a failed cleanup into
        // a reported success — and leaving an orphan nobody goes looking for.
        const afterDestroyProbe = await retryOnceAfterRateLimitError(() =>
          getCoolifyAppStagingCapability(appUuid, projectId, STAGING_MATCH)
        );

        if (!afterDestroyProbe.applicationUuid) {
          destroyResult = {
            ok: true,
            message: destroyedTargetCount > 1
              ? `Removed ${destroyedTargetCount} staging copies.`
              : destroyedTargetCount === 1
                ? "Staging copy removed."
                : "The staging copy is already gone."
          };
        } else {
          destroyResult = {
            ok: false,
            message: lastDestroyMessage
          };
          capability = afterDestroyProbe;
        }
      } catch {
        destroyResult = {
          ok: false,
          message: "Couldn't confirm the staging copy was removed."
        };
      }
    }

    // Cleanup was asked for but there was nothing to act on. Distinguish it
    // from a cleanup that ran and failed: "we could not find it" and "we tried
    // and Coolify refused" send the operator to completely different places,
    // and reporting neither is what let orphaned staging resources accumulate
    // unnoticed.
    if (Boolean(body.burnExisting) && !shouldDestroy) {
      destroyResult = {
        ok: false,
        message: capability?.detected
          ? "Staging was turned off, but the staging copy couldn't be identified exactly, so nothing was removed."
          : "Staging was turned off. No staging copy could be found to remove."
      };
    }

    // Intentionally do not auto-delete the shared staging environment here.
    // Disabling a single site must never remove other sites' staging targets.
  }

  const destroyed = Boolean(destroyResult?.ok);
  // The staging copy is gone, so its custom domains are released with it (the
  // hostnames become claimable again; nothing is left to detach in Coolify).
  if (destroyed) {
    // The staging app's own databases go with it (only the ones Jongo recorded).
    const { removeStagingDatabases } = await import("@/lib/staging-databases");
    await removeStagingDatabases(site.id).catch((error) => console.error("[staging] removing staging databases failed", error));
    const { releaseStagingDomainsForSite } = await import("@/lib/staging-domains");
    await releaseStagingDomainsForSite(site.id).catch((error) => console.error("[staging] releasing custom domains failed", error));
  }
  const destroyActionType = destroyed ? "staging_disable_destroy" : "staging_disable_requested";
  // Forget the copy only once it is gone. If it survived (cleanup skipped or
  // failed), keeping the record lets the next enable re-attach it instead of
  // locking the switch or building a second copy.
  if (destroyed) {
    await writeStagingTargetPin(site.id, null);
  }

  await tryRecordStagingAuditLog({
    organizationId: site.organizationId,
    actorId,
    actionType: destroyActionType,
    resourceId: site.id,
    details: {
      enabled: false,
      appUuid: appUuid || null,
      stagedDetected: Boolean(capability?.detected),
      destroyed,
      destroyedTargetCount,
      burnExisting: Boolean(body.burnExisting),
      message: destroyResult?.message ?? "Staging disabled in Jongo."
    },
    req
  });

  return NextResponse.json({
    enabled: false,
    stagedDetected: Boolean(capability?.detected),
    destroyed,
    actionHint: !destroyed && Boolean(body.burnExisting)
      ? "Staging is off, but the old staging copy is still there. Use Remove old staging copy to try again; it also retries on its own every hour."
      : null,
    remedy: !destroyed && Boolean(body.burnExisting) ? remedy("retry_staging_cleanup") : null,
    message: destroyResult?.message ?? "Staging disabled in Jongo."
  });
  } catch (error) {
    console.error("POST /api/sites/[siteId]/staging error:", error);
    return NextResponse.json({ error: "Internal server error" }, { status: 500 });
  }
}

/*
 * PATCH (free-text staging domains) was removed: it sent whatever was typed
 * straight to Coolify with no DNS check or SSL status. Custom staging domains
 * now go through /api/sites/[siteId]/staging/domains (lib/staging-domains.ts).
 */
