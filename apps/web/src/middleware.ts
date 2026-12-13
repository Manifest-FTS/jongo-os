import { getToken } from "next-auth/jwt";
import { NextResponse } from "next/server";
import type { NextRequest } from "next/server";
import { isPublicPath } from "@/lib/public-paths";
import { isDevAuthBypassEnabled, resolveAuthSecret } from "@/lib/auth-secret";
import { safeEqual } from "@/lib/safe-equal";
import { opsTokenOriginAllowed } from "@/lib/ops-request";



const PARKING_SUFFIX = ".mfts.link";

function parkedDomainHost(req: NextRequest): string | null {
  const host = (req.headers.get("host") ?? "").split(":")[0].toLowerCase();
  if (!host.endsWith(PARKING_SUFFIX) || host === PARKING_SUFFIX.slice(1)) {
    return null;
  }

  return host;
}

export async function middleware(req: NextRequest) {
  const { pathname } = req.nextUrl;

  // GET only, anchored UUID + exact namespace; handler always authenticates its
  // dataset-scoped credential. Never add /api/content to startsWith exemptions.
  if (req.method === "GET" && /^\/api\/content\/v1\/datasets\/[0-9a-f]{8}-[0-9a-f]{4}-[1-5][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}\/marketing$/i.test(pathname)) {
    return NextResponse.next();
  }

  const parkedHost = parkedDomainHost(req);
  if (parkedHost && pathname !== "/parked" && !pathname.startsWith("/_next") && !pathname.startsWith("/assets")) {
    const url = req.nextUrl.clone();
    url.pathname = "/parked";
    url.searchParams.set("domain", parkedHost);
    return NextResponse.rewrite(url);
  }

  // Sign in with Jongo (OIDC provider): exactly these three method+path pairs are public. Exact
  // equality on purpose, never PUBLIC_PATHS (startsWith) and never /api/auth. Each handler 404s
  // unless JONGO_OIDC_ENABLED=true; /oidc/authorize stays behind the normal login redirect.
  if (
    ((req.method === "GET" || req.method === "HEAD") &&
      (pathname === "/.well-known/openid-configuration" || pathname === "/api/oidc/jwks")) ||
    (req.method === "POST" && pathname === "/api/oidc/token")
  ) {
    return NextResponse.next();
  }

  const ownershipSyncToken = process.env.OWNERSHIP_SYNC_TOKEN;
  const backupReconcileToken = process.env.BACKUP_RECONCILE_TOKEN;
  const authHeader = req.headers.get("authorization") ?? "";
  // Machine tokens count only on direct requests from inside the container
  // (see lib/ops-request.ts). Through the public proxy they are ignored, so a
  // leaked token cannot be used from the internet.
  const providedToken = opsTokenOriginAllowed(req.headers)
    ? authHeader.replace(/^Bearer\s+/i, "").trim()
    : "";
  const hasOwnershipOpsToken = Boolean(
    ownershipSyncToken && providedToken && safeEqual(providedToken, ownershipSyncToken)
  );
  const hasBackupReconcileToken = Boolean(
    backupReconcileToken && providedToken && safeEqual(providedToken, backupReconcileToken)
  );
  const hasOpsToken = hasOwnershipOpsToken || hasBackupReconcileToken;

  // Allow public paths and static assets through
  if (
    isPublicPath(pathname) ||
    pathname.startsWith("/_next") ||
    pathname.startsWith("/assets") ||
    pathname.startsWith("/favicon") ||
    // EXACT match, deliberately not a PUBLIC_PATHS entry: that list is matched
    // with startsWith, so "/" in it would make every route on the platform
    // public. The root page itself decides where to send you — the dashboard
    // when signed in, the public hosting page when not.
    pathname === "/"
  ) {
    return NextResponse.next();
  }

  // This exact endpoint authenticates a dedicated machine token or a fresh
  // super-admin identity in its own handler. Never exempt all /api/ops paths.
  if (pathname === "/api/ops/domains-sync-namecheap") {
    return NextResponse.next();
  }

  // Local development only, with no real secret configured. Never true in
  // production: a missing or placeholder secret there fails closed below.
  if (isDevAuthBypassEnabled()) {
    return NextResponse.next();
  }

  const authSecret = resolveAuthSecret();
  if (!authSecret) {
    console.error("[auth] NEXTAUTH_SECRET is missing or a placeholder in production; refusing all signed-in routes.");
    if (pathname.startsWith("/api/")) {
      return NextResponse.json({ ok: false, message: "Sign-in is temporarily unavailable." }, { status: 503 });
    }
    return new NextResponse("Sign-in is temporarily unavailable.", { status: 503 });
  }

  if (pathname === "/api/coolify/ownership/sync" && hasOpsToken) {
    return NextResponse.next();
  }

  if (pathname === "/api/diagnostics/runtime" && hasOpsToken) {
    return NextResponse.next();
  }

  if (pathname === "/api/ops/staging-sync-automation" && hasOpsToken) {
    return NextResponse.next();
  }

  if (pathname === "/api/ops/backup-reconcile" && hasBackupReconcileToken) {
    return NextResponse.next();
  }

  // Ticked every few minutes by scripts/usage-collector-scheduler.mjs, which sends
  // BACKUP_RECONCILE_TOKEN (or OWNERSHIP_SYNC_TOKEN). Without this the POST is a
  // 307 to /auth/login and no usage is ever recorded. The route re-checks the token.
  if (pathname === "/api/ops/usage-collect" && (hasBackupReconcileToken || hasOpsToken)) {
    return NextResponse.next();
  }

  // Ticked every minute by scripts/coolify-deletion-watcher.mjs. Without it here
  // the POST is redirected to /auth/login (307); fetch follows a 307 with the
  // method intact, so the watcher saw "HTTP 405" from the login page and no
  // deletion was ever synced.
  if (pathname === "/api/ops/coolify-deletion-watch" && hasBackupReconcileToken) {
    return NextResponse.next();
  }

  // One step of a background operation, called by scripts/worker.mjs with the
  // machine token. The route re-checks the token.
  if (pathname === "/api/internal/operations/run" && hasOpsToken) {
    return NextResponse.next();
  }

  // Host security tooling (scripts/host/wordpress-security-notify.py) alerts
  // platform admins through Jongo. The route re-checks the token and origin.
  if (pathname === "/api/internal/security/admin-alert" && hasOpsToken) {
    return NextResponse.next();
  }

  // The webhook authenticates itself — HMAC over the raw body, or a shared token —
  // and fails closed when no secret is configured. It therefore has to reach its
  // own handler unauthenticated at this layer; gating it on a session would make
  // every delivery a 307 to the login page.
  if (pathname === "/api/webhooks/coolify") {
    return NextResponse.next();
  }

  // Same reasoning as the Coolify webhook above: Stripe authenticates itself
  // via the raw-body signature (see api/billing/webhook/route.ts), so gating
  // it on a session here would turn every delivery into a 307 to /auth/login.
  if (pathname === "/api/billing/webhook") {
    return NextResponse.next();
  }

  // Result callbacks from the backup/restore scripts. These run detached on the
  // server and report back with a machine token — without them listed here the
  // middleware redirects the POST to /login (307), the result is never recorded,
  // and the row hangs in "Backing up…" forever.
  if (
    hasOpsToken &&
    (pathname === "/api/ops/site-backup-record" ||
      pathname === "/api/ops/site-restore-record" ||
      pathname === "/api/ops/staging-db-record" ||
      pathname === "/api/ops/backup-restore-verification")
  ) {
    return NextResponse.next();
  }

  // Operational staging endpoints support machine-token auth for scripted checks.
  if (hasOpsToken) {
    if (pathname === "/api/sites/staging-targets") {
      return NextResponse.next();
    }

    const isStagingRoute = /^\/api\/sites\/[^/]+\/staging(?:\/|$)/.test(pathname);
    if (isStagingRoute) {
      return NextResponse.next();
    }
  }

  const token = await getToken({ req, secret: authSecret });

  if (!token) {
    // API callers get a 401 they can read, not a login page in place of JSON.
    if (pathname.startsWith("/api/")) {
      return NextResponse.json({ ok: false, message: "Sign in first." }, { status: 401 });
    }
    const loginUrl = new URL("/auth/login", req.url);
    loginUrl.searchParams.set("callbackUrl", `${pathname}${req.nextUrl.search}`);
    return NextResponse.redirect(loginUrl);
  }

  return NextResponse.next();
}

export const config = {
  matcher: [
    /*
     * Match all request paths except:
     * - _next/static (static files)
     * - _next/image (image optimization files)
     * - assets/* (public branding and media)
     * - favicon.ico
     */
    "/((?!_next/static|_next/image|assets|favicon.ico).*)"
  ]
};
