# 10 — New Services

[← Firewall](09-firewall.md) | [Home](../setup.md) | [Next: Services Reference →](11-services-reference.md)

---

All services follow the same three-file compose pattern:

- `compose.yml` — base config, no ports
- `compose.dev.yml` — ports on all interfaces (direct access)
- `compose.prod.yml` — ports on `127.0.0.1` only (reverse proxy handles external)
- `.env` — secrets and paths (copy from `.env.example`)

Use `homeserver.py` to manage them (see [Maintenance](08-maintenance.md)).
New services always go into `SERVICES_EXTRA` in `homeserver.py` first.

---

## Per-service setup guides

Each service has its own consolidated doc under `docs/services/` — setup steps, default credentials, architecture, and every known gotcha in one place:

| Service | Doc |
| --- | --- |
| Beszel | [docs/services/beszel.md](services/beszel.md) |
| Backrest (web page of the backup drive) | [docs/services/backrest.md](services/backrest.md) |
| Portainer CE | [docs/services/portainer.md](services/portainer.md) |
| Docs | [docs/services/docs.md](services/docs.md) |
| Nextcloud | [docs/services/nextcloud.md](services/nextcloud.md) |
| ONLYOFFICE | [docs/services/onlyoffice.md](services/onlyoffice.md) |
| Nextcloud Whiteboard | [docs/services/whiteboard.md](services/whiteboard.md) |
| Immich | [docs/services/immich.md](services/immich.md) |
| Jellyfin | [docs/services/jellyfin.md](services/jellyfin.md) |
| Vaultwarden | [docs/services/vaultwarden.md](services/vaultwarden.md) |
| Forgejo | [docs/services/forgejo.md](services/forgejo.md) |
| Authentik | [docs/services/authentik.md](services/authentik.md) |
| Firefly III (+ Data Importer) | [docs/services/firefly.md](services/firefly.md) |
| Ghostfolio | [docs/services/ghostfolio.md](services/ghostfolio.md) |
| Guacamole | [docs/services/guacamole.md](services/guacamole.md) |
| IT-Tools | [docs/services/it-tools.md](services/it-tools.md) |
| Mailpit | [docs/services/mailpit.md](services/mailpit.md) |
| Atuin | [docs/services/atuin.md](services/atuin.md) |
| Plausible | [docs/services/plausible.md](services/plausible.md) |
| Observability (Grafana + Prometheus + Loki) | [docs/services/observability.md](services/observability.md) |
| Stirling PDF (Lite + Full) | [docs/services/stirling-pdf.md](services/stirling-pdf.md) |
| HomeBox | [docs/services/homebox.md](services/homebox.md) |
| Uptime Kuma | [docs/services/uptime-kuma.md](services/uptime-kuma.md) |
| Syncthing | [docs/services/syncthing.md](services/syncthing.md) |
| Miniflux | [docs/services/miniflux.md](services/miniflux.md) |
| Plane | [docs/services/plane.md](services/plane.md) |
| AppFlowy | [docs/services/appflowy.md](services/appflowy.md) |
| Browser Hub | [docs/services/browser-hub.md](services/browser-hub.md) |
| Firefox | [docs/services/firefox.md](services/firefox.md) |
| Chromium | [docs/services/chromium.md](services/chromium.md) |
| Brave | [docs/services/brave.md](services/brave.md) |
| Mullvad Browser | [docs/services/mullvad-browser.md](services/mullvad-browser.md) |
| LibreWolf | [docs/services/librewolf.md](services/librewolf.md) |
| Zen | [docs/services/zen.md](services/zen.md) |
| Helium | [docs/services/helium.md](services/helium.md) |
| Chrome | [docs/services/chrome.md](services/chrome.md) |
| Edge | [docs/services/edge.md](services/edge.md) |
| Vivaldi | [docs/services/vivaldi.md](services/vivaldi.md) |
| Open WebUI | [docs/services/open-webui.md](services/open-webui.md) |
| Ollama | [docs/services/ollama.md](services/ollama.md) |
| Vikunja | [docs/services/vikunja.md](services/vikunja.md) |
| Trilium Notes | [docs/services/trilium.md](services/trilium.md) |
| SilverBullet | [docs/services/silverbullet.md](services/silverbullet.md) |
| code-server | [docs/services/code-server.md](services/code-server.md) |
| Excalidraw | [docs/services/excalidraw.md](services/excalidraw.md) |
| Karakeep | [docs/services/karakeep.md](services/karakeep.md) |
| n8n | [docs/services/n8n.md](services/n8n.md) |
| Airflow | [docs/services/airflow/airflow.md](services/airflow/airflow.md) |
| Temporal | [docs/services/temporal/temporal.md](services/temporal/temporal.md) |
| Dagster | [docs/services/dagster/dagster.md](services/dagster/dagster.md) |
| Wallabag | [docs/services/wallabag.md](services/wallabag.md) |
| AdGuard Home | [docs/services/adguard-home.md](services/adguard-home.md) |
| Listmonk | [docs/services/listmonk.md](services/listmonk.md) |
| Cal.com | [docs/services/calcom.md](services/calcom.md) |
| Coolify | [docs/services/coolify.md](services/coolify.md) |
| Paperless-ngx | [docs/services/paperless.md](services/paperless.md) |
| Mealie | [docs/services/mealie.md](services/mealie.md) |
| Dozzle | [docs/services/dozzle.md](services/dozzle.md) |
| Audiobookshelf | [docs/services/audiobookshelf.md](services/audiobookshelf.md) |
| OpenProject | [docs/services/openproject.md](services/openproject.md) |
| InvoiceShelf | [docs/services/invoiceshelf.md](services/invoiceshelf.md) |
| ERPNext | [docs/services/erpnext.md](services/erpnext.md) |
| Dockge | [docs/services/dockge.md](services/dockge.md) |
| Outline | [docs/services/outline.md](services/outline.md) |
| BookStack | [docs/services/bookstack.md](services/bookstack.md) |
| ntfy | [docs/services/ntfy.md](services/ntfy.md) |
| Mattermost | [docs/services/mattermost.md](services/mattermost.md) |
| Rocket.Chat | [docs/services/rocketchat.md](services/rocketchat.md) |
| Zulip | [docs/services/zulip.md](services/zulip.md) |
| Mail-Archiver | [docs/services/mail-archiver.md](services/mail-archiver.md) |
| Bichon | [docs/services/bichon.md](services/bichon.md) |
| ClamAV | [docs/services/clamav.md](services/clamav.md) |
| OrangeHRM | [docs/services/orangehrm.md](services/orangehrm.md) |
| NocoDB | [docs/services/nocodb.md](services/nocodb.md) |
| Documenso | [docs/services/documenso.md](services/documenso.md) |
| Penpot | [docs/services/penpot.md](services/penpot.md) |
| Supabase | [docs/services/supabase.md](services/supabase.md) |
| Valkey (shared) | [docs/services/valkey.md](services/valkey.md) |
| Kafka | [docs/services/kafka.md](services/kafka.md) |
| GitLab CE | [docs/services/gitlab.md](services/gitlab.md) |
| acme | [docs/services/acme.md](services/acme.md) |
| wg-easy | [docs/services/wg-easy.md](services/wg-easy.md) |

