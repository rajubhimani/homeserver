# Zulip

[← Services Reference](../11-services-reference.md) | [Home](../../setup.md)

---

Topic-threaded team chat, good for organized async discussion — the third of this stack's chat playground trio (alongside Mattermost and Rocket.Chat). Backing services: Postgres, RabbitMQ, Redis, Memcached. Uses Docker Compose **secrets** for its credentials, sourced from `.env` values (not files) — the only service in this stack that does, since Zulip's own official compose reference is built around secrets rather than plain environment variables.

## Setup

First-time setup is two steps, not just `up` — Zulip's own official procedure, not a shortcut:

```bash
cp services/zulip/.env.example services/zulip/.env
# generate real values for the ZULIP__* secrets in .env (see the file's own comments)

cd services/zulip
docker compose --env-file .env -f compose.yml -f compose.dev.yml up -d zulip-db zulip-memcached zulip-rabbitmq zulip-redis
DOMAIN=<your-domain> docker compose --env-file .env -f compose.yml -f compose.dev.yml run --rm zulip app:init
cd ../..

uv run homeserver.py dev up zulip
```

`app:init` runs Zulip's database migrations and secret provisioning once — `homeserver.py` doesn't know about this step (it's Zulip-specific, not part of the normal up/down lifecycle), so it has to be run directly via `docker compose` the first time, with `DOMAIN` exported manually since `homeserver.py` isn't the one invoking it here.

Then create the first organization. By default (`ZULIP_OPEN_REALM_CREATION=True` in `.env`), just visit `https://zulip.<domain>/new/` directly — no token needed, and the homepage footer gets a "Create new organization" link too.

**`ZULIP_OPEN_REALM_CREATION`** — Zulip ships with this **off** upstream: without it, `/new/` alone 404s with "Organization creation link required," and creating an org needs an admin-generated single-use link instead:

```bash
docker exec zulip su zulip -c "/home/zulip/deployments/current/manage.py generate_realm_creation_link"
```

Defaults to **on** here (`SETTING_OPEN_REALM_CREATION` in `compose.yml`, sourced from `.env`) since this is a single-user homelab playground behind Cloudflare Tunnel, not a public multi-tenant server — the tradeoff being real either way: on, anyone who can reach `zulip.<domain>` (not just you) could create an org; off, you're back to generating a link yourself each time. Set `ZULIP_OPEN_REALM_CREATION=False` in `.env` and restart to go back to the safer default.

## Architecture

Five containers: `zulip-db` (Zulip's own `zulip-postgresql` image, rebuilt on PostgreSQL 18 locally — bakes in extensions Zulip specifically needs, not this stack's usual `postgres:18.7-alpine`), `zulip-memcached`, `zulip-rabbitmq`, `zulip-redis` (`valkey/valkey:9.2.2-alpine` since 2026-10-03, data on the fresh `zulip-valkey` volume), and `zulip` itself.

```mermaid
flowchart LR
    subgraph Backing["Backing services, one each"]
        DB["zulip-db<br/>(zulip-postgresql, PG 18)"]
        MC[zulip-memcached]
        RMQ[zulip-rabbitmq]
        RD[zulip-redis]
    end
    Z["zulip<br/>(app + queue workers)"] --> DB
    Z --> MC
    Z --> RMQ
    Z --> RD
    Secrets["ZULIP__* vars in .env"] -.->|Compose secrets,<br/>environment: source| Files["/run/secrets/* files<br/>inside each container"]
    Files -.-> Z
    Files -.-> DB
```

**Secrets sourced from environment variables, not files** — `compose.yml`'s top-level `secrets:` block uses Compose's `environment:` source (`zulip__postgres_password: {environment: "ZULIP__POSTGRES_PASSWORD"}`), so credentials still live in this service's own `.env` like everywhere else in this stack, while the `zulip`/`zulip-db`/etc. containers each see them mounted as real files under `/run/secrets/` at runtime — no separate secrets directory, nothing extra to gitignore.

**`LOADBALANCER_IPS`, not `TRUST_GATEWAY_IP`** — a real gotcha hit building this: Zulip needs to trust the IP of whatever proxies to it before it trusts `X-Forwarded-Proto`/`X-Forwarded-For`. `TRUST_GATEWAY_IP: True` only trusts connections from the Docker network's gateway address specifically — but `nginx-plain`/`landing` connect to `zulip` as sibling containers on the shared `homeserver` bridge network (their own container IP), not routed through the gateway, so every proxied request 500'd until this was `LOADBALANCER_IPS: 172.16.0.0/12` instead (Docker's entire default bridge-network range, deliberately broad for portability across different hosts rather than hardcoding this specific deployment's actual subnet).

```mermaid
flowchart LR
    subgraph Broken["Broken: TRUST_GATEWAY_IP"]
        NX1["nginx-plain<br/>172.18.0.5 (sibling container)"] -->|X-Forwarded-Proto: https| Z1[zulip]
        Z1 -.->|"only trusts the gateway IP,<br/>172.18.0.1 — not .5"| X1["❌ 500"]
    end
    subgraph Fixed["Fixed: LOADBALANCER_IPS"]
        NX2["nginx-plain<br/>172.18.0.5 (sibling container)"] -->|X-Forwarded-Proto: https| Z2[zulip]
        Z2 -.->|"trusts the whole<br/>172.16.0.0/12 bridge range"| X2["✓ 200"]
    end
```

**Health check needs a real `Host` header** — Zulip validates `Host` strictly against its configured `EXTERNAL_HOST`; a bare `proxy_pass` (which forwards the container name, `zulip`, as `Host`) gets a permanent 400. `services/landing/nginx.conf`'s `/health/zulip` location sets `proxy_set_header Host zulip.DOMAIN_PLACEHOLDER` — and since `landing`'s `nginx.conf` previously had no domain-templating mechanism (only `index.html` did), this required extending `entrypoint.sh` to template `nginx.conf` through the same `DOMAIN_PLACEHOLDER` substitution, so the real domain is never hardcoded into a git-tracked file.

## Healthchecks

Every long-running container has one (added 2026-10-02, verified healthy on a fresh install):
- `zulip` curls its own `/health` endpoint, first over https (self-signed) and then over http. `start_period: 300s`, because first boot runs the migrations.
- `zulip-db` uses `pg_isready -U zulip`.
- `zulip-redis` uses `redis-cli ping` with the password read from its secret file.
- `zulip-rabbitmq` uses `rabbitmq-diagnostics -q ping`.
- `zulip-memcached` uses a TCP check (`nc -z 127.0.0.1 11211`), because memcached is SASL-protected here, so a stats query would need credentials.

## Connecting the Android app

Official **Zulip** app ([Google Play](https://play.google.com/store/apps/details?id=com.zulipmobile)) — on first launch (or via profile picture → **Switch account** → **Add new account** if adding a second organization), enter the organization's URL — `https://zulip.${DOMAIN}` if the realm was created at the root domain, or `https://<realm-subdomain>.${DOMAIN}` if a named realm/organization was created (see the "No organization found" note below) — then log in normally.

## Notes

- **Resource usage**: heaviest bring-up procedure of the three chat apps (5 containers + a one-time migration step) — bring it up when you want it, down when you don't (`uv run homeserver.py dev down zulip`) rather than leaving it running idle. `down` snapshots all 4 named volumes automatically first.
- **The bare root path (`/`) shows a "No organization found" page until an organization exists** — expected Zulip behavior for a zero-realm deployment, not a bug: the real entry point is always the realm-creation link (or an existing organization's own subdomain/URL), not the bare domain.
- **Outgoing email routed through the shared [Mailpit](mailpit.md) catcher by default** (`SETTING_EMAIL_HOST=mailpit` in `compose.yml`) — invite/notification emails genuinely send, nothing ever leaves this host. `ZULIP__EMAIL_PASSWORD` stays an unused placeholder since Mailpit needs no auth; point `SETTING_EMAIL_HOST`/etc. at a real relay instead in `.env` if you want actual delivery.

## Version line

- **Zulip Server `13.4-0`** (2026-12-10, from 13.3-0: a security release fixing unauthenticated file deletion, Camo proxy bypasses and file access after a link is removed; no config changes; upstream docker-zulip's current pin. 13.3-0 came 2026-11-29, from 12.5-0). Zulip has no LTS track, so this is the newest release. 13.0's upgrade notes: the four `zerver_message` topic indexes are rebuilt during the upgrade migrations (the container runs them before starting; needs free disk space for a second copy of those indexes); 13.3 forces PKCE for OpenID Connect logins, which doesn't affect this stack (no OIDC configured). After a pgroonga bump, the extension is updated in place: `docker exec zulip-db psql -U zulip -d zulip -c 'ALTER EXTENSION pgroonga UPDATE'`.
- `zulip-rabbitmq` runs `rabbitmq:4.4.1`. RabbitMQ patches only its latest minor series for the community, and 4.2 (upstream docker-zulip's pin) left community support on 2026-07-31 ([RabbitMQ versions](https://www.rabbitmq.com/docs/versions)). There's no LTS track, so this is the newest supported release ([10 — New Services](../10-new-services.md#which-version-to-run-lts-always)). Before a minor bump (4.3 → 4.4 on 2026-12-10) on an existing install, run `docker exec zulip-rabbitmq rabbitmqctl enable_feature_flag all`, and again after: RabbitMQ refuses to start a new minor while a stable feature flag of the old one is off.
- **`zulip-db` runs PostgreSQL 18**, built from Zulip's own `Dockerfile-postgresql` (zulip/zulip tag 13.3; the vendored files are identical to 12.3's) in `services/zulip/postgresql/` as `homeserver/zulip-postgresql:18-pgroonga4.1.0` (upstream builds with the latest pgroonga). Upstream publishes `zulip/zulip-postgresql` only up to `:14` (EOL 2026-11-12), but Zulip 13.x supports PostgreSQL 14–18 ([13.3 docs](https://zulip.readthedocs.io/en/13.3/production/postgresql.html)) and its docs say Docker installs upgrade PostgreSQL "via image bumps" ([upgrade docs](https://zulip.readthedocs.io/en/stable/production/upgrade.html), [docker-zulip `upgrade-postgresql`](https://github.com/zulip/docker-zulip/blob/main/upgrade-postgresql)). The image is the same thing upstream's is: `groonga/pgroonga:<v>-alpine-<pg>-slim` plus hunspell-en, Zulip's stop words and its init SQL, with the three files vendored verbatim. Moved on 2026-10-03 while Zulip was empty, so no dump/restore was needed. The new volume `zulip-postgres-18` is mounted at `/var/lib/postgresql`, where PostgreSQL 18 images declare their `VOLUME`. On a Zulip upgrade, re-fetch those files from the new tag. Moving an instance *with data* across Postgres majors needs a dump/restore, as in upstream's `upgrade-postgresql` script.


## Backing-service endpoints

The database, Valkey, RabbitMQ and memcached endpoints come from `.env` (`DB_HOST`/`DB_PORT`, `CACHE_HOST`/`CACHE_PORT`, `MQ_HOST`, `MEMCACHED_HOST`/`MEMCACHED_PORT`), the stack-wide convention ([10 — New Services](../10-new-services.md#configuration-lives-in-env-twelve-factor)). One Zulip-specific catch: `env_file` also passes `DB_HOST` into the `zulip` container, and Zulip 12's entrypoint **refuses to start** while its legacy `DB_HOST` is non-empty (`ERROR: 'DB_HOST' was replaced by 'SETTING_REMOTE_POSTGRES_HOST' in 12.x`). Compose therefore sets `DB_HOST: ""` inside that container, and the real host reaches Zulip through `SETTING_REMOTE_POSTGRES_HOST`. Zulip's other legacy names (`DB_HOST_PORT`, `DB_USER`, `DB_NAME`…) aren't used anywhere in this stack.

---

[← Services Reference](../11-services-reference.md) | [Home](../../setup.md)
