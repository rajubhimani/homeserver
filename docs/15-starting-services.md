# 15 — Starting & Stopping Services

Every lifecycle command goes through `homeserver.py`:

```bash
uv run homeserver.py <dev|prod> <action> <target> [flags]
```

- **`dev`** publishes ports on all interfaces.
- **`prod`** binds them to `127.0.0.1` and wg-easy's tunnel address `10.8.0.1` only (see [09 — Firewall](09-firewall.md)).
- **`make`** wraps the same commands: `make up-core` = `homeserver.py $HOMESERVER_ENV up core`, `make up s="a b"`, `make restart g=notes`, `make down s=x ARGS=--no-backup`, `make restore s=x SNAP=<ts>`; `ENV=prod` overrides `HOMESERVER_ENV` from the root `.env`. `make -n <target>` prints the exact command. Full list: `make help`.
- **Targets** can be one or more service names, a tier keyword (`min`, `core`, `monitoring`, `daily`, `browser`, `office`, `automation-ai`, `extra`, `all`), `group:<category-or-subcategory>`, or a bundle name such as `browser`.

## Your stack (setup, start, stop, add, remove)

`uv run homeserver.py setup` answers five questions and saves them in `stack.toml`. From then on these commands run the whole server, and need no `dev`/`prod` (they use `HOMESERVER_ENV` from the root `.env`, which setup sets to `prod`; `--env dev|prod` overrides it). Full guide: [18 — Guided setup](18-guided-setup.md).

| Command | What it does |
|---|---|
| `setup [--answers stack.toml] [--yes] [--no-start]` | The guided first run: questions, plan, every `.env` written, then `start`. `--answers` reads the answers from a file and asks nothing. |
| `start [--no-wg]` | Starts the base and every app in your stack with what each needs and comes with, in order. Running apps are left alone. Opens held first-run hostnames whose admin now exists. |
| `stop [--no-backup] [--with-dependents]` | Stops your stack's apps, a snapshot each, then the shared databases nothing uses. The base stays. Refuses when a running app outside the stack needs one of them, unless `--with-dependents`. |
| `add <app ...>` | Shows the plan, adds the apps to `stack.toml`, writes their `.env`, starts them. |
| `remove <app ...> [--no-backup] [--with-dependents]` | Takes them out of `stack.toml` and stops them (data kept). Support asks first and switches off its app's hook. |
| `plan [quick start \| app ...]` | What would start and why, settings to write, values you must give, memory against RAM. Starts nothing. |
| `why <app>` | Why it runs: in your stack, the base, needed by or support of another app. |
| `env <app ...>` | Writes the app's `.env` from its example (passwords generated), or adds the keys it is missing. Never changes a value. |

## Commands that start services

