# Plane

[← Services Reference](../11-services-reference.md) | [Home](../../setup.md)

---

**Purpose:** Open-source issue tracker and project management.
**Port:** `8100` (host) → `80` (container, `plane-proxy`) | **Data:** `service_data/data/plane/` | **Requires:** Postgres + Redis + RabbitMQ + MinIO, ~4GB RAM minimum / 8GB recommended per Plane's own docs (developers.plane.so) | **Memory:** capped in compose.yml (added 2026-11-08): `plane-redis` 512M, `plane-mq` 1G, `plane-minio` 1G, `plane-migrator` 1G, `plane-api` 1G, `plane-worker` 2G, `plane-beat` 512M, `plane-web` 512M, `plane-admin` 512M, `plane-space` 512M, `plane-proxy` 256M; database on `shared-postgres` (counted there); measured idle ~709MB total across all 11 containers — `plane-worker` (Celery, 8 prefork processes) is by far the heaviest single container at ~205MB idle, and the one most likely to grow further under real task load 

**Database:** on the shared Postgres server ([shared-postgres](shared-postgres.md)), not its own container — since 2026-10-01. `homeserver.py` starts `shared-postgres` before this service and creates its database and login from `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD` in `services/plane/.env` (the `shared_db` entry in `services.json`); snapshots include a dump of just this service's database.


## Setup

```bash
cp services/plane/.env.example services/plane/.env
# generate: openssl rand -hex 32 → SECRET_KEY
# set POSTGRES_PASSWORD, RABBITMQ passwords, MINIO credentials
uv run homeserver.py dev up plane
```

## First login

Browse to `http://<ip>:8100` — create a workspace and admin account.

## Mobile app: not usable against this deployment

Plane's official iOS/Android app requires the self-hosted **Commercial Edition, v1.12.0+** — it explicitly does not support the Community Edition, which is what this stack runs (`makeplane/plane-backend:v1.4.2`, per `compose.yml`). Don't install the mobile app expecting it to work here; the web UI (`https://plane.${DOMAIN}/`) is the only supported client for this deployment. Desktop apps (Mac/Windows/Linux) may have the same CE restriction — check [Plane's current download page](https://plane.so/download) before assuming one works, rather than trusting this note indefinitely as CE/Commercial parity can change release to release.

## Using it day to day

- **Workspace → Project → Issues** is the core hierarchy — a workspace holds multiple projects, each project has its own issue tracker, cycles (sprints), and modules (epics/feature groupings).
- **Cycles** are time-boxed sprints; **Modules** group related issues across cycles (a feature or epic) — use Cycles for "when," Modules for "what."
- Issues support sub-issues, relations (blocks/blocked-by/duplicate), custom states per project, and assignees/labels/priority — configured per-project under project Settings.

## Architecture — needs 5 frontend/backend images, not 3

Multi-container: postgres, valkey, rabbitmq, minio, api, worker, beat, web, admin, space, proxy.

> **MinIO image: `pgsty/minio` (and `pgsty/mc`), since 2026-10-01.** Docker Hub stopped serving `minio/minio`/`minio/mc` ("pull access denied"), and `quay.io/minio/*` has no tags. `pgsty/*` is a community rebuild of the same MinIO binaries (same on-disk format, ships `curl` so the healthcheck is unchanged). Check its tags on Docker Hub when bumping.

`plane-web` (`makeplane/plane-frontend`) serves the main app **only**. `/god-mode/*` (onboarding, instance admin) and `/spaces/*` (public views) are served by **separate containers**: `plane-admin` (`makeplane/plane-admin`) and `plane-space` (`makeplane/plane-space`).

Routing everything through `plane-web` (as an early version of this setup did) serves the wrong React bundle at those paths — causes a React hydration error (#423) and onboarding buttons that silently do nothing (no request leaves the browser).

The official `Caddyfile` is the source of truth for this routing — extract it from the real proxy image:

```bash
docker run --rm --entrypoint cat makeplane/plane-proxy:v1.5.1 /etc/caddy/Caddyfile
```

It 301-redirects `/god-mode` → `/god-mode/` and `/spaces` → `/spaces/`, then routes each to its own container on port 3000.

## Required env vars

- `SECRET_KEY` (`openssl rand -hex 32`) and all DB/queue passwords in `.env`
- `plane-api` needs `APP_BASE_URL`, `ADMIN_BASE_URL`, `SPACE_BASE_URL` (all `https://plane.${DOMAIN}` in this single-domain setup) **in addition to** `WEB_URL`/`CORS_ALLOWED_ORIGINS` — without them, `GET /api/instances/` returns `null` for those fields

## Operational notes

- **RabbitMQ 4.4 and Plane's worker** (found in the live test on 2026-12-11). RabbitMQ 4.4 denies the deprecated `transient_nonexcl_queues` feature by default, and Plane's Celery worker declares exactly those queues: the worker looped on `Queue.declare: (541) INTERNAL_ERROR - Feature transient_nonexcl_queues is deprecated`, so no background job (emails, imports, webhooks) ran, though every healthcheck stayed green. Plane's own compose still pins RabbitMQ 3.13.6, its management-alpine image (on `master` and `preview`), and 3.13 is out of community support. This stack keeps the 4.x line instead and mounts `services/plane/rabbitmq/90-deprecated-features.conf`, which sets `deprecated_features.permit.transient_nonexcl_queues = true`: RabbitMQ's documented switch for a denied-by-default feature ([deprecated features](https://www.rabbitmq.com/docs/deprecated-features)). Drop the file once Plane's worker declares durable queues.
- **RabbitMQ minor upgrades** (4.3 → 4.4 on 2026-12-10): RabbitMQ only starts a new minor when every stable feature flag of the old one is on. Before `make update s=plane` on an existing install: `docker exec plane-mq rabbitmqctl enable_feature_flag all`; run it again after. Zulip's RabbitMQ is the same ([zulip.md](zulip.md)).
- **`plane-api` healthcheck:** `GET /` must return 200 (Plane Community Edition's documented health check, which returns `{"status": "OK"}`; the `/api/health/` family is Commercial Edition only), via Python's `urllib`. `plane-web`, `plane-admin` and `plane-space` use their images' built-in checks. `plane-worker` and `plane-beat` have no listener, so no check (2026-10-02).
- `plane-api` has `start_period: 300s`: on a fresh install it waits for the migrator, about 3 minutes on a slow CPU, and with 60s the 2026-12-11 re-test saw it marked unhealthy just before it started serving. Upstream's compose has no healthcheck on the API; ours uses Plane's documented `GET /`.
- `plane-mq` (RabbitMQ) needs `start_period: 90s` on its healthcheck — a fresh vhost/mnesia init can take >30s, especially on a loaded host, and the default was too tight
- After editing `plane/Caddyfile`, run `docker restart plane-proxy` — compose only recreates a container when the *service definition* changes, not when a bind-mounted file's contents change, so editing the Caddyfile alone does **not** reload the proxy

---

[← Services Reference](../11-services-reference.md) | [Home](../../setup.md)