---

[← Firewall](09-firewall.md) | [Home](../setup.md) | [Next: Services Reference →](11-services-reference.md)

## Which version to run: LTS, always

**Every component runs its project's LTS line**: apps, databases, proxies, scanners and monitoring alike. LTS here means whatever the project calls its long-supported track: LTS, ESR, a "stable" branch next to "mainline", or a yearly major next to short rapid releases. This holds for new services, updates and audits.

- **Pin the LTS line, then take every patch inside it.** LTS doesn't mean frozen.
  | Project | LTS line in use |
  | --- | --- |
  | MariaDB | 11.8, 12.3 |
  | ClickHouse | the `.3`/`.8` lines (26.8) |
  | MongoDB | the yearly major (8.0), never rapid releases like 8.1/8.2/8.3 |
  | ClamAV | 1.4 |
  | Prometheus | 3.13 |
  | Mattermost | the ESR (11.7) |
  | Forgejo | the LTS (15) |
  | nginx | the stable branch (1.30), not mainline |
- **No LTS track at all** (Postgres, where every major gets 5 years; Redis, Valkey and RabbitMQ community; Immich, Nextcloud community, Authentik and most apps): run the newest release the project still supports for the community. RabbitMQ, for example, patches only its latest minor series.
- **Never downgrade across data migrations.** A service already past its LTS (Forgejo 16 while the LTS is 15) stays on its supported stable line until the next LTS ships, then pins it. A service holding no data can be reset onto the LTS straight away.
- **Combined with the next section:** pick the LTS line first, then the exact version inside it that upstream's compose/docs test.
- Sources: the vendors' own policies ([ClamAV](https://docs.clamav.net/faq/faq-eol.html), [Prometheus](https://prometheus.io/docs/introduction/release-cycle/), [Mattermost](https://docs.mattermost.com/product-overview/release-policy.html), [Forgejo](https://endoflife.date/forgejo), [RabbitMQ](https://www.rabbitmq.com/docs/versions), [MongoDB](https://mongodb.com/support-policy/lifecycles), [MariaDB](https://mariadb.com/resources/blog/announcing-yearly-lts-releases-for-mariadb-community-server/)).

