# AppFlowy

[← Services Reference](../11-services-reference.md) | [Home](../../setup.md)

---

**Purpose:** Open-source Notion alternative — docs, databases, kanban, and AI writing tools.
**Port:** `8103` (host) → `80` (container, `appflowy-nginx`) | **Data:** `service_data/data/appflowy/` | **Requires:** Postgres (pgvector) + Redis + MinIO | **Memory:** capped in compose.yml (added 2026-11-08): `appflowy-db` 1G, `appflowy-redis` 256M, `appflowy-minio` 1G, `appflowy-minio-setup` 128M, `appflowy-gotrue` 256M, `appflowy-cloud` 1G, `appflowy-web` 256M, `appflowy-admin` 256M, `appflowy-nginx` 128M; measured idle ~509MB across all 8 containers (appflowy-cloud is the largest single piece at ~218MB). No official RAM figure exists upstream — AppFlowy's own `docker-compose.yml` uses unpinned `latest` tags with no published resource spec, so treat any number here (including this one) as observed, not guaranteed 

## Setup

```bash
cp services/appflowy/.env.example services/appflowy/.env
# generate: openssl rand -hex 32 → GOTRUE_JWT_SECRET
# set POSTGRES_PASSWORD and MINIO_ROOT_PASSWORD
mkdir -p service_data/data/appflowy/minio
uv run homeserver.py dev up appflowy
```

## First login

- Browse to `http://<ip>:8103` — create account and workspace
- Admin UI: `http://<ip>:8103/web/` — manage users and workspaces
- GoTrue auth: `https://appflowy.yourdomain.com/gotrue/`
- Desktop/mobile clients connect directly to `https://appflowy.yourdomain.com`

## Connecting the desktop/mobile apps

