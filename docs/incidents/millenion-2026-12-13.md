# Incident: cryptominer in millenionfitness.com (Next.js), 2026-12-13

| | |
|---|---|
| Status | Contained, patched and redeployed. Owner follow-ups open (see below). |
| Site | millenionfitness.com: Coolify app "Millenion Fitness" (id 8), repo `Manifest-FTS/Millenion-Fitness` |
| Host | Client-app host `manifestfts-s01-or` (5.78.216.68) |
| Severity | High: remote code execution as root inside the app container; no host compromise found |
| Detected by | Performance profiling: one container held about 98% CPU on the shared host |
| Evidence | `/root/security-incidents/millenion-20261213/` on the client host (root-only) |

## What happened

The app ran **Next.js 15.5.3**. That version is vulnerable to the React Server
Components "React2Shell" remote code execution (CVE-2025-55182 / CVE-2025-66478),
which lets an unauthenticated request run code on the server.

An attacker used it to install a Monero miner with tor-based command and
control and a self-healing watchdog. There were older miner remnants in the
container: `/var/tmp/cpu-logind`, dated March, and an xmrig `config.json`, dated
August. So this container had been reinfected more than once.

## Indicators of compromise

| Item | Detail |
|---|---|
| Miner | memfd binary disguised as `redis-server` (`/memfd:` exe), sha256 `90e89436baf14dfb5c8dd907f41e49e8b8f87caef4d8c49a2e85a3cc2b41d62a`, connected to pool `141.98.190.57:443` |
| Tor | `/var/lib/.kworkerd/.d/tor`, sha256 `53d4b93e080ab61d894ced8c1d2895f5369033f04dcb551e01eea07856ef4b21`, connected to `141.94.36.111:443`, SOCKS on `127.0.0.1:9151` |
| Watchdog | `/var/tmp/.guard` running as fake `[kworker/u16:2]`, sha256 `e0a01ab56b51ac3d2d8259a16743d923c99e0ea56cfff2d29c00082bbcb6e2e6` |
| Payload source | `https://pub-d619ce1f64de492eb1dbbcef3356b789.r2.dev/assets/{guard,kworkerd.enc}` |
| C2 | `*.b32.i2p:443` and a `turbo-gateway.com` beacon |
| Persistence | `/root/.profile` hook, launcher script, `pakchoi ALL=(ALL) NOPASSWD:ALL` sudoers entry, systemd units inside the container |
| Old remnants | `/var/tmp/cpu-logind` (March) and xmrig `config.json` (August) |

The container was not privileged, had no added capabilities and no Docker
socket or host bind mounts. Host processes, cron, systemd, SSH keys and the
other containers showed no indicators.

## Actions taken (2026-12-13 UTC)

1. **Preserved evidence:** executables, hashes, environment and status
   snapshots, network connections, `docker diff` and a tarball of the dropped
   artifacts.
2. **Contained:**
   - killed the watchdog, then the miner and tor;
   - removed the dropped files and persistence;
   - blocked `141.98.190.57` and `141.94.36.111` in `iptables` `DOCKER-USER`.
3. **Patched:** upgraded `next` 15.5.3 to 15.5.29 and `react`/`react-dom` to
   19.1.10 (Millenion-Fitness PR #2, `dad70b0`). Coolify auto-deployed it and
   the container was rebuilt from git.
4. **Verified:**
   - the new container runs Next 15.5.29 with no indicators;
   - the site returns 200;
   - a process IOC sweep of every container on both hosts found only this app
     affected;
   - every other Next.js app is on a non-vulnerable or patched version.
5. **Improved performance:** homepage Sanity fetches now run in parallel
   (PR #3, `0d5e55d`).
6. **Added detection:**
   - added the [process IOC scanner](../../scripts/host/container-process-ioc-scan.py)
     with a 15-minute timer and Jongo admin alerts;
   - added the [container-compromise runbook](../wordpress-security-policy.md#container-compromise-any-app-runtime).

## Owner follow-ups (Arun)

1. **Rotate the secrets** from the container environment, because the attacker
   had root in the container:
   - `STRIPE_SECRET_KEY` (and review recent Stripe events);
   - `SMTP2GO_API_KEY`;
   - `EMAILOCTOPUS_API_KEY`.

   Update them in Coolify and redeploy.
2. Keep Next.js on the newest 15.5.x patch. Enable Dependabot or Renovate on
   the repo.
3. Move the homepage from `force-dynamic` to ISR with Sanity webhook
   revalidation, so pages are served from cache.
4. Review the Stripe account for unexpected API keys or webhooks created since
   March.
5. Keep the evidence until the review closes, then delete it from the host.