### Configuration lives in `.env` (twelve-factor)

Everything that can differ between deployments lives in the service's `.env`, following [twelve-factor "config in the environment"](https://12factor.net/config). That covers backing-service endpoints, ports, credentials, URLs and versions. Compose files keep only wiring that's the same everywhere. The same values map one-to-one onto Kubernetes ConfigMaps and Secrets.

**Layout.** Every `.env` and `.env.example` has three labelled sections, so it's clear what each runtime uses (`scripts/env_sections.py` arranges them, and a test keeps them arranged):

1. **Common: Docker Compose and Kubernetes.** Almost everything: endpoints, credentials, versions.
2. **Docker Compose only.** `DATA_ROOT` (volumes replace it on Kubernetes; see *DATA_ROOT* below), plus the few values Kubernetes replaces, e.g. landing's `UPSTREAM_SUFFIX` and `WG_EASY_HOST`, and Beszel's `HUB_URL`.
3. **Kubernetes.** Comments only: what `kubernetes/generate.py` sets instead (from `kubernetes/overrides/<svc>.yaml` `env:`).

**DATA_ROOT.** Leave it at the `.env.example` default (`../../service_data/data/<svc>`) or unset, and `homeserver.py` uses `<DATA_DIR>/data/<svc>/` (`DATA_DIR` from the root `.env`). Set it to anywhere else (absolute, `~/...`, or relative to `services/<svc>/`) and that path is used instead, by compose and by `backup`/`restore`/`reset`/the mount check alike (`data_root_for()` in `homeserver.py`). Either way `up` creates it as your user before Docker would create it root-owned, together with every folder a compose file mounts below it (`${DATA_ROOT}/home:/home/coder`); a source with a file extension (`${DATA_ROOT}/cert.p12`) is a file you provide and is left alone (`mounted_subfolders()`). Images running as another fixed user still need their own `<svc>-permissions` chown step. Snapshots go to `BACKUP_ROOT` from the **root** `.env` (`<BACKUP_ROOT>/<svc>/<timestamp>/`; absolute, `~/...`, or relative to the repo; required, no default); `archive` packs it as `backup/` when it lives outside `service_data/`.

**Permissions:** `.env` files hold passwords, so keep them mode 600 (`chmod 600 .env kubernetes/.env services/*/.env`); a test checks it.

Nothing gets commented or uncommented to switch runtimes: one `.env` works for both, and `cluster.py secrets` loads the whole file. After adding a key, run `uv run scripts/env_sections.py --real` to put it in its section.

Backing-service endpoints use the same variable names in every service, defaulting to the local container:

| Variable | What | Example default |
| --- | --- | --- |
| `DB_HOST` / `DB_PORT` | main database | `shared-postgres` / `5432`, `nextcloud-db` / `5432` |
| `CACHE_HOST` / `CACHE_PORT` | Valkey cache | `nextcloud-redis` / `6379` |
| `QUEUE_HOST` / `QUEUE_PORT` | a separate Valkey queue (ERPNext) | `erpnext-redis-queue` / `6379` |
| `MQ_HOST` | RabbitMQ | `zulip-rabbitmq` |
| `S3_ENDPOINT` | object storage (S3 API) | `http://plane-minio:9000` |
| `MONGO_HOST` / `MONGO_PORT` | MongoDB | `mongodb` / `27017` |
| `EVENTS_DB_HOST` / `EVENTS_DB_PORT` | ClickHouse (Plausible) | `plausible-events-db` / `8123` |
| `MEMCACHED_HOST` / `MEMCACHED_PORT` | memcached (Zulip) | `zulip-memcached` / `11211` |

