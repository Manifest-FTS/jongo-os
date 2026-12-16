import { pathToFileURL } from "node:url";

function normalizeBaseUrl(value) {
  if (!value) {
    return "";
  }

  return value.trim().replace(/\/+$/, "");
}

function toPositiveInt(value, fallback) {
  const parsed = Number(value);
  if (!Number.isFinite(parsed) || parsed <= 0) {
    return fallback;
  }

  return Math.floor(parsed);
}

export function resolveReconcileUrl(env = process.env) {
  // Inside the container (the default), call the app directly: machine tokens
  // are only honoured on local requests. A separate worker container uses the
  // public address, which also needs OPS_TOKEN_ALLOW_REMOTE=true on the app.
  const external = (env.JONGO_WORKER_MODE || "").trim().toLowerCase() === "external";
  const directUrl = (env.BACKUP_RECONCILE_URL || "").trim();
  if (directUrl) {
    if (external || ["127.0.0.1", "localhost", "[::1]"].includes(new URL(directUrl).hostname)) {
      return directUrl;
    }
    console.warn("[backup-reconcile] Ignoring non-local BACKUP_RECONCILE_URL for embedded worker; using loopback.");
  }
  const nextAuthBase = normalizeBaseUrl(env.NEXTAUTH_URL);
  if (nextAuthBase && external) return `${nextAuthBase}/api/ops/backup-reconcile`;

  const port = (env.PORT || "3000").trim() || "3000";
  return `http://127.0.0.1:${port}/api/ops/backup-reconcile`;
}

/**
 * Heartbeat to Uptime Kuma after a healthy pass.
 *
 * The same method coolify-infrastructure already uses (see
 * scripts/check-jongo-backup-freshness.sh): push on success, stay SILENT on
 * failure, and let Kuma flag the missed heartbeat. Kuma owns the notification
 * routing — Slack and email are already configured and validated there — so
 * this needs no webhook of its own and inherits Kuma's resend policy instead of
 * inventing another way to spam a channel.
 *
 * It also covers the one case a webhook cannot: if jongo is down, nothing is
 * left to send an alert, and only an absent heartbeat reveals it.
 */
async function heartbeat(status, message) {
  const url = (process.env.JONGO_BACKUP_KUMA_PUSH_URL || "").trim();
  if (!url) return;
  if (status !== "up") return; // Silence IS the signal.
  try {
    const sep = url.includes("?") ? "&" : "?";
    await fetch(`${url}${sep}status=up&msg=${encodeURIComponent(message)}`, {
      method: "GET",
      signal: AbortSignal.timeout(15000)
    });
  } catch {
    // A failed heartbeat must never break the reconcile loop. Kuma will treat
    // it as a miss, which is the correct conservative outcome.
  }
}

