# OpenProject

[← Services Reference](../11-services-reference.md) | [Home](../../setup.md)

---

**Purpose:** Project management with Gantt charts, wikis, and issue tracking.
**Port:** `8099` (host) → `80` (container) | **Data:** `service_data/data/openproject/` | **Requires:** 4096MB (4GB) stated minimum per OpenProject's own docs, bundled Postgres — corrected from a previous, lower unverified figure in this doc

## Setup

```bash
cp services/openproject/.env.example services/openproject/.env
# generate: openssl rand -hex 64 → SECRET_KEY_BASE
uv run homeserver.py dev up openproject
```

## Default login

`admin` / `admin` — **change immediately** on first login.

To set a real name/email/password from the start instead (fresh installs
only — see `.env.example`'s commented `OPENPROJECT_SEED_ADMIN_USER_*`
block), fill those in **before** the first `up openproject`. They're seed
vars: only read during the initial `db:seeds` run that creates the
database, so setting them on an already-running instance has no effect —
change the password via the UI instead (Administration → Users, or your
own account settings). Note there's no seed var for the *login* itself —
OpenProject hardcodes it to `admin` regardless of what
`OPENPROJECT_SEED_ADMIN_USER_NAME`/`_MAIL` are set to.

**However you get in — default `admin`/`admin`, or a seeded password —
`OPENPROJECT_SEED_ADMIN_USER_PASSWORD_RESET` defaults to `true`, so
OpenProject forces a password change screen on first login either way.**
Setting it to `false` in `.env` (fresh installs only, same caveat as
above) skips that prompt and lets the seeded password be used as-is.

## Registration

`SELF_REGISTRATION` in `.env`, default `0` (disabled) — the seeded `admin` account above means public self-registration is never needed to get started. Add more accounts as `admin` instead: **Administration → Users → New user**, works regardless of `SELF_REGISTRATION`. Other accepted values if open registration is ever wanted: `2` (email activation required), `3` (manual admin approval), `4` (automatic — anyone who signs up is active immediately).

## Connecting the mobile app (Android — beta)

OpenProject Mobile (beta, [Google Play](https://play.google.com/store/apps/details?id=org.openproject.app)) connects to any on-premises instance with API access enabled — on first launch, choose a self-hosted server and enter `https://openproject.${DOMAIN}`, then log in with the same account used on the web. Covers work packages (create/edit/comment/attach files/log time), with direct camera capture and local notifications. Still beta as of this check (last Android update mid-2026) — expect rough edges. No separate iOS listing was confirmed at time of writing; check the [OpenProject mobile app guide](https://www.openproject.org/docs/mobile-app-guide/) for current platform availability before assuming iOS support.

## Health endpoint

`services/openproject/compose.yml`'s healthcheck hits `http://localhost:80/health_checks/default` — OpenProject's own built-in Rails health-check endpoint, returns 200 when the app and its bundled Postgres are both reachable.

## Implementation note — cache store

The all-in-one image uses memcached for the Rails cache (`OPENPROJECT_RAILS__CACHE__STORE=memcache` in its Dockerfile) and runs memcached itself. Don't set `file_store`: until 2026-12-11 `.env.example` did, wrongly labelled as the image default (it is the slim image's). On a fresh install the start script runs migrations as root and the seed as `app`, so the shared `/app/tmp/cache` became root-owned and the seed aborted on `Permission denied @ dir_s_mkdir - /app/tmp/cache/...`, until a restart chowned it.

## Implementation note — HTTPS behind Cloudflare

`OPENPROJECT_HTTPS` must be `"true"` when running behind Cloudflare/any TLS-terminating proxy. This is OpenProject's own documented env var for telling Rails the connection is secure, independent of the `X-Forwarded-Proto` header the proxy sends. Leaving it `"false"` while the proxy claims `https` is contradictory and causes broken links/redirect issues.

## Implementation note — bundled Postgres

The single `openproject` container runs its own internal Postgres rather than using a separate `openproject-db` container like most other services in this stack. Its data lives in the named volume `openproject-pgdata` (`/var/openproject/pgdata`), which already follows the same named-volume-not-bind-mount rule as a standalone DB container, for the same reason (see the `homeserver-postgres` skill).

**Memory cap:** `deploy.resources.limits.memory: 3G` — **this is already below OpenProject's own stated 4GB minimum** (see top of doc, openproject.org/docs/installation-and-operations/system-requirements/). It's a backstop cap rather than internal Postgres tuning (the bundled Postgres isn't separately configurable the way a standalone `<service>-db` container's `command:` flags would be). **Measured idle usage is already 1.94GB (65% of the 3G cap) with zero users** — real risk of OOM-kill under actual multi-user load. Raise the cap to at least 4G if that happens; recreate just this container after changing it: `docker compose -f compose.yml -f compose.prod.yml up -d --no-deps openproject`.

---

[← Services Reference](../11-services-reference.md) | [Home](../../setup.md)