- The app's own setting names (`REDIS_HOST`, `AUTHENTIK_POSTGRESQL__HOST`, `SETTING_REDIS_HOST`…) stay in compose and read these, so nothing inside the app is renamed.
- `tests/test_external_db.py` fails if an app's environment or command names one of its project's backing containers directly.
- Excluded on purpose: the backing containers themselves and their setup jobs (MinIO bucket init, MongoDB replica-set init), and Supabase, a tested upstream set whose managed equivalent is Supabase Cloud.
- **Install-time-only settings:** a few apps copy the database host into their own config at first install, so changing `.env` alone doesn't move them. Nextcloud uses `config.php`'s `dbhost` (`occ config:system:set dbhost --value=…`). OrangeHRM's is set through its web installer. Each service doc's move section says so.

### Setup facts (`services.json`, `setup.json`)

So `setup`, `start` and `plan` ([18 — Guided setup](18-guided-setup.md)) handle a new app, give its `services.json` entry what applies:

- `needs`: apps that must run first (its hostname sits behind Authentik: `["authentik"]`). Shared databases stay in `shared_db`.
- `comes_with`: support that belongs to it and starts with it in every profile (Nextcloud: ClamAV, OnlyOffice, Whiteboard). With `unhook`: the command that switches off the app's side when that support is taken out.
- `uses`: apps it talks to but can run without (`["mailpit"]` for email, `["ntfy"]` for alerts). The plan warns when they're missing.
- `pairs_with`: apps it does more with, each with what the two do together and how to connect them: `{"ollama": "AI tags for saved pages (...)"}`. Only pairs the app's docs or upstream confirm; list the pair on both apps (`tests/test_stack.py` checks).
- `after_start`: a script that connects the app to its support once it runs (Nextcloud: `services/nextcloud/configure-family-apps.py`). `start`/`add` run it with no terminal attached, so it must make no changes that need a yes, and be safe to run again.
- `first_run`: when the first visitor becomes admin, the app's own local check: `{"port": 9000, "path": "/api/users/admin/check", "done_status": 204}`, or `"done_false": "<json key>"`. Only add it once the check is confirmed live.
- `idle_mb`: measured idle memory (the same number as in its doc).