export async function runReconcileOnce() {
  const url = resolveReconcileUrl();
  const token = (process.env.BACKUP_RECONCILE_TOKEN || "").trim();
  const limit = toPositiveInt(process.env.BACKUP_RECONCILE_LIMIT, 200);

  if (!token) {
    throw new Error("BACKUP_RECONCILE_TOKEN is required");
  }

  const endpoint = `${url}${url.includes("?") ? "&" : "?"}limit=${limit}`;
  const response = await fetch(endpoint, {
    method: "POST",
    headers: {
      Authorization: `Bearer ${token}`,
      Accept: "application/json"
    }
  });

  let payload = null;
  try {
    payload = await response.json();
  } catch {
    payload = null;
  }

  if (!response.ok) {
    const message = payload && typeof payload === "object" && payload !== null && typeof payload.error === "string"
      ? payload.error
      : `HTTP ${response.status}`;
    throw new Error(`backup reconcile failed: ${message}`);
  }

  const scanned = payload && typeof payload === "object" && payload !== null && typeof payload.scanned === "number"
    ? payload.scanned
    : 0;
  const autoProvisioned = payload && typeof payload === "object" && payload !== null && typeof payload.autoProvisioned === "number"
    ? payload.autoProvisioned
    : 0;
  const alreadyConfigured = payload && typeof payload === "object" && payload !== null && typeof payload.alreadyConfigured === "number"
    ? payload.alreadyConfigured
    : 0;
  const failed = payload && typeof payload === "object" && payload !== null && typeof payload.failed === "number"
    ? payload.failed
    : 0;

  // Scheduled backups are the whole point of this loop, so they belong in the
  // line. Without them a pass that started nothing, or silently skipped every
  // site, looks identical to a healthy one.
  // A cold run whose Coolify calls all came back empty reports scanned=43 with
  // zero of everything and failed=0 — indistinguishable from a healthy pass
  // unless the completeness flag is on the line.
  const lifecycle = payload && typeof payload === "object" ? payload.lifecycle : null;
  const indexComplete = lifecycle && typeof lifecycle === "object" ? lifecycle.indexComplete !== false : true;

  const sched = payload && typeof payload === "object" ? payload.scheduledBackups : null;
  const started = sched && Array.isArray(sched.started) ? sched.started : [];
  const skipped = sched && Array.isArray(sched.skipped) ? sched.skipped : [];

  // Runs abandoned by the stale sweep. A site whose backup job died without
  // reporting is blocked from backing up until this clears it, so a pass that
  // had to clear one is worth seeing: a number that keeps climbing means jobs
  // are dying, not that the sweep is working.
  const abandoned = payload && typeof payload === "object" ? payload.abandonedRuns : null;
  const abandonedBackups = abandoned && typeof abandoned.backups === "number" ? abandoned.backups : 0;
  const abandonedRestores = abandoned && typeof abandoned.restores === "number" ? abandoned.restores : 0;

  const rehearsal = payload && typeof payload === "object" ? payload.rehearsal : null;

  // A pass that could not see the platform is not a healthy pass, even though
  // it "succeeded" — reporting up here would mask exactly the blindness the
  // incomplete-index warning exists to surface.
  await heartbeat(
    indexComplete && failed === 0 ? "up" : "down",
    `scanned=${scanned} started=${started.length} failed=${failed}`
  );

  console.log(
    `[backup-reconcile] scanned=${scanned} autoProvisioned=${autoProvisioned} ` +
      `alreadyConfigured=${alreadyConfigured} failed=${failed} ` +
      `backupsStarted=${started.length}${started.length ? `(${started.join(",")})` : ""} ` +
      `backupsSkipped=${skipped.length}${skipped.length ? `(${skipped.join(",")})` : ""}` +
      (abandonedBackups || abandonedRestores
        ? ` abandoned=${abandonedBackups}backup/${abandonedRestores}restore`
        : "") +
      // Which backup was rehearsed, and how many are still unproven. A due
      // count that never falls means rehearsals are not keeping up.
      (rehearsal && rehearsal.enabled
        ? ` rehearsal=${rehearsal.started || "none"}(due:${rehearsal.due ?? 0})`
        : "") +
      (indexComplete ? "" : " WARNING=incomplete_resource_index")
  );
}

async function runWithSchedule() {
  const intervalMinutes = toPositiveInt(process.env.BACKUP_RECONCILE_INTERVAL_MINUTES, 60);
  const intervalMs = intervalMinutes * 60 * 1000;
  const runImmediate = (process.env.BACKUP_RECONCILE_RUN_IMMEDIATE || "true").trim().toLowerCase() !== "false";

  console.log(`[backup-reconcile] scheduler enabled (every ${intervalMinutes} minute(s))`);

  if (runImmediate) {
    // The scheduler starts alongside the web server, so the first attempt
    // usually loses the race and 502s. Without a retry the platform is blind
    // for a full interval after every deploy, which is exactly when a backup
    // is most likely to be due.
    const attempts = toPositiveInt(process.env.BACKUP_RECONCILE_STARTUP_ATTEMPTS, 5);
    const backoffMs = toPositiveInt(process.env.BACKUP_RECONCILE_STARTUP_BACKOFF_MS, 15000);
    let ran = false;
    for (let attempt = 1; attempt <= attempts; attempt += 1) {
      try {
        await runReconcileOnce();
        ran = true;
        break;
      } catch (error) {
        const message = error instanceof Error ? error.message : String(error);
        if (attempt === attempts) {
          console.error(`[backup-reconcile] initial run failed after ${attempts} attempts: ${message}`);
        } else {
          console.warn(`[backup-reconcile] initial run attempt ${attempt}/${attempts} failed (${message}); retrying in ${backoffMs}ms`);
          await new Promise((resolve) => setTimeout(resolve, backoffMs));
        }
      }
    }
    if (ran) {
      console.log("[backup-reconcile] initial run completed");
    }
  }

  setInterval(async () => {
    try {
      await runReconcileOnce();
    } catch (error) {
      console.error(`[backup-reconcile] scheduled run failed: ${error instanceof Error ? error.message : String(error)}`);
    }
  }, intervalMs);
}

// Run only when executed directly; the worker imports runReconcileOnce.
if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  if (process.argv.includes("--once")) {
    try {
      await runReconcileOnce();
      process.exit(0);
    } catch (error) {
      console.error(`[backup-reconcile] ${error instanceof Error ? error.message : String(error)}`);
      process.exit(1);
    }
  } else {
    await runWithSchedule();
  }
}
