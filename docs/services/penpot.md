# Penpot

[← Services Reference](../11-services-reference.md) | [Home](../../setup.md)

---

**Purpose:** Self-hosted design and prototyping tool (Figma alternative), real-time collaborative.
**Port:** `8131` (host) → `8080` (container, on `penpot-frontend`) | **Data:** `service_data/data/penpot/assets/` | **Requires:** Postgres, Redis (Valkey)

**Database:** on the shared Postgres server ([shared-postgres](shared-postgres.md)), not its own container — since 2026-10-01. `homeserver.py` starts `shared-postgres` before this service and creates its database and login from `penpot` (fixed), `penpot` (fixed), `POSTGRES_PASSWORD` in `services/penpot/.env` (the `shared_db` entry in `services.json`); snapshots include a dump of just this service's database.


## Setup

```bash
cp services/penpot/.env.example services/penpot/.env
# set POSTGRES_PASSWORD and PENPOT_SECRET_KEY (python3 -c "import secrets; print(secrets.token_urlsafe(64))")
uv run homeserver.py dev up penpot
```

Open `https://penpot.<domain>/` (or `http://<host>:8131` in dev) and create the first account.

**Permissions, handled automatically**: penpot-backend and penpot-frontend both run as a hardcoded `penpot` user (uid `1001`, gid `1001` — confirmed via `/etc/passwd` inside the container) with no root fallback, so neither could self-heal `assets/` (shared by both, same bind mount) if recreated root-owned (e.g. after a wipe/`--fresh` restart). `penpot-permissions` (a one-shot `alpine` init container, same pattern as `firefly-permissions`) `chown`s it on every start, before `penpot-backend` starts (`penpot-frontend` already depends on `penpot-backend`, so it's covered transitively) — verified live by wiping `assets/` and confirming a clean, correctly-owned restart.

## Registration

`disable-registration` is already in `PENPOT_FLAGS` by default — closed from the start (officially described as recommended for demo instances rather than hardened production use, but reasonable for a personal instance). Create your first account before this matters, or briefly remove the flag to do so. To add another account later without reopening public registration, use Penpot's own team-invitation flow instead — from inside an existing team, **Members → Invite** sends an email invite that works regardless of `disable-registration` (that flag only blocks the public sign-up page, not invites to an existing team).

## Architecture — 4 containers + shared Postgres

- Postgres — app metadata, in the `penpot` database on `shared-postgres` (database and user are fixed as `penpot`).
- `penpot-redis` (Valkey) — websocket notifications/caching.
- `penpot-backend` — API server, handles asset storage (`assets-fs` backend, writes to the shared `assets` volume).
- `penpot-exporter` — headless-browser-based PDF/PNG export, talks to the frontend internally.
- `penpot-frontend` — the actual web UI + reverse-proxies to backend/exporter internally; this is what `nginx-plain` and the landing-page health check point at.

Two services from the official upstream compose are deliberately **not** included: `penpot-mcp` (Model Context Protocol server for AI tool integration — opt-in, not needed for normal use) and `penpot-mailcatch` (a dev-only SMTP-catching tool for testing emails without a real mail server — replaced here by real `PENPOT_SMTP_*` settings in `.env`).

### Admin Console is off (2.20+)

Penpot 2.20 turns the **Admin Console** on by default (`:admin-console` in `common/flags.cljc`). The backend and the
frontend's nginx then refuse to start unless a `penpot-admin-console` container exists. The live test on 2026-12-11
found this: the backend crash-looped on `admin-console consumer not configured, missing :admin-console-uri`, and the
frontend on `host not found in upstream "penpot-admin-console"`.

That console is the back office of **Penpot Enterprise**, the paid plan
([enterprise-plan docs](https://github.com/penpot/penpot/blob/2.20.0/docs/user-guide/account-teams/enterprise-plan.njk)).
It ships as a closed-source image with database access, so this stack doesn't run it. Instead `PENPOT_FLAGS` includes
`disable-admin-console`, the switch both sides honour: the frontend's `nginx-entrypoint.sh` drops the route, and the
backend's consumer skips on the flag. The frontend now receives `PENPOT_FLAGS` too, as in upstream's compose.

The new **MCP** server (`penpot-mcp`) is opt-in: the frontend only routes to it with `enable-mcp`, so it isn't added
either.

## Using it day to day

No confirmed official mobile app as of this check (a mobile app has been a long-standing community feature request, not something shipped) — `https://penpot.${DOMAIN}` in a browser is the primary way in on any platform. A community plugin, **Mockup Mirror**, pairs with a companion Android app to preview a design live on a physical device during design work, if that specific workflow is wanted.

- **Teams → Projects → Files** is the hierarchy — a Team is the collaboration boundary (who can see what), Projects group related Files within a team.
- **Real-time collaborative editing** — multiple people editing the same file see each other's cursors/selections live.
- **Components and design tokens** let a reusable element (a button, a color) update everywhere it's used from one edit, same concept as Figma's components.
- **Export/prototyping**: `penpot-exporter` (a separate container in this stack) handles PDF/PNG export and prototype-flow rendering — if exports fail while everything else works, check that container specifically (see "Architecture" above, it needs `PENPOT_SECRET_KEY` set too).

## Notes

- **2.20.0 (2026-12-10, from 2.19.5):** `PENPOT_FILE_DATA_BACKEND` is `db` now; `legacy-db` became read-only in 2.20 (Penpot reads it as `db` and logs a warning). An existing `.env` with `legacy-db` keeps working, but change it to `db`. The upgrade's boot migrations (file_change partitioning, a new storage pointer column) are one-way: `make update s=penpot` snapshots first, and that snapshot is the only way back.
- `PENPOT_SECRET_KEY` derives every other internal key — losing or changing it invalidates every active session and pending invitation. **Both `penpot-backend` and `penpot-exporter` need it set**, not just the backend — the exporter crash-loops with a `missing-key :secret-key` schema error otherwise (confirmed while verifying this setup).
- SMTP (`PENPOT_SMTP_*`) is required for invitations/notifications to actually send, but setting the host/port/credentials alone does nothing — Penpot only turns SMTP on via the `enable-smtp` flag in `PENPOT_FLAGS`, not a separate on/off env var. (An earlier version of this file had an inert `PENPOT_SMTP_ENABLED` var that Penpot never reads — caught and removed while backfilling this doc.)
- **Frontend healthcheck uses bash, not wget:** `penpotapp/frontend` 2.18 (Debian trixie base) ships no `wget`/`curl`/`nc`, so the old `wget` check could never pass, and `up` timed out with the frontend "unhealthy" while serving pages fine. It now opens `/dev/tcp/127.0.0.1/8080`, sends `GET /` and requires `200` (fixed 2026-10-01).
- **Backend healthcheck:** `curl http://localhost:6060/readyz`, Penpot's own readiness endpoint and the same check Penpot's own `docker-compose.yaml` uses. `penpot-exporter` has none, as upstream (added 2026-10-02).
- No confirmed dedicated health endpoint on the frontend — the compose healthcheck and landing-page health route both just check that `/` responds (Penpot's own backend health endpoint isn't exposed through the frontend/nginx layer, only on direct backend access).

---

[← Services Reference](../11-services-reference.md) | [Home](../../setup.md)

## Memory limits

`compose.yml` caps these containers with `deploy.resources.limits.memory` (added 2026-11-08): `penpot-redis` 256M, `penpot-permissions` 64M, `penpot-backend` 2G, `penpot-exporter` 1G, `penpot-frontend` 256M. Limits are sized from measured idle with headroom, or upstream's documented minimum where one exists; a backstop against one container exhausting host RAM — raise it if `docker inspect <name> --format '{{.State.OOMKilled}}'` shows true.