| Command | What it does |
|---|---|
| `up <service> [<service>...]` | Starts the named services. Already-running ones are left alone (plain `compose up -d`, no recreate). Waits until each is healthy, for as long as that container's own healthcheck allows (`start_period + retries × (interval + timeout)`, never less than 180s), so slow first boots such as Grafana's 5-minute migrations aren't reported as failures. |
| `up <tier>` (`core`, `monitoring`, `daily`, `browser`, `office`, `automation-ai`, `extra`) | Starts that tier, first starting any **lower** tiers that aren't running. It never pulls in **higher** tiers: `up core` never starts `monitoring` or `daily`; `up daily` does start `monitoring` first, since it sits below. |
| `up min` / `up all` | Starts the full list every time. `all` covers MIN through EXTRA, never MANUAL (GitLab). |
| `up group:<name>` | Starts every service sharing that category or subcategory, e.g. `group:notes`. Bundle groups also start what they `requires` (Browser Hub starts `nginx-plain`). |
| `up <bundle>` (e.g. `browser`) | The bundle's members plus whatever they `requires`. |
| `restart <target>` | Recreates the containers (`--force-recreate`) to pick up `.env`/compose changes, then waits until healthy. Starts the service if it was stopped. |
| `update <target>` / `update running` | Pulls newer images, recreates and waits until healthy. `running` = only what's up now. |
| `precreate <target> [--update]` | Creates containers **without starting them**, so they appear in Portainer. `--update` rebuilds stopped ones after config changes and never touches running ones. |
| `restore <service> [--snapshot <ts>] [--with-config]` | Snapshots the current state first, loads the snapshot (latest by default), and starts the service again if it was running. Its config files (`services/<service>/.env`, ...) are put back only where missing. |
| `restore-host-config [--from <folder>] [--snapshot <ts>] [--with-config]` | Puts the root `.env` (and other git-ignored files outside `services/`) back from `<BACKUP_ROOT>/_host/`, only where missing. `--from` names the snapshot folder when the root `.env` (which says where it is) is the file that was lost. Every `backup` run writes that snapshot. See [08 — Maintenance](08-maintenance.md#config-in-snapshots). |
| `reset <service\|tier>` | Takes a verified snapshot, keeps it as `reset-backup-<timestamp>` (outside normal retention, newest 5 kept), wipes that service only, and starts it empty. You must type `reset`, or pass `-y`. Undo with `restore <service> --snapshot reset-backup-<timestamp>` (printed at the end). See [08 — Maintenance](08-maintenance.md#fresh-start-of-a-service-reset), and [16 — MIN/CORE reset runbook](16-min-core-reset-runbook.md) for resetting live services and restoring their data. |

## Flags

| Flag | Effect |
|---|---|
| `--fresh` (`up` only) | Skips the auto-restore described below. It deletes nothing; use `reset` for a real fresh start. |
| `--profile <name>` | Also starts that Compose profile's containers, e.g. GitLab's CI runner. |
| `--no-ml` (`up immich` only) | Starts Immich without its machine-learning container. |
| `--no-wg` (`prod`) | Doesn't start wg-easy first (step 3 below); it stays as it is, e.g. stopped on purpose. Binding `10.8.0.1` then only works with `net.ipv4.ip_nonlocal_bind=1` (`docker/host-boot-safety.sh`); the flag warns if that is off. |
| `--no-backup` (`down`) | Stops without taking a snapshot. |
| `--snapshot <ts>` (`restore`) | Restores a specific snapshot instead of the latest (`snapshots <service>` lists them). |
| `--with-config` (`restore`, `restore-host-config`) | Also replaces config files that differ from the snapshot's copy. Each replaced file is kept as `<name>.pre-restore-<timestamp>`. |
| `--image <repo:tag>` (`migrate`) | The Postgres image to migrate a per-service `<service>-db` to. |
| `-y` / `--yes` | Skips the confirmation that tier, group and bundle commands show, and is required for a non-interactive `reset`. |

## What happens automatically during any start

0. **Config check:** before anything starts, every service in the command is checked, and if one fails, none of them starts. That covers `up`, `restart`, `update`, `reset` and `migrate` (and `restore` of a running service, before it stops anything; data for a stopped service is restored whatever its config). Its `.env` is checked against its `.env.example`, and so is the root `.env`. The check refuses a service when:
   - its `.env` is missing (a snapshot's copy is put back first, if there is one);
   - a key from the example is missing;
   - a value is still placeholder text (`your_…`, `changeme`, `PLEASE_CHANGE_ME`) or the example's domain or address (`yourdomain.com`, `…@example.com`);
   - a value breaks a `# @check` rule;
   - a compose file uses a `${VAR}` that nothing sets;
   - the shared database or cache it logs in to fails the same check.

   Values are never printed. A service that `backup` or `restore` stopped is started again even with a config problem (reported as a warning), since it was running a moment ago. `make check-config` changes nothing, not even a missing `.env`. Run the check without starting anything: `make check-config [s=<service>]`. See [10 — New services](10-new-services.md#config-rules--check-lines).
1. **Shared database:** if the service uses one (`"shared_db"` in `services.json`), [shared-postgres](services/shared-postgres.md) or [shared-mariadb](services/shared-mariadb.md) starts first if it isn't already running, and the service's own database and login are created if missing. An existing database is never wiped. An app whose `DB_HOST` (in its `.env`) points outside the stack, such as a managed database, is skipped: the shared server isn't started or touched for it.
2. **Auto-restore:** if the service has **no** volumes, **no** `service_data/data/<service>/` folder and **no** database on its shared server, but a snapshot exists, `up` restores the snapshot before starting. `--fresh` skips this.
3. **WireGuard:** with `WG_TUNNEL=off` in the root `.env` (a laptop/dev box beside the 24/7 server) none of this applies: wg-easy is manual-only (`up wg-easy` by name), `prod` never asks about it, and every service starts without its `10.8.0.1` port mapping. With the default `WG_TUNNEL=on`, in `prod`, `wg-easy` starts first if its tunnel address isn't up yet, because every service binds a port to `10.8.0.1`. In a terminal it asks `Start wg-easy too? [Y/n]`; answering `n` starts only the requested service(s). With `--yes` or no TTY it starts wg-easy without asking. `--no-wg` skips it without asking. When wg-easy stays off and `ip_nonlocal_bind=0`, the service starts without its `10.8.0.1` port mapping (a temporary compose override drops it), so it is reachable on `127.0.0.1` only until you restart it with wg-easy up.
4. **Proxy swap:** starting `nginx-plain` stops `nginx` (Nginx Proxy Manager), and vice versa. Only one proxy can hold ports 80/443.
5. **Forced reload:** `landing` and `nginx-plain` are always restarted on `up` so their templates pick up config changes.
6. **Data-drive check:** a service refuses to start if its data sits on a drive from `/etc/fstab` that isn't mounted, or is mounted read-only.

## Stopping

- **`down <target>`:** stops the service and takes a snapshot, **if it was running** (`--no-backup` skips the snapshot). An already-stopped service isn't snapshotted again: its last snapshot is still current, and re-snapshotting would only push older snapshots out of retention. A tier keyword stops **only** that tier, in reverse order, never the lower ones. `down all` stops everything in reverse order, including running MANUAL services.
- **`down group:<bundle>`:** never stops the bundle's `requires` infrastructure (e.g. `nginx-plain` keeps running after `down group:browser`).
- **Shared database servers:** they stop automatically when the last service using them goes down. They're also kept up through `backup`/`restore` of a running app.

## Other actions

| Command | What it does |
|---|---|
| `backup <target>` | Takes a snapshot (stops and restarts a running service around it). |
| `snapshots <service>` | Lists a service's snapshots. |
| `dump <service>` | Logical database dump to `service_data/db_dump/<service>/`, for a per-service `<service>-db` or the app's own database on a shared server. |
| `migrate <service> [--image <repo:tag>]` | Moves a per-service `<service>-db` to a different Postgres image via dump and restore (refuses shared-database apps). |
| `logs <service>` | Follows the service's logs. |
| `archive <folder>` | One verified `tar.gz` of everything git doesn't hold (`.env` secrets, `service_data` snapshots and data, git bundle) for an off-machine copy. See [08 — Maintenance](08-maintenance.md#off-machine-copy-archive). |
| `status` / `ps` | What's running, by tier and group, plus the shared database servers and who uses them. |

## Tests

Every behaviour on this page is covered by `uv run pytest` (`tests/test_lifecycle.py`, `tests/test_shared_db.py`, `tests/test_reset.py`). `tests/test_repo_invariants.py` also fails if `homeserver.py` gains an action or flag this page doesn't mention.
