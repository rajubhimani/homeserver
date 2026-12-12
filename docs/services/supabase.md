# Supabase

[← Services Reference](../11-services-reference.md) | [Home](../../setup.md)

---

**Purpose:** Self-hosted Firebase alternative — Postgres database, auth, auto-generated REST/GraphQL API, realtime subscriptions, file storage, and edge functions in one platform.
**Port:** `8133` (host) → `8000` (container, Envoy API gateway) | **Data:** `service_data/data/supabase/` + named volumes | **Requires:** nothing external — bundles its own Postgres

## The heaviest service in this stack

11 containers: `supabase-db` (Postgres), `supabase-auth` (GoTrue), `supabase-rest` (PostgREST), `supabase-realtime`, `supabase-storage`, `supabase-imgproxy`, `supabase-meta` (schema API used by Studio), `supabase-functions` (Deno edge runtime), `supabase-studio` (dashboard), `supabase-envoy` (Envoy API gateway — the single entry point everything else sits behind; also answers to the `supabase-kong` alias), `supabase-pooler` (Supavisor, connection pooling). This is genuinely on the same scale as running a small platform, not a single app — expect noticeably higher combined memory/CPU than anything else in this stack.

## Setup

The upstream project vendors several non-trivial config files (Envoy's routing config + entrypoint script under `volumes/api/envoy/`, and 7 Postgres init SQL scripts) that this service's `compose.yml` depends on directly — they're copied verbatim into `supabase/volumes/` from the official `supabase/supabase` repo (`docker/volumes/`), not reproduced by hand, to avoid subtly breaking the gateway's routing rules or Postgres's role/JWT setup.

```bash
cp services/supabase/.env.example services/supabase/.env
# generate real secrets — see the long comment block at the top of .env.example,
# or run the copied official helper: bash supabase/generate-keys.sh
uv run homeserver.py dev up supabase
```

Open `https://supabase.<domain>/` (or `http://<host>:8133` in dev). The root path is Studio's dashboard, gated by `DASHBOARD_USERNAME`/`DASHBOARD_PASSWORD` (HTTP basic auth, enforced by Envoy) — not open self-registration like most services here. API access (REST/GraphQL/Auth/Storage/Realtime) uses the `ANON_KEY`/`SERVICE_ROLE_KEY` JWTs instead.

## Using it day to day

This is a backend platform for building *your own* apps against, not an end-user app itself — there's no device/client to "connect" beyond whatever app you write using a Supabase client SDK (`ANON_KEY`/`SERVICE_ROLE_KEY` from `.env`, endpoint `https://supabase.${DOMAIN}`). Day-to-day interaction with the platform itself happens in **Studio** (the dashboard at the root path): browse/edit table data directly, write and save SQL in the SQL Editor, manage Auth users, inspect Storage buckets, and view API logs — all without touching a client library.

## Registration

There's no end-user "registration" concept at the platform level — `DASHBOARD_USERNAME`/`DASHBOARD_PASSWORD` gate the Studio dashboard (effectively single-admin), while `DISABLE_SIGNUP` in `.env` controls whether **your own app's end users** can sign up through Supabase Auth (default `true` in this repo — closed; a backend platform's whole job is normally serving public end-user signups, but that's opt-in here rather than assumed). Set it to `false` once an actual app is pointed at this instance and needs open signup. Regardless of this setting, an admin can always create a user directly from **Studio → Authentication → Users → Add User** — that path goes through the service-role API, not the public signup flow `DISABLE_SIGNUP` gates.

## Architecture — why so many pieces

- **`supabase-envoy`** is the single public entry point. Every other service is internal-only and reached through Envoy's routing (`volumes/api/envoy/lds.template.yaml` for routes and auth, `cds.yaml` for upstream addresses), which maps public paths (`/auth/v1/*`, `/rest/v1/*`, `/storage/v1/*`, `/realtime/v1/*`, `/functions/v1/*`, `/pg/*`, `/` for Studio) to the right internal container. Two local changes from upstream: `cds.yaml`'s addresses use this stack's `supabase-*` container names instead of upstream's bare service names (`auth`, `rest`, …), which would be ambiguous on the shared `homeserver` network; and the container carries a `supabase-kong` network alias, so nginx-plain/landing (which still proxy to `supabase-kong:8000`) keep working unchanged. Envoy replaced Kong upstream ([supabase/supabase discussions/48048](https://github.com/orgs/supabase/discussions/48048)); this stack switched on 2026-10-01.
- **Versions:** every image matches upstream's own `docker/docker-compose.yml` exactly (vendored here as `upstream-docker-compose.yml`, with `upstream.env.example`; kept word for word, so GitHub secret scanning skips them via `.github/secret_scanning.yml`, because they contain upstream's demo placeholder secrets). Upstream tests those as a set, so don't bump one component on its own; re-sync the set from upstream instead. `volumes/db/jwt.sql` and `webhooks.sql` were re-synced in the same pass: `jwt.sql` no longer writes the JWT secret into the readable `app.settings.jwt_secret` database setting (upstream security fix #45003), and `webhooks.sql` gives `supabase_functions_admin` usage on the `extensions` schema. The new opaque/asymmetric keys (`SUPABASE_PUBLISHABLE_KEY`, `SUPABASE_SECRET_KEY`, `*_ASYMMETRIC`) are optional: left blank, Envoy runs in legacy key mode with `ANON_KEY`/`SERVICE_ROLE_KEY`.
- **`supabase-db`** uses the custom `supabase/postgres` image (not vanilla `postgres`) — it bundles roles, extensions (`pg_net`, etc.), and schemas (`_realtime`, `_analytics`, `_supavisor`) that the 7 mounted init scripts (`roles.sql`, `jwt.sql`, `realtime.sql`, `webhooks.sql`, `_supabase.sql`, `logs.sql`, `pooler.sql`) set up on first start. DB data lives in the named volume `supabase-db-data` (never a bind mount — see the `homeserver-postgres` skill for why), not the vendored `volumes/db/` directory upstream's own instructions bind-mount to.
- **`supabase-pooler`** (Supavisor) is Supabase's connection pooler — most client libraries are meant to connect through it, not directly to `supabase-db`.
- **`supabase-realtime`**'s container name (`realtime-dev.supabase-realtime`) looks wrong but is required verbatim — Realtime parses its own hostname to determine its tenant ID.
- File uploads live under `service_data/data/supabase/storage/`, shared between `supabase-storage` and `supabase-imgproxy` (which generates transformed/resized variants on demand).

## Notes

- Every secret in `.env` (`JWT_SECRET`, `ANON_KEY`/`SERVICE_ROLE_KEY`, `SECRET_KEY_BASE`, `VAULT_ENC_KEY`, etc.) is a one-time value — `ANON_KEY`/`SERVICE_ROLE_KEY` are JWTs *signed with* `JWT_SECRET`, so if you ever rotate `JWT_SECRET` you must re-sign both keys to match (the copied `generate-keys.sh` does this correctly; don't just change `JWT_SECRET` alone).
- Health check: Envoy's root path (Studio) requires HTTP basic auth and returns `401` for an unauthenticated request — that's expected and still counts as "online" for this stack's landing-page health check (any status under 500 does), not a sign of misconfiguration.
- `POSTGRES_DB=postgres` **must** be set in `.env` — several services (`supabase-auth`, `supabase-rest`, `supabase-pooler`) build their own Postgres connection strings by directly interpolating `${POSTGRES_DB}`, so an unset value silently produces a connection string with an empty database name and every one of them fails to connect (confirmed while verifying this setup — easy to miss since upstream's own compose only sets it via `.env`, not a hardcoded default in `compose.yml`).
- `supabase-meta` checks `GET /health` with `node -e fetch(...)` (postgres-meta's own health contract; the image has no wget). It was the only Supabase container without a check until 2026-10-02.
- `supabase-storage`'s healthcheck must target `127.0.0.1`, not `localhost` — its Node process only binds IPv4 addresses, so `localhost` resolving to `::1` first causes a connection-refused loop even though the app itself is running fine (the same IPv6 pitfall that hit several other services in this stack — see `trilium`, `atuin`, etc.).
- `docker-compose.s3.yml`, `docker-compose.caddy.yml`/`docker-compose.nginx.yml` (external TLS proxy), and the Logflare/Vector analytics stack from the official repo are **not** included here — S3-backed storage, Caddy/Nginx TLS termination, and the analytics/logging pipeline are all optional add-ons layered on top of the base compose upstream, and `nginx-plain` already handles this stack's TLS/routing.

---

[← Services Reference](../11-services-reference.md) | [Home](../../setup.md)

## On Kubernetes


nginx-plain and landing proxy to `supabase-kong:8000`, a Docker network alias on the envoy container. The generator makes a Service for every Compose network alias and finds a route's upstream by container name, Compose service key or alias, so `supabase.<domain>` is routed on the cluster (it had no route until 2026-10-05).
Generated from this compose file. Realtime's upstream container name `realtime-dev.supabase-realtime` can't be a Kubernetes name (no dots), so it becomes `realtime-dev-supabase-realtime`. Envoy's `cds.yaml` connects to the Compose service name `supabase-realtime` (since 2026-10-04), which Docker's DNS and the generated alias Service both answer. Realtime still selects its `realtime-dev` tenant from the Host header (`host_rewrite_literal` in `lds.template.yaml`), the same approach as Supabase's own [supabase-kubernetes](https://github.com/supabase-community/supabase-kubernetes). Guide: [docs/17](../17-docker-to-kubernetes.md).

## Versions (2026-11-29)

Supabase ships as one tested set, so every image follows upstream's `docker/docker-compose.yml` (kept as `upstream-docker-compose.yml` / `upstream.env.example` here) rather than each project's own newest tag: studio `2026.11.30-sha-2135b29`, gotrue `v2.199.0`, postgrest `v14.18`, realtime `v2.177.1`, storage-api `v1.98.7`, postgres-meta `v0.100.1`, edge-runtime `v1.79.2`, supavisor `2.10.2`, envoy `v1.39.6`, postgres `17.6.1.136`. **imgproxy moved to `ghcr.io/imgproxy/imgproxy:v4.0.25`** (was `darthsim/imgproxy:v3.31.4` on Docker Hub), with upstream's v4 settings: `IMGPROXY_USE_ETAG=false`, `IMGPROXY_JPEG_PROGRESSIVE`, `IMGPROXY_FORMAT_QUALITY`, `IMGPROXY_MAX_SRC_FILE_SIZE` (50 MB), `IMGPROXY_MAX_ANIMATION_FRAMES` (150). Upstream's new `FUNCTIONS_MEMORY_LIMIT` isn't used: the memory limits below already cap edge-runtime.

## Memory limits

`compose.yml` caps these containers with `deploy.resources.limits.memory` (added 2026-11-08): `supabase-db` 2G, `supabase-auth` 256M, `supabase-rest` 256M, `supabase-realtime` 1G, `supabase-storage` 512M, `supabase-imgproxy` 512M, `supabase-meta` 256M, `supabase-functions` 1G, `supabase-studio` 1G, `supabase-envoy` 256M, `supabase-pooler` 512M. Limits are sized from measured idle with headroom, or upstream's documented minimum where one exists; a backstop against one container exhausting host RAM — raise it if `docker inspect <name> --format '{{.State.OOMKilled}}'` shows true.
