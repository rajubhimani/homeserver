# Rocket.Chat

[← Services Reference](../11-services-reference.md) | [Home](../../setup.md)

---

Full-featured team chat — channels, DMs, threads, apps/bots, webhooks. The heaviest of this stack's chat playground trio (alongside Mattermost and Zulip): needs MongoDB running as a **replica set**, not a single instance, plus **NATS** as its default inter-instance message transporter even for one instance.

## Setup

```bash
cp services/rocketchat/.env.example services/rocketchat/.env
uv run homeserver.py dev up rocketchat
```

No manual pre-create/chown step needed — `rocketchat-permissions` (a one-shot `alpine` init container, same pattern as `firefly-permissions`) creates and `chown`s `uploads/` to `65533:65533` (the image's baked-in `rocketchat` user, confirmed via `/etc/passwd` inside the container) on every start, before `rocketchat` itself starts. Doesn't block boot the way some of this stack's other permission fixes do — Rocket.Chat doesn't touch `uploads/` at startup — but a real file/avatar upload against a root-owned dir (e.g. left behind by a wipe/`--fresh` restart) would fail silently, so it's fixed the same way regardless.

Open `https://rocketchat.<domain>/` (or `http://<host>:8142` in dev) — first-run setup wizard creates the admin account.

## Architecture

Five containers:

- **`mongodb-fix-permission`** (one-shot) — chowns the data volume to the image's own uid before MongoDB will start.
- **`mongodb`** — runs with `--replSet rs0` from the start; Rocket.Chat requires a replica set (not a plain standalone instance) because it tails MongoDB's oplog for real-time updates, via `MONGO_OPLOG_URL`.
- **`mongodb-init`** (one-shot) — runs `rs.initiate(...)` once. Idempotent — errors harmlessly on an already-initiated set, same pattern as this stack's `temporal-create-namespace`.
- **`nats`** — Rocket.Chat's default `TRANSPORTER` is `monolith+nats://`, so this is required even for a single Rocket.Chat instance, not just multi-instance deployments.
- **`rocketchat`** — the app itself.

```mermaid
flowchart TD
    P["mongodb-fix-permission<br/>(one-shot: chown data volume)"] --> M["mongodb<br/>--replSet rs0"]
    M --> I["mongodb-init<br/>(one-shot: rs.initiate)"]
    I --> RC["rocketchat"]
    N["nats<br/>(monolith+nats transporter)"] --> RC
    RC -.->|MONGO_URL, writes/reads| M
    RC -.->|MONGO_OPLOG_URL, tails oplog<br/>for real-time updates| M
```

The oplog tail is why this needs a replica set at all — a standalone MongoDB has no oplog to tail, even for a single Rocket.Chat instance.

**Two named volumes, not one** — MongoDB's official image declares `VOLUME` at both `/data/db` *and* `/data/configdb`; mounting only the first leaks an anonymous volume for the second on every container recreation (confirmed via `docker inspect`, same class of bug this stack's `homeserver-postgres` skill warns about for mismatched Postgres `VOLUME` paths). Both are named volumes here (`rocketchat-mongodb`, `rocketchat-mongodb-configdb`). The one-shot `mongodb-init` (the same image, used only for `mongosh`) mounts them too, as Rocket.Chat's own `compose.database.yml` does for its init container: without them each run left two anonymous volumes (found by the 2026-12-11 test). On Kubernetes `kubernetes/overrides/rocketchat.yaml` skips those two mounts, since a pod makes no anonymous volumes.

File uploads (`/app/uploads`, also a declared `VOLUME` on the Rocket.Chat image itself) are bind-mounted under `DATA_ROOT/uploads` instead, following this stack's normal app-data convention.

## Connecting the Android app