Then put it in a goal in `setup.json` (see [18](18-guided-setup.md#adding-a-goal-or-an-app)). `tests/test_stack.py` fails until it is offered somewhere.

### App addresses (`ACCESS`)

An app that needs its own address gets `${URL_SCHEME:-https}://<app>.${DOMAIN}${URL_PORT:-}`, never a fixed `https://`: `homeserver.py` sets both from `ACCESS` ([03](03-access.md)), and the defaults are the public form. In `nginx-plain`'s template, pass `Host $visitor_host` and `X-Forwarded-Proto $visitor_scheme`.

### Config rules (`# @check` lines)

`.env.example` is the schema the start-up config check reads ([15 — Starting services](15-starting-services.md#what-happens-automatically-during-any-start)). There's no second copy in code. A `# @check` line in the comments directly above a key adds rules for that key:

```bash
# App key: exactly 32 characters (generate: openssl rand -hex 16)
# @check required len=32
APP_KEY=PLEASE_CHANGE_ME_32_CHARACTERS_X
```

| Rule | Value must be |
| --- | --- |
| `required` | not empty |
| `optional` | anything, and the key may be missing from the `.env`: only for a setting whose default keeps older installs unchanged |
| `len=N` / `min-len=N` | exactly / at least N characters |
| `int`, `port`, `bool` | a whole number; 1-65535; true/false, yes/no, on/off, 1/0 |
| `url`, `email`, `ip`, `hex` | `scheme://host…`; `name@host.tld`; an IPv4/IPv6 address; 0-9 a-f only |
| `one-of=a,b,c` | one of the listed values |
| `pattern=REGEX` | a full match (no spaces; write `\s`) |
| `path-exists` | an existing file or folder (relative paths start at the service folder) |

A value only the user can give gets `# @ask <question>` (setup asks for it), or `# @ask later <where to make it>` when it exists only once the app runs; the settings writer leaves both empty instead of generating them ([18](18-guided-setup.md#settings-that-write-themselves)).

Rules apply to non-empty values; add `required` to forbid empty. Secrets get a placeholder value from the list above, so a copied `.env` can't start until it's filled in. **Every placeholder needs a strength or format rule as well as `required`**, or `123` would pass: `min-len=32` for generated secrets (database passwords, app keys, JWT secrets), `min-len=16` for passwords a person types, and `len=`/`pattern=` where the app needs an exact form (Laravel `APP_KEY` `pattern=base64:[A-Za-z0-9+/]{43}=`, Supabase's JWTs, ntfy `tk_` tokens). Check that the generate command in the comment meets the rule. `tests/test_config_check.py` fails on a placeholder with only `required`. A misspelled rule fails the check, and `tests/test_config_check.py` checks that every `@check` line in the repo parses and that each example value passes its own rules.

### Managed-cloud parity (orchestrators and backing services)

Airflow, Dagster and Temporal have managed cloud counterparts, and this stack keeps each one movable there without code changes. That takes precedence over "newest" (none of the three publishes an LTS line).

- **Airflow:** pin the newest version that **all** of AWS MWAA, Google Cloud Composer 3 and Astronomer run, on MWAA's Python. Check [MWAA's supported versions](https://docs.aws.amazon.com/mwaa/latest/userguide/airflow-versions.html), the [Composer release notes](https://cloud.google.com/composer/docs/release-notes) and the [Astro Runtime notes](https://www.astronomer.io/docs/runtime/runtime-release-notes). On 2026-10-03 that was `3.3.1-python3.12`, not the newer 3.3.2. Move up only once MWAA has the new version. DAGs use only Airflow connections, variables and env vars, never this stack's hostnames.
- **Dagster:** user code runs as its own code location (the `dagster-user-code` gRPC container), the same model Dagster+ Hybrid uses. Its image includes `dagster-cloud` pinned to the same version as `dagster`, which [Dagster+ requires](https://docs.dagster.io/deployment/dagster-plus/code-requirements). Instance settings (`dagster.yaml`: storage, run launcher) stay in the webserver/daemon image, never in user code.
- **Temporal:** the server version doesn't matter, since [Temporal Cloud runs the same server and every SDK supports every server](https://docs.temporal.io/cloud/overview.md). Workers connect through Temporal's [environment configuration](https://docs.temporal.io/develop/environment-configuration) (`TEMPORAL_ADDRESS`, `TEMPORAL_API_KEY`, `TEMPORAL_TLS*`, plus `TEMPORAL_NAMESPACES` here), never a hardcoded address. Moving to Temporal Cloud is then a `.env` change, and the [automated migration](https://docs.temporal.io/cloud/migrate/automated) moves running workflows.
- **On every update** of these three, re-check the managed services first and record the result in the service doc.

**The same holds for the backing services underneath every app, on any cloud**: AWS, Azure or GCP, or a cloud-neutral managed service. A database, cache, queue or object store version only moves where the managed equivalents already run it:

| Component (here) | AWS | Azure | GCP | Checked 2026-10-03 |
| --- | --- | --- | --- | --- |
| **Postgres 18.6** | [RDS](https://aws.amazon.com/about-aws/whats-new/2026/08/amazon-rds-postgresql-18-6-17-11-16-15-15-19-14-24/) | [Flexible Server](https://techcommunity.microsoft.com/blog/adforpostgresql/august-2026-recap-azure-database-for-postgresql/4556436) | [Cloud SQL](https://docs.cloud.google.com/sql/docs/postgres/db-versions) | ✅ all three run 18.6. **The most portable database: prefer it** |
| **MariaDB 11.8 / 12.3** | [RDS](https://aws.amazon.com/about-aws/whats-new/2026/09/amazon-rds-mariadb-community-versions/) | ❌ [retired 2025](https://techcommunity.microsoft.com/blog/adformysql/azure-database-for-mariadb-is-being-retired-on-19-september-2025/3935681) | ❌ none | AWS only; [MariaDB Cloud](https://mariadb.com/products/cloud/) on all three. Only for apps that require MariaDB |
| **Valkey 9.1** (every cache here) | [ElastiCache Valkey](https://docs.aws.amazon.com/AmazonElastiCache/latest/dg/SelectEngine.html) ≤9.1 | [Azure Managed Redis](https://learn.microsoft.com/en-us/azure/redis/migrate/migrate-basic-standard-premium-understand) (Redis 7.4) | [Memorystore Valkey](https://docs.cloud.google.com/memorystore/docs/valkey/supported-versions) 7.2–9.1 | ✅ same engine on AWS/GCP; same core commands on Azure. Keep to the Redis 7.2 command set, and keep one cache per app on database 0 (clustered managed caches only have database 0) |
| **RabbitMQ 4.3** | [Amazon MQ](https://aws.amazon.com/about-aws/whats-new/2026/09/amazon-mq-rabbitmq-43/) | — | — | ✅ AWS; [CloudAMQP](https://www.cloudamqp.com/) on all three |
| **MongoDB 8.0** | Atlas | Atlas | Atlas | ✅ |
| **Object storage (MinIO, S3 API)** | S3 | Blob (**no S3 API**) | GCS ([S3-interoperable, HMAC keys](https://docs.cloud.google.com/storage/docs/interoperability)) | ✅ AWS/GCP by endpoint and keys; Azure needs the app's native Blob support or a gateway |
| **Orchestrators** | MWAA · Temporal Cloud · Dagster+ | Astronomer · Temporal Cloud · Dagster+ | Composer · Temporal Cloud · Dagster+ | ✅ (above) |
| **Containers** | EKS | AKS | GKE | via the Kubernetes pilot (`kubernetes/`) |

- Apps reach these only through env/config (host, port, credentials, S3 endpoint), never a hardcoded address, so switching is a `.env` change plus a data copy (`dump`/snapshot).
- Apps that have their own hosted edition (n8n Cloud, GitLab.com, Mattermost Cloud, Rocket.Chat Cloud, Supabase Cloud, Plausible, Grafana Cloud…) need nothing extra. The hosted edition always runs the same or a newer version, and their export/import goes from older to newer.

### Kubernetes is generated, never hand-edited

`kubernetes/generated/` is rendered from Compose by `kubernetes/generate.py`. After any Compose, `.env.example` or route change to a ported service, run `uv run kubernetes/generate.py` and commit the result; `tests/test_k8s_sync.py` fails until you do. Kubernetes-only details go in `kubernetes/overrides/<svc>.yaml`, and a new service is added to `kubernetes/scope.yaml` (ported, or skipped with a reason). Guide: [17 — Moving from Docker Compose to Kubernetes](17-docker-to-kubernetes.md).

## How fixes are chosen

The same rule applies to adding a service, fixing an issue, adding a healthcheck, or bumping a version: **research first, then change once.**

1. **Reproduce and read the real error**: container logs, the healthcheck's own output (`docker inspect <c> --format '{{json .State.Health}}'`), and not just "unhealthy" or "exited".
2. **Look up how the project does it**, in this order:
   1. Its official compose file / `.env.example` / `deploy.env`.
   2. The image's own `HEALTHCHECK`: `docker image inspect <img> --format '{{json .Config.Healthcheck}}'`, or `skopeo inspect --config` if the image isn't pulled.
   3. Its documentation.
   4. Its issue tracker, which is often where breaking changes in a new release are explained.
   5. Widely used community setups.
3. **Use the documented answer.** Only design your own when nothing upstream exists, and record that in the service's doc and in a comment next to the change, so it's clear it's a local choice.
4. **Change once, verify live, then write it down** in `docs/services/<service>.md`, in the same commit.

Things learned the hard way on 2026-10-02 (above-CORE fresh-install run):
- **Healthcheck tool order:**
  1. The app's own binary or subcommand, in exec form (`loki -health`, `dagster api grpc-health-check`, `ak healthcheck`).
  2. The app's runtime (`node -e fetch(...)`, `python3 -c urllib...`).
  3. A bundled tool (`wait-for-it` in frappe).
  4. bash `/dev/tcp`, only as a last resort.

  Don't assume `curl`/`wget` exist: images move to slim and distroless bases between releases (Penpot 2.18, Karakeep Chrome).
- **Image-provided healthchecks:** prefer the one the image already ships (Immich, Jellyfin, Vaultwarden, Uptime Kuma, …). A compose `healthcheck:` silently replaces it.
- **Fresh-install paths need their own test:** data folders recreated by Docker are root-owned (Prometheus runs as uid 65534, Loki as 10001), and new releases add required settings (AppFlowy 0.18's `APPFLOWY_S3_PRESIGNED_URL_ENDPOINT`). `reset <service>` then `up` is the way to test that path.