Install the official [AppFlowy app](https://appflowy.io/download) (desktop: Mac/Windows/Linux; mobile: iOS/Android), then in-app: **Settings → Cloud Settings → Custom Cloud Server** → enter `https://appflowy.${DOMAIN}` exactly, including the `https://` prefix (a mismatch here — e.g. missing protocol or a trailing slash — is a common cause of login failing against a self-hosted instance). Log in with the same account created via the web UI in "First login" above. Workspaces/docs sync the same whether accessed through the app or the web UI at `http://<ip>:8103`.

> The `appflowy-minio-setup` container runs once to create the `appflowy` S3 bucket, then exits — this is normal, not a crash.

> **MinIO image: `pgsty/minio` (and `pgsty/mc`), since 2026-10-01.** Docker Hub stopped serving `minio/minio`/`minio/mc` ("pull access denied"), and `quay.io/minio/*` has no tags. `pgsty/*` is a community rebuild of the same MinIO binaries (same on-disk format, ships `curl` so the healthcheck is unchanged). Check its tags on Docker Hub when bumping.

## Architecture

Multi-container: postgres (pgvector), redis, minio, gotrue, appflowy-cloud, appflowy-web, admin-frontend, nginx. `GOTRUE_JWT_SECRET` must be at least 32 chars and **identical** across gotrue and appflowy-cloud (`openssl rand -hex 32`).

### Compatible image versions

All services below must stay in sync. `appflowy_web` uses its own versioning scheme. The 0.18 set below was bumped on 2026-09-30.

| Service | Image | Version | Notes |
| --- | --- | --- | --- |
| Cloud backend | `appflowyinc/appflowy_cloud` | `0.22.8` | Same release line as gotrue (2026-12-10: newest tag, the set Docker Hub's `latest` points at; upstream's compose uses `latest`) |
| Auth service | `appflowyinc/gotrue` | `0.22.7` | 0.22.2 → 0.22.7 on 2026-12-10; 0.18.11 → 0.22.2 on 2026-11-29. Earlier: bumped from `0.17.9` together with admin on 2026-09-30 once `admin_frontend` shipped a `0.18.x` |
| Admin UI | `appflowyinc/admin_frontend` | `0.22.2` | Keep on the same `0.x` line as gotrue (patch numbers differ upstream) |
| Web frontend | `appflowyinc/appflowy_web` | `0.22.5` | Own versioning scheme — nginx rewrite handles path differences |
| Database | `pgvector/pgvector` | `pg16` | — |
| Cache | `valkey/valkey` | `9.1.2-alpine` | Redis-protocol drop-in ([managed-cloud parity](../10-new-services.md#managed-cloud-parity-orchestrators-and-backing-services)) |

> **WebSocket path difference:** `appflowy_web:0.15.5` sends WebSocket requests to `/ws/{workspace_id}/` but `appflowy_cloud:0.16.x` changed to `/ws/v2/{workspace_id}`. The internal nginx (`appflowy/nginx.conf`) rewrites the path automatically.

## Known issues and fixes

- **`appflowy_cloud` 0.18 needs `APPFLOWY_S3_PRESIGNED_URL_ENDPOINT`** and refuses to start without it ("Public Form uploads with MinIO require APPFLOWY_S3_PRESIGNED_URL_ENDPOINT"). It's set to `https://appflowy.${DOMAIN}/minio-api`, and `nginx.conf` has the matching `/minio-api/` block. Both are taken from AppFlowy-Cloud's own `deploy.env` and `nginx.conf`, including setting `Host` to the internal MinIO host, because the presigned URLs are signed against it. This was found on the 2026-10-02 fresh-install run, after the 0.17 → 0.18 bump.
- **Healthchecks:** `appflowy-gotrue` uses `curl http://127.0.0.1:9999/health` (same as upstream). `appflowy-web` and `appflowy-admin` deliberately have **none**, matching AppFlowy-Cloud's own compose: they're static frontends behind `appflowy-nginx`, whose check covers them. A self-made check failed here, because web answers `/` with a 302 and admin answers `/` with a 404.

### "Database error finding user" on signup

GoTrue's own migrations always fully-qualify their schema (`{{Namespace}}.users`, baked into the Go template, default namespace `auth`), so they're unaffected by `search_path`. But GoTrue's everyday runtime queries (login, etc.) and its own internal migration-tracking table lookup are unqualified and depend on the DB connection's `search_path` resolving to `auth` — without it you get `relation "users" does not exist` on login even though the tables clearly exist.

AppFlowy Cloud (the Rust service)'s sqlx migrations, on the other hand, assume unqualified names resolve to `public` — a later migration hardcodes `public.af_user`. Since both services share the same DB role, a role-wide `ALTER ROLE ... SET search_path` (an earlier version of this setup) forces one choice for both and breaks the other.

**Fix:** scope `search_path=auth` to **only** GoTrue's own connection string: `?search_path=auth` on `GOTRUE_DB_DATABASE_URL`, the form AppFlowy-Cloud's own `deploy.env` uses for `GOTRUE_DATABASE_URL` (pgx sends it as a session setting at connect), leaving `APPFLOWY_DATABASE_URL` (and the role default) at plain `public`. This is baked directly into `GOTRUE_DB_DATABASE_URL` in `compose.yml`, so it applies automatically on every start — no init script involved.

**Changed 2026-12-11.** This used libpq's `?options=-c%20search_path%3Dauth%2Cpublic` form until the live test: gotrue 0.22.7 moved to the pgx v5 driver, which refuses that parameter, so gotrue exited before creating the `auth` schema and appflowy-cloud crash-looped on `schema "auth" does not exist`. Upstream's `?search_path=auth` fixes both.

### Migration tracking split — applies when upgrading or after container recreation on an existing DB

AppFlowy uses two migration trackers:

| Service | Tracking table | Schema |
| --- | --- | --- |
| GoTrue | `schema_migrations` | `auth` (pre-seeded 55 rows) and `public` (full 70 rows) |
| AppFlowy Cloud | `_sqlx_migrations` | `auth` (pre-seeded 8 rows) and `public` (full 144 rows) |

After setting `search_path` on an existing DB, both services find the incomplete `auth.*` tables first and try to re-run already-applied migrations → GoTrue fails with `column "client_id" does not exist`, AppFlowy Cloud fails with `trigger "af_workspace_after_insert" already exists`.

**Fix:** sync both migration tables, then restart:

```bash
docker exec appflowy-db psql -U appflowy -d appflowy -c "
INSERT INTO auth.schema_migrations (version)
SELECT version FROM public.schema_migrations
WHERE version NOT IN (SELECT version FROM auth.schema_migrations);

INSERT INTO auth._sqlx_migrations (version, description, installed_on, success, checksum, execution_time)
SELECT version, description, installed_on, success, checksum, execution_time
FROM public._sqlx_migrations
WHERE version NOT IN (SELECT version FROM auth._sqlx_migrations);
"
docker restart appflowy-gotrue appflowy-cloud
```

### Full data wipe and fresh start

```bash
uv run homeserver.py prod down appflowy
sudo rm -rf ~/homeserver/service_data/data/appflowy/
docker volume rm appflowy-postgres appflowy-redis-alpine
mkdir -p ~/homeserver/service_data/data/appflowy/minio
uv run homeserver.py prod up appflowy
```

After a clean wipe, the `search_path` fix (baked into `GOTRUE_DB_DATABASE_URL` in `compose.yml`) applies automatically — everything works without manual steps.

### Stale gotrue IP after recreation

Recreating `appflowy-gotrue` alone leaves `appflowy-nginx` with a stale cached IP for it (502s on `/gotrue/*`):

```bash
docker restart appflowy-nginx
```

Run this after any `appflowy-gotrue` container recreation.

---

[← Services Reference](../11-services-reference.md) | [Home](../../setup.md)
