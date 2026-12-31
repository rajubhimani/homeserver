# Vaultwarden

[← Services Reference](../11-services-reference.md) | [Home](../../setup.md)

---

**Purpose:** Self-hosted password manager (Bitwarden-compatible).
**Port:** `8200` (host) → `80` (container) | **Data:** `service_data/data/vaultwarden/` | **Requires:** — | **Memory:** capped in compose.yml (added 2026-11-08): `vaultwarden` 256M; measured idle ~14MB 

## Setup

```bash
cp services/vaultwarden/.env.example services/vaultwarden/.env
# set ADMIN_TOKEN (openssl rand -base64 48)
uv run homeserver.py dev up vaultwarden
```

Its address follows `ACCESS` ([03](../03-access.md)): `https://vaultwarden.<domain>`, or `http://vaultwarden.localhost` with `ACCESS=local`.

**First login:** `SIGNUPS_ALLOWED` defaults to `false` (closed) — set it to `true` first, `up`/restart, browse to `https://vaultwarden.${DOMAIN}` (or `http://<ip>:8200` in dev) and register your first account directly on that page, then set it back to `false` and restart. See Registration below for adding more accounts afterward without reopening public signup.

## Health endpoint

Confirmed live against the running container (`vaultwarden/server:1.37.2`, unchanged in 1.37.3): the image ships its own `/healthcheck.sh` baked into `CMD` (60s interval, 10s timeout). `compose.yml` keeps that command and only retunes its timing (no `test:`; `start_period: 30s`, `start_interval: 2s`). Without that, the first check came a full minute after start, so every start waited 60s (measured 2026-10-03, now 5s). The script curls `http://localhost:80/alive` (reading `ROCKET_PORT`/`DOMAIN` from the container's own env/`config.json` to build the URL) and exits non-zero on anything but success.

`GET /alive` returns HTTP `200` with a bare JSON timestamp string, e.g. `"2026-08-21T22:37:44.046902Z"` — confirmed both with `docker exec vaultwarden curl http://localhost:80/alive` and with `curl http://localhost:8200/alive` from the host (dev port). `docker ps` / `docker inspect` reports the container as `healthy` accordingly.

## Admin panel

`http://<ip>:8200/admin` → enter `ADMIN_TOKEN`.

## Registration

`.env.example` ships with `SIGNUPS_ALLOWED=false` (closed) — add every account after the first via the admin panel → Users → Invite instead (see Admin panel above for the `ADMIN_TOKEN` login). Set it back to `true` only if open self-signup is actually wanted.

## Making devices actually use it

Vaultwarden implements the real Bitwarden server API, so every **official Bitwarden client** — not a Vaultwarden-specific app — works against it unmodified, once pointed at this server instead of bitwarden.com. Confirmed against Bitwarden's own current Help Center (`bitwarden.com/help/change-client-environment`), not assumed from memory — the exact dropdown label differs by client, which a previous pass over this doc got wrong (see below).

- **Browser extension (Chrome, Firefox, Edge, Safari, Brave, etc.):** install "Bitwarden Password Manager" from that browser's extension store. On the login screen, click **Logging in on** → select **Self-hosted** from the dropdown, then enter the server URL *with* the scheme — `https://vaultwarden.${DOMAIN}` (a bare hostname or `http://` is rejected) — and **Save**. Then log in with the account created above.
- **Mobile app (Android/iOS):** install "Bitwarden Password Manager" — Android via Google Play, iOS via the App Store. Same self-hosted flow as the extension: on the login screen tap **Logging in on** → **Self-hosted**, enter `https://vaultwarden.${DOMAIN}`, then log in. Not independently installed/tested live as part of this pass (no test device available) — flow taken directly from Bitwarden's current Help Center, not assumed from memory.
- **Desktop app (Windows/macOS/Linux) — different dropdown label, corrected here:** the desktop app's equivalent control is labeled **Accessing**, not **Logging in on** (a previous pass over this doc incorrectly claimed it was "the identical field"). On the login screen, select **Accessing** → **Self-hosted**, enter `https://vaultwarden.${DOMAIN}`, and **Save**. Also not independently installed/tested live — taken from Bitwarden's Help Center.
- **Managed/enterprise deployments only:** the self-hosted URL can be pre-configured via browser policy instead of typing it in by hand (extension ID `nngceckbapebfimnlniiiahkandclblb`, policy key `base` set to the server URL) — not needed for a normal single-user setup, only worth knowing if ever deploying this to multiple managed devices at once.

### Client version compatibility with this stack's pinned Vaultwarden version

This stack pins `vaultwarden/server:1.37.5` (bumped 2026-10-11; a security release fixing seven advisories, mostly organization-related, up to High. Its reverse-proxy note only changes `IP_HEADER=X-Forwarded-For` handling, so our single-value `CF-Connecting-IP` is unaffected). Checked directly against Vaultwarden's own GitHub release notes (not assumed): 1.37.0 first required newer Bitwarden clients (2026.7.0+, an updated `/identity/accounts/prelogin` flow, updated registration requests, and a `vnext` policy format); 1.37.2 is a maintenance release on top (Debian build fix, sendmail permission-check fix, login logs now include the user's email) that states it's *"required for support with clients with version 2026.8.0+"*; 1.37.3 (bumped 2026-09-28) adds security fixes on top — remembered-2FA tokens are revoked when credentials or 2FA change, and prelogin/auth-request endpoints are rate-limited. Running 1.37.3 means current Bitwarden clients are expected to work correctly against this instance — if a client ever reports a login/registration failure after an autoupdate, the Vaultwarden image pin here (not the client) is the first thing to check.

## Using it day to day

Confirmed against Bitwarden's own current Help Center, not assumed from memory.

- **Organizations (sharing with others):** in the web vault, **New organization** creates a shared space with its own **Admin Console** for managing members and items. Free/self-hosted plans cover the basics needed here — invite members from the Admin Console's Members page, then move or share vault items into the organization so members other than you can see them.
- **Collections:** shared-folder equivalents inside an organization — create one under the org's Collections page, then assign members/groups to it with their own permission level (view vs. edit). An item can belong to several collections; a member only sees the collections they've been granted access to, so collections are the actual sharing/access-control unit, not the organization membership alone.
- **Admin panel vs. vault login — these are separate accounts/purposes.** The `/admin` panel (gated by `ADMIN_TOKEN`, see above) is instance-level administration: user list, diagnostics, disabling accounts, server config overrides. It has no vault of its own and isn't where you store or view passwords — that's the normal login at `https://vaultwarden.${DOMAIN}` with a real user account, same as any Bitwarden client.

## Real client IPs

`IP_HEADER=CF-Connecting-IP` (`.env`, since 2026-10-04; it was `X-Real-IP`). Vaultwarden logs this address for failed logins and uses it for login rate limiting. Cloudflare sets `CF-Connecting-IP` itself, so a visitor can't fake it through the tunnel, and it reaches Vaultwarden under Docker (nginx-plain) and Kubernetes (Traefik) alike. `X-Real-IP` isn't passed on by Traefik. `X-Forwarded-For` isn't safe here, because Vaultwarden takes its *first* entry, which a visitor can fake (`src/auth.rs`). Verified: a failed login through the tunnel logs the real IP.

## Fresh-install verification (2026-10-03)

Reset to an empty install, came up healthy, then restored from its `reset-backup-*` snapshot and came up healthy again: 2 users and 317 vault items restored; start time cut from 60s to 5s (timing-only healthcheck override). Procedure: [16 — MIN/CORE reset runbook](../16-min-core-reset-runbook.md).

---

[← Services Reference](../11-services-reference.md) | [Home](../../setup.md)