Official **Rocket.Chat** app ([Google Play](https://play.google.com/store/apps/details?id=chat.rocket.android)) — on first launch, tap **Join a workspace**, enter `https://rocketchat.${DOMAIN}` as the workspace address, **Connect**, then log in. This stack pins `ROCKETCHAT_VERSION=8.8.1`. A known category of complaint in Rocket.Chat's own community forums is the app failing to reach a self-hosted server *from inside the same LAN* over HTTPS while working fine from outside — if that's hit, it's a known issue to search for, not necessarily a config mistake on this stack's side.

## Health endpoint

NATS checks its own monitoring endpoint (`wget http://localhost:8222/healthz`, enabled by `--http_port 8222`), and MongoDB pings itself with `mongosh` (added/verified 2026-10-02).

`services/rocketchat/compose.yml`'s healthcheck hits `http://localhost:3000/api/info` (a Node one-liner, not `curl`/`wget` — the image has neither) — 200 means healthy. `mongodb`'s own healthcheck is a `mongosh` ping instead.

## Notes

- **Resource usage**: part of a "try it and see" playground — bring it up when you want it, down when you don't (`uv run homeserver.py dev down rocketchat`) rather than leaving 5 containers running idle. `down` snapshots both named MongoDB volumes automatically first.
- **Two real crashes hit and fixed during setup, both from live usage, not theoretical**: (1) with no `MAIL_URL` configured, an unhandled promise rejection from the missing-mail-config error trips Node's `EXIT_UNHANDLEDPROMISEREJECTION` policy and kills the process outright — fixed by routing `MAIL_URL=smtp://mailpit:1025` through the shared [Mailpit](mailpit.md) catcher, same pattern as Airflow. (2) the initial `1024M` memory cap was too tight — hit a real `FATAL ERROR: Reached heap limit ... JavaScript heap out of memory` crash just from loading the app's own home page; raised to `2048M` (observed ~630MB steady-state afterward, so this has real headroom, not just barely enough).
- **Rocket.Chat's mandatory (6.x+) setup wizard silently registers a "Cloud" workspace and can send real external email from Rocket.Chat's own SaaS infrastructure** (`cloud@rocket.chat`) to whatever admin address is entered during setup — this is separate from, and unrelated to, this stack's local `MAIL_URL`/Mailpit config; it's Rocket.Chat's own hosted service, not anything routed through the container. Confirmed via a direct query against the running instance:

  ```bash
  docker exec rocketchat-mongodb mongosh --quiet --eval '
    db = db.getSiblingDB("rocketchat");
    printjson(db.rocketchat_settings.findOne({_id: "Register_Server"}));
    printjson(db.rocketchat_settings.findOne({_id: "Cloud_Workspace_Id"}));
  '
  ```

  showed `Register_Server: true` and a real populated `Cloud_Workspace_Id`/`Client_Id`/`Client_Secret` — set by the setup wizard, not anything in this stack's own config. There's no documented public REST API to disconnect an already-registered workspace (only `POST /api/v1/cloud.manualRegister` to register one), so fixing an already-registered instance requires resetting it directly in MongoDB:

  ```bash
  docker exec rocketchat-mongodb mongosh --quiet --eval '
    db = db.getSiblingDB("rocketchat");
    db.rocketchat_settings.updateOne({_id: "Register_Server"}, {$set: {value: false}});
    db.rocketchat_settings.updateMany({_id: {$regex: "^Cloud_Workspace_"}}, {$set: {value: ""}});
  '
  docker restart rocketchat
  ```

  Prevented on any *future* fresh install by `OVERWRITE_SETTING_Show_Setup_Wizard: completed` in `compose.yml`, which skips the wizard (and its cloud-registration step) entirely — the admin account then needs to be created via `INITIAL_USER`/`ADMIN_*` in `.env.example`'s "Remaining Rocket.Chat env vars" block instead of the browser wizard.
- **No auth on `nats`'s monitoring port** — internal-only (`expose`, not `ports`), never reachable from outside the `homeserver` network, so this doesn't matter in practice.
- Prometheus exporters for MongoDB/NATS metrics exist in Rocket.Chat's own official compose reference but were deliberately left out here — this is a playground instance, not a production deployment needing metrics scraping.

## Version line

- **Rocket.Chat `8.5.6`**, the current **LTS** (supported to 2027-07-31, see [endoflife.date](https://endoflife.date/rocket-chat) and the [release life cycle](https://docs.rocket.chat/docs/releaselifecycle)). It moved from the non-LTS 8.8.1 on 2026-10-03 with a reset (the instance was empty).
- **MongoDB `8.0.40-ubi8`**, MongoDB's long-supported yearly major (to Oct 2029). 8.1/8.2/8.3 are short rapid releases, and 8.2 reached EOL on 2026-07-31. Rocket.Chat 8.5.3's own release notes list `MongoDB: 8.0` under *Engine versions*. Upstream's `rocketchat-compose` still defaults to 8.2, so this is a deliberate departure, made per the LTS-always rule ([10 — New Services](../10-new-services.md#which-version-to-run-lts-always)).
- **NATS `2.14.10-alpine`**. NATS supports only its two newest minor versions (2.15, 2.14), and the 2.11 that upstream's compose pins is EOL. 2.14 is the more mature supported line.

---

[← Services Reference](../11-services-reference.md) | [Home](../../setup.md)

## Memory limits

`compose.yml` caps these containers with `deploy.resources.limits.memory` (added 2026-11-08): `mongodb-fix-permission` 128M, `mongodb-init` 512M, `rocketchat-permissions` 64M. Limits are sized from measured idle with headroom, or upstream's documented minimum where one exists; a backstop against one container exhausting host RAM — raise it if `docker inspect <name> --format '{{.State.OOMKilled}}'` shows true.
