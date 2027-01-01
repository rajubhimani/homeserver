# 08 — Maintenance

[← Landing Page](07-landing.md) | [Home](../setup.md) | [Next: Firewall →](09-firewall.md)

---

## homeserver.py

All services are managed via `homeserver.py` in the repo root.

```bash
# Tiers — MIN ⊂ CORE ⊂ DAILY ⊂ OFFICE ⊂ AUTOMATION-AI ⊂ ALL
uv run homeserver.py dev up min          # infrastructure only
uv run homeserver.py dev up core         # min + nextcloud
uv run homeserver.py dev up all          # everything
uv run homeserver.py dev down min
uv run homeserver.py dev down core
uv run homeserver.py dev down all        # stops every service, reverse order

# Start / stop specific services
uv run homeserver.py dev up jellyfin
uv run homeserver.py dev down mealie
uv run homeserver.py dev up landing nextcloud

# Production (ports on 127.0.0.1 only)
uv run homeserver.py prod up all

# Follow logs
uv run homeserver.py dev logs immich

# Immich — ML container starts by default now; --no-ml excludes it
# (e.g. low-resource machines that don't want face/object detection)
uv run homeserver.py dev up immich --no-ml

# Update running services to latest images
uv run homeserver.py dev update running
uv run homeserver.py dev update all
uv run homeserver.py dev update jellyfin
```

> The shared `homeserver` Docker network is created automatically if missing on every `up` command.

---

## Monthly updates

Pull latest images and recreate containers:

**All services at once:**

```bash
uv run homeserver.py dev update all
uv run homeserver.py prod update all
```

**Only currently running services:**

```bash
uv run homeserver.py dev update running
```

**Individual service:**

```bash
uv run homeserver.py dev update immich
```

---

## Health checks

```bash
# all containers running?
docker ps

# disk usage
df -h /mnt/seagate

# container logs (any service)
docker compose logs --tail=50 <container-name>

# tunnel status (Cloudflare path only)
sudo systemctl status cloudflared
```

### A container looks "running healthy" but the landing page shows it offline

`docker ps` / `docker inspect`'s health status only reflect the container's
own process — they say nothing about whether it's actually reachable by
anything else on the `homeserver` Docker network. A container can be left
with a detached/orphaned network endpoint (its own healthcheck still passes
since that usually only hits `localhost`, but nothing else can reach it, and
if it depends on a sibling container for its own outbound connections —
e.g. `atuin` -> `atuin-db` — even DNS resolution for that sibling fails
outright). This happens whenever the `homeserver` network itself gets
recreated (it did during the 2026-09-04 IPv6-lockdown work, see
[09-firewall.md](09-firewall.md)) without every attached container being
disconnected and reconnected in the same pass.

**A plain `docker restart <container>` does NOT fix this** — restart reuses
the same stale network endpoint. Run:

```bash
uv run homeserver.py fix-network          # lists affected containers, asks to confirm
uv run homeserver.py fix-network --yes    # same, non-interactive
```

This force-recreates only the affected container(s) — via the same compose
project/service/files each was originally started with, read back off its
own Docker labels — leaving bind mounts and named volumes untouched.

---

## Remote Management from Mac

Docker context lets you run all `docker` commands on the server directly from your Mac terminal.

### One-time setup

```bash
# 1. Add server host key to known_hosts
ssh-keyscan -H server-ip >> ~/.ssh/known_hosts

# 2. Copy your SSH key to the server (enter password once)
ssh-copy-id user@server-ip
```

**Step 3 — keep your key loaded (pick one):**

**Option A — macOS Keychain** (persists across reboots, macOS only):

```bash
ssh-add --apple-use-keychain ~/.ssh/id_ed25519
```

Add to `~/.ssh/config` so the key is loaded automatically:

```text
Host server-ip
  UseKeychain yes
  AddKeysToAgent yes
  IdentityFile ~/.ssh/id_ed25519
```

**Option B — auto-start ssh-agent in shell profile** (works on any Unix shell):

Add to `~/.zshrc` or `~/.bashrc`:

```bash
if [ -z "$SSH_AUTH_SOCK" ]; then
  eval "$(ssh-agent -s)" > /dev/null
  ssh-add ~/.ssh/id_ed25519 2>/dev/null
fi
```

Then reload: `source ~/.zshrc`

```bash
# 4. Create and activate the Docker context
docker context create homeserver --docker "host=ssh://user@server-ip"
docker context use homeserver

# verify — should list containers on the server
docker ps
```

### Daily use

```bash
docker context ls
docker context use homeserver   # switch to server
docker context use default      # back to local
docker --context homeserver ps  # one-off without switching
```

> Context persists across terminal sessions.

---

## Running on a resource-constrained host

If your server is a repurposed desktop/laptop (shared with other work, low core count, 8-16GB RAM) rather than a dedicated machine, `up all` can easily oversubscribe it — Postgres instances, Immich, and multi-container stacks like Plane add up fast. Check first, then apply the fixes below only where they help.

**Check current load before assuming a service is broken:**

```bash
uptime           # load average — compare against `nproc`
free -h           # used / free / swap
docker stats --no-stream   # per-container CPU/memory
```

A container reporting "unhealthy" right after a restart batch is often just the healthcheck probe itself failing to get CPU-scheduled in time under load — not a real failure. Check `docker logs <container>` for the app's own "ready" message before assuming the config is wrong.

**1. Run fewer services at once.** This is the first and biggest lever — see the `SERVICES_MIN`/`SERVICES_CORE`/`SERVICES_DAILY`/`SERVICES_OFFICE`/`SERVICES_AUTOMATION_AI`/`SERVICES_EXTRA` tiers in `CLAUDE.md`. Use `up core` day-to-day and bring up `SERVICES_DAILY`/`SERVICES_OFFICE`/`SERVICES_AUTOMATION_AI`/`SERVICES_EXTRA` services individually only when actively using them, instead of `up all`.

**2. Tune every Postgres container's own memory settings, plus a hard cap as a backstop.** A memory cap alone (`deploy.resources.limits.memory`) isn't enough — Postgres doesn't know the cap exists and will try to use its defaults, getting OOM-killed under load (migrations, vacuum, big queries). Tune the internal settings too so it paces itself:

```yaml
services:
  <service>-db:
    image: postgres:18.4
    command: postgres -c shared_buffers=128MB -c max_connections=20 -c work_mem=4MB -c maintenance_work_mem=64MB -c effective_cache_size=256MB
    deploy:
      resources:
        limits:
          memory: 384M
    # ...existing environment/volumes/healthcheck
```

Use `max_connections=20` / cap `384M` for single-consumer services (most of them). Use `max_connections=50` / cap `512M` for services with multiple concurrent DB consumers (Nextcloud, Plane, Immich — each has more than one container talking to its DB).

> **immich-db is a special case.** Its image (`ghcr.io/immich-app/postgres`) defaults to `Cmd: postgres -c config_file=/etc/postgresql/postgresql.conf` — that custom config file is required for pgvector/vectorchord's `shared_preload_libraries`. Any `command:` override on it must **keep** `-c config_file=/etc/postgresql/postgresql.conf` as the first flag and add tuning flags after it:
>
> ```yaml
> command: postgres -c config_file=/etc/postgresql/postgresql.conf -c shared_buffers=128MB -c max_connections=50 -c work_mem=4MB -c maintenance_work_mem=64MB -c effective_cache_size=384MB
> ```
>
> Before overriding `command:` on any vendor-customized Postgres image, check its real default first: `docker inspect <image> --format '{{.Config.Cmd}}'`. Overriding it blind can silently drop required flags.
>
> After changing a DB-only `command:`/`deploy:` block, you only need to recreate that one container — this is much faster than a full service restart, which would otherwise wait on every dependent container's healthcheck:
>
> ```bash
> cd <service>/
> DATA_ROOT="../service_data/<service>" DOMAIN="yourdomain.com" docker compose -f compose.yml -f compose.prod.yml up -d --no-deps <service>-db
> ```
>
> Verify the tuning actually applied (don't just trust `docker ps`):
>
> ```bash
> docker exec <service>-db psql -U <postgres-user> -c "SHOW max_connections; SHOW shared_buffers;"
> ```

**3. Throttle Immich's job concurrency — via the Admin UI, not env vars.** `IMMICH_CONCURRENCY_*` environment variables do not exist in Immich and are silently ignored if set — this is a live database setting, not a compose/env change:

1. Log into Immich as an admin.
2. Go to **Administration → Settings → Job Settings**.
3. You'll see a concurrency slider/number for each job type: Thumbnail Generation, Metadata Extraction, Video Conversion, Face Detection, Smart Search, etc.
4. Set the ones you want throttled (Thumbnail Generation, Metadata Extraction, Video Conversion) down to `1` on a low-core-count host — don't exceed your CPU core count for any of them.
5. Save — takes effect immediately for new jobs, no restart needed.

**4. If your swap is zram (common on modern Fedora/desktop setups), raise `vm.swappiness` instead of lowering it.** Check with `zramctl` and `swapon --show` — if your swap device is `/dev/zram0`, it's compressed RAM, not slow disk. The usual advice to keep swappiness low (Fedora's default is often already conservative, e.g. `10`) is aimed at disk-backed swap. For zram, a higher value (100-180) makes the kernel offload cold pages to it earlier, freeing real RAM sooner instead of waiting until the system is already under pressure:

```bash
cat /proc/sys/vm/swappiness   # check current value
sudo sysctl vm.swappiness=150 # raise for zram (temporary — add to /etc/sysctl.d/ to persist)
```

---

## Per-container memory limits and `HOMESERVER_USERS`

Every container in every `compose.yml` has a `deploy.resources.limits.memory` cap (enforced by `tests/test_sizing.py`). A runaway container then gets OOM-killed on its own instead of pushing the whole host into the kernel OOM killer, which on 2026-11-01 killed VS Code and a browser when ~133 uncapped containers filled 30 GB. The limits are sized for a **household (up to 5 users)**: each service's measured idle memory (its doc's **Memory:** field) with 2-4x headroom, or upstream's documented minimum where one exists. A cap is a backstop, not a tuning target, so it errs generous; GitLab's 6G cap (`SERVICE_ROLLOUT.md`) shows what a cap that's too tight does.

**More users:** set `HOMESERVER_USERS` in the root `.env`. Above 5, `homeserver.py` writes a throwaway override (`$TMPDIR/homeserver-sizing-<service>.yml`) that raises each container listed in that service's `services.json` `"per_user_memory"` to `compose limit + rate x (users - 5)`, rounded up to 64 MiB. Only containers whose memory grows with users carry a rate: web/app workers, Postgres/MariaDB (connections), Jellyfin (streams), guacd (sessions), ONLYOFFICE (editors). Caches, one-shot helpers and single-user apps stay at their compose limit. At 50 users the rates land near each project's team-size guidance (Nextcloud ~4.1G, Authentik server ~2G, ONLYOFFICE ~6G, Mattermost ~3.9G). `up` prints what it raised. Recreate a running service to apply it: `uv run homeserver.py dev restart <service>`.

- **Below 5 nothing shrinks.** The compose limits are already the small-home size.
- **Postgres's internal tuning doesn't scale with it.** A higher cap gives room for more connections, but `shared_buffers`/`max_connections` in each DB's `command:` stay as set (see "Tune every Postgres container" above). Raise those by hand for a large team.
- **Kubernetes ignores it.** `kubernetes/generate.py` renders the compose limits (household size) as request = limit; size a cluster for more users through each service's override.
- **A container killed for hitting its cap** shows `OOMKilled=true`: `docker ps -aq | xargs docker inspect --format '{{.Name}} OOMKilled={{.State.OOMKilled}}' | grep true`. Raise its limit in `compose.yml` (and its doc), or its `per_user_memory` rate if it only runs out with more users.

---

## Capping Docker's total resource usage (Fedora / native Linux)

Applies to whichever machine actually runs `dockerd` — the numbers below
(8 cores, 10GB memory, 50GB disk) were sized for a specific box (16 cores,
30GB RAM, root filesystem is btrfs) — adjust to your own `nproc`/`free -h`
before applying elsewhere. This is a host-level Docker daemon config, not
a per-service `compose.yml` change — nothing here needs a matching
`.env.example`/`docs/services/<service>.md` update, it applies uniformly
to every container on the host. The CLI's own `~/.docker/config.json`
(auth, credential helpers, plugins) is unrelated and has no resource
knobs at all — everything below is daemon-side.

**`docker/` at the repo root runs all of this for you**, parameterized by
`docker/.env` instead of hand-editing the commands below — also handles
Ubuntu (ext4 loopback image instead of a btrfs qgroup) and Windows
(Docker Desktop's own settings file) with the same three commands. See
[`docker/README.md`](../docker/README.md). The manual steps below are
still worth knowing — they're exactly what that script runs, useful for
understanding/debugging rather than typing by hand every time.

**Requires root** (`sudo`) to install — these commands need to be run
manually from a real terminal (a coding assistant without an interactive
sudo prompt can prepare the file contents but can't write to `/etc`
itself).

### Memory + CPU: a systemd slice, not a `docker.service` drop-in

The obvious-looking approach — a `systemd` drop-in on `docker.service`
itself with `MemoryMax=`/`CPUQuota=` — **does not cap container
workloads**, only the `dockerd` management process's own cgroup. With the
`systemd` cgroup driver (`docker info` → `Cgroup Driver: systemd`, true by
default on Fedora), each container's cgroup is created as a **sibling** of
`docker.service` (`system.slice/docker-<id>.scope`), not nested inside it —
so a `docker.service` drop-in silently caps almost nothing.

The correct mechanism: define a systemd **slice** with the real limits,
then tell the daemon to place every container's cgroup under that slice
via `cgroup-parent`.

```bash
sudo tee /etc/systemd/system/docker-workloads.slice <<'EOF'
[Unit]
Description=Resource limit for all Docker containers

[Slice]
# Hard ceiling — cgroup v2 OOM-kills something inside this slice if
# exceeded, never the rest of the host.
MemoryMax=10G
# Soft ceiling, set just under MemoryMax — cgroup v2 starts reclaiming/
# throttling here instead of waiting for the hard kill at MemoryMax,
# smoother degradation under pressure.
MemoryHigh=9G
# 800% = 8 of this host's 16 cores (systemd expresses CPU quota as a
# percentage of one core, so N cores = N*100%).
CPUQuota=800%
EOF

sudo tee /etc/docker/daemon.json <<'EOF'
{
  "cgroup-parent": "docker-workloads.slice",
  "log-driver": "json-file",
  "log-opts": {
    "max-size": "10m",
    "max-file": "3"
  }
}
EOF

sudo systemctl daemon-reload
sudo systemctl restart docker   # interrupts every currently-running container
```

`log-opts` above is a second, independent fix — unbounded container
stdout/stderr is one of the most common silent disk-fillers (same root
cause as the WSL2 VHDX incident below, different mechanism: log growth
instead of image/layer growth). `max-size: 10m` / `max-file: 3` caps each
container's logs at 30MB total, rotated.

Verify after restarting:

```bash
systemctl status docker-workloads.slice     # confirm the slice exists and is active
docker info | grep -i cgroup
systemd-cgtop                               # live view — containers should show under docker-workloads.slice
```

### Disk: btrfs quota on `/var/lib/docker`, not a Docker storage-opt

Docker's own `storage-opts: ["overlay2.size=50G"]` needs the backing
filesystem to support project quotas — XFS (`pquota` mount option) mainly.
It does **not** work on btrfs, which is this host's root filesystem
(`docker info` → `Storage Driver: overlayfs` on top of btrfs) — the option
would be silently ignored or error, not enforced. The real mechanism on
btrfs is a **qgroup limit**, but qgroups apply per-**subvolume**, and
`/var/lib/docker` is very likely just a plain directory inside the root
subvolume on Fedora's default btrfs layout (which typically only splits
out `root` and `home`), not its own subvolume — check first:

```bash
sudo btrfs subvolume show /var/lib/docker
# "ERROR: not a btrfs subvolume" means it's a plain directory — conversion needed below.
# Any real output (a subvolume ID, path, etc.) means it's already its own
# subvolume — skip straight to the "quota enable + limit" commands.
```

**If it's a plain directory**, converting it to its own subvolume is a
one-time, disruptive migration (stops Docker, moves existing image/
container/volume data) — not something to run casually mid-session with
containers up. When ready:

```bash
sudo systemctl stop docker
sudo mv /var/lib/docker /var/lib/docker.bak
sudo btrfs subvolume create /var/lib/docker
sudo cp -a --reflink=always /var/lib/docker.bak/. /var/lib/docker/
# Verify the copy looks complete/sane before deleting the backup:
sudo du -sh /var/lib/docker /var/lib/docker.bak
sudo rm -rf /var/lib/docker.bak
sudo systemctl start docker
```

`--reflink=always` makes the copy near-instant and space-free on btrfs
(copy-on-write metadata clone, not a real data duplication) — if it's
slow, something's wrong (falling back to a real copy) and it's worth
stopping to check available disk space instead of waiting it out.

**Then, either way** (already a subvolume, or just converted):

```bash
sudo btrfs quota enable /var/lib/docker
sudo btrfs qgroup limit 50G /var/lib/docker
```

Verify:

```bash
sudo btrfs qgroup show -r /var/lib/docker   # -r shows the limit alongside current usage
```

Once the quota is hit, Docker gets disk-full errors from individual
operations (pulls, container writes) — same failure shape as the WSL2
VHDX section below, but contained to the 50GB ceiling instead of
consuming the whole root partition. `uv run homeserver.py gc` (prune +
compact — see below) is still the right periodic maintenance regardless
of whether a hard quota is set.

### Host inotify limits: hit when running many containers at once

A different axis from CPU/memory/disk above, and not something
`docker/docker-limits.py` touches — worth checking separately if
containers crash-loop or come up unhealthy right after a host reboot or a
`docker restart` of many containers at once (as opposed to steady-state
OOM/throttling, which the memory slice above already covers). Each
container's `containerd-shim` opens an inotify watch for OOM event
detection, and plenty of app images add their own file-watchers on top
(hot-reload, config/log tailing). Running enough containers concurrently
can exhaust the host's `fs.inotify.max_user_instances` — **128** by
default on Fedora and most distros — well before CPU or memory are
actually the bottleneck. Past that ceiling, `containerd` logs (but
doesn't itself crash on) errors like:

```text
failed to get memory.events watch FD: failed to create inotify fd: too many open files
```

Any container that relies on its own inotify watches during startup can
fail to come up cleanly or flap unhealthy right alongside those log
lines — a different failure mode from an actual memory/CPU shortage, so
it's worth ruling out on its own rather than assuming a bigger
`DOCKER_MEMORY_LIMIT` will fix it.

Raise it (`max_user_instances` is a separate, much lower-ceiling limit
than `max_user_watches` — raising the latter doesn't help here):

```bash
make host-inotify      # host-boot-safety.sh item 12: writes /etc/sysctl.d/90-homeserver-inotify.conf
```

By hand, the same thing:

```bash
sudo tee /etc/sysctl.d/99-inotify.conf <<'SYSCTL'
# Many containers (Docker + a kind Kubernetes node) each need inotify instances
# and watches; the defaults (128 / ~270k) run out ("Too many open files").
fs.inotify.max_user_instances = 1024
fs.inotify.max_user_watches = 524288
SYSCTL
sudo sysctl --system | grep inotify     # takes effect immediately, survives reboots
```

Running a **kind** Kubernetes node next to the Compose stack makes this **required**, not optional. On 2026-10-03, with the defaults still in place, `systemd` started failing with `Failed to allocate manager object: Too many open files` minutes after the test cluster came up. [kind's known issues](https://kind.sigs.k8s.io/docs/user/known-issues/#pod-errors-due-to-too-many-open-files) recommend raising both limits.

Verify:

```bash
sysctl fs.inotify.max_user_instances
journalctl -u containerd --since "-5min" | grep -i "too many open files"   # should go quiet after raising
```

---

## Reclaiming disk space (Docker Desktop on Windows / WSL2)

Docker Desktop's WSL2 VHDX only grows, never shrinks automatically — even after you delete images/volumes, the backing disk file stays large until you reclaim it manually. Do this periodically if `C:` (or wherever the VHDX lives) is filling up.

**Automated (recommended):**

```bash
uv run homeserver.py gc          # prompts for confirmation first
uv run homeserver.py gc --yes    # skip the prompt
```

Runs `docker system prune -a --volumes -f` + `docker builder prune -a -f`, then on Windows also trims the WSL2 VM's filesystem (`fstrim -av`), shuts down WSL, and compacts the VHDX via `diskpart` — the same steps as the manual procedure below, in the right order. **Must be run from an Administrator terminal** for the compaction step to actually take effect — `diskpart` silently no-ops otherwise; the command detects this, skips compaction, and tells you to re-run elevated rather than pretending it worked. On native Linux Docker, pruning is the whole story (no VHDX involved) and it stops there. Prunes the whole Docker host, not just this stack — if other projects share this Docker install, their unused resources get pruned too, which is exactly why it asks for confirmation first.

**Manual, or if you want to understand/debug what the command above is doing:**

**1. Check what's actually using space, then prune.** Compacting only shrinks the file to match what's used *inside* it — pruning first is what makes compacting worthwhile:

```powershell
docker system df -v              # see what's using space, per image/container/volume
docker system prune -a --volumes -f
docker builder prune -a -f
wsl --shutdown
```

> `--volumes` deletes unnamed/anonymous volumes too — this is safe for build caches and dangling layers, but double-check you don't have unmounted named volumes here you still want.

**2. Find and check the current VHDX size.** The path/filename depends on Docker Desktop version:

- Newer (4.20+, WSL disk mount): `%LOCALAPPDATA%\Docker\wsl\disk\docker_data.vhdx`
- Older: `%LOCALAPPDATA%\Docker\wsl\data\ext4.vhdx`

```powershell
wsl --shutdown
Get-Item "$env:LOCALAPPDATA\Docker\wsl\disk\docker_data.vhdx" | Select-Object Name, @{N='SizeGB';E={[math]::Round($_.Length/1GB,2)}}
```

**3. Compact it via `diskpart`:**

```powershell
wsl --shutdown
diskpart
```

Inside the `diskpart` prompt:

```text
select vdisk file="C:\Users\<you>\AppData\Local\Docker\wsl\disk\docker_data.vhdx"
attach vdisk readonly
compact vdisk
detach vdisk
exit
```

Then re-run the `Get-Item` check from step 2 to confirm it shrank.

**If `diskpart` barely shrinks it:** the newer `wsl\disk\` layout sometimes holds onto space more stubbornly than the older `ext4.vhdx` did. Export/reimport is more reliable there:

```powershell
wsl --shutdown
wsl --export docker-desktop-data "D:\docker-backup.tar"
wsl --unregister docker-desktop-data
wsl --import docker-desktop-data "C:\Docker\wsl-data" "D:\docker-backup.tar" --version 2
```

After reimporting, open Docker Desktop → **Settings → Resources → Advanced** and confirm the disk image location points at the new import path — some versions recreate a fresh VHDX at the default location on next launch instead of picking up the import.

---

## Backup drive

Every app on another disk, encrypted, ready to come back on any computer. It works like git: the first backup copies everything, later ones add only what changed, and you can go back to any saved day. It uses [restic](https://restic.net).

| You want to | Command |
| --- | --- |
| Choose the drive and make the password (once) | `make backups-setup` |
| Save everything now / one app | `make backups-save` / `make backups-save s=immich` |
| See what is saved, and whether a reset is safe | `make backups` |
| Bring an app back | `make backups-restore s=immich` |
| ... as it was on a day | `make backups-list s=immich`, then `make backups-restore s=immich DATE=2026-12-31` |
| Check the drive for damage | `make backups-check` (all data: `ARGS=--full`) |
| See it in the browser | [Backrest](services/backrest.md) |
| Every night by itself | `make host-nightly-backup` |

**Write the password on paper.** Nobody can open the backups without it. Keeping it only in Vaultwarden doesn't help after a reset: Vaultwarden is in the backup.

**A new computer:** install Docker, download this project, run `make setup` and answer yes to "Bring back apps from a backup drive?". It asks for a data folder, the drive and the password, then brings back the settings and every app.

**What is saved:** volumes, data folders, photos and files, databases, each app's `.env` and the root `.env`. Stopped apps are saved too. **Not saved:** Jellyfin's film folder (too big, and usually replaceable; `backup_skip` in `services.json`), rebuildable caches, a database at a cloud provider, and your personal files outside homeserver. `make backups` lists the folders it leaves out.

**How long an app is offline.** A running app is copied once while it runs, then stopped for a second pass that reads only what changed, so its files and database match. Then it starts again.

**How long copies are kept:** the last 3, one per day for 7 days, per week for 4 weeks, per month for 6 months.

**Restoring replaces what the app holds now.** That is saved to the drive first (marked "what a restore replaced" in the list). If that save fails, nothing is restored.

**When the drive isn't plugged in,** backups stop with a message and write nothing. The nightly run makes the local snapshots below instead, and alerts once the last full backup is more than 3 days old.

**How it differs from the snapshots below:** those are quick copies on this computer that `down` makes by itself, without photos. They undo a mistake. The backup drive is for a broken disk, a reset or a move.

**Without this project,** restic opens the drive by itself; `READ-ME-FIRST.txt` on the drive says how.

## Nightly backup

`sudo bash docker/host-boot-safety.sh` (item 7) installs `homeserver-nightly-backup.timer`: **every night at 03:00** it runs `homeserver.py backups nightly`. With a [backup drive](#backup-drive) plugged in, that saves every app to it. Otherwise it runs `homeserver.py prod backup running --no-wg`, which stops each running service for a few seconds, snapshots it into `<BACKUP_ROOT>/<service>/<timestamp>/` (`BACKUP_ROOT` from the root `.env`) (the newest `BACKUP_RETENTION`, 5, are kept) and starts it again. A full run is a couple of GB. A night the machine was off runs at the next boot (`Persistent=true`). A failure sends an ntfy alert (same path as the mount watch) and is in the journal.

**A failed snapshot.** If any part of a snapshot fails (a volume, the data folder or the database dump), the command exits non-zero, which triggers that alert. The folder is renamed `<service>/failed-<timestamp>/` so you can look at it, and `restore`, `reset` and the automatic restore never use it. No older snapshot is pruned that night, so a run of bad nights can't push out the good ones. Delete `failed-*` folders by hand once you know why. Each archive is written as `<name>.part`, checked with `gzip -t` and only then given its real name, so a file with a real name is always complete. `restore` and `migrate` stop if their safety snapshot of the running service fails, and leave it running as it was.

### Config in snapshots

Data without its config can be useless: Firefly's `APP_KEY` in `services/firefly/.env` decrypts its database. So snapshots carry every **git-ignored file** of the repo, the files that exist only on this machine. Git decides, so a new `sync.env` or `.pem` is covered without a code change. Folders git ignores whole (`.venv/`, `research/`, caches), logs and files over 5 MB are left out.

- **A service's files** (`services/<service>/.env`, ...) go into its own snapshot as `config_<timestamp>.tar.gz`.
- **Everything else** (the root `.env`, `kubernetes/.env`) goes into `<BACKUP_ROOT>/_host/<timestamp>/`, written by every `backup` run, the nightly one included. An unchanged copy writes nothing, so routine backups don't push older, different copies out of `BACKUP_RETENTION`.
- **Not included:** the host fixes' saved originals in `/var/lib/homeserver-host/original/` (what `host-boot-safety.sh --revert` puts back). They live on the OS disk, so they're lost only together with the OS, and a fresh OS has nothing to revert.
- **Not encrypted** (decided 2026-12-09, backups stay on this machine): snapshot folders are mode `700`, and every file in them is `600`, owned by you: config archives, data archives and database dumps (data archives and dumps since 2026-12-10; they're written by a root container and handed to the snapshot folder's owner). `make dump` files and `make archive` output are `600` too. Encrypt before copying backups anywhere else.
- **Restore** puts a config file back only where it is missing; one that changed since is kept, with a note. `--with-config` replaces it and keeps the current copy as `<name>.pre-restore-<timestamp>` (git-ignored). Replacements happen after the safety snapshot, so it holds the old copies. `restore <service>` handles the service's files; `restore-host-config` (`make restore-host-config`) the root `.env`. If the root `.env` is the file that was lost, nothing says where `BACKUP_ROOT` is (paths are never guessed), so name it: `restore-host-config --from <BACKUP_ROOT>` (`make restore-host-config FROM=<folder>`). `reset` never touches config.

Why: after an SSD wipe Docker's volumes are gone (they live in `/var/lib/docker` on the SSD), and the snapshots are what you restore from. On 2026-10-05 the newest were three days old.

- **Next run and history:** `systemctl list-timers homeserver-nightly-backup`, `journalctl -u homeserver-nightly-backup`.
- **Run it now:** `uv run homeserver.py prod backup running --no-wg` (`--no-wg` keeps it from starting wg-easy as a side effect).
- **`backup running` silently did nothing** until 2026-10-06: the parser accepted the word and no branch handled it, so it reported success after backing up nothing. It now backs up what is running, and a backup with nothing to do is an error (tests pin both).
- **Restore:** `uv run homeserver.py prod restore <service>` (newest snapshot) or `--snapshot <timestamp>`.
- **After an SSD wipe, `up` restores what is missing (2026-10-06).** Docker's volumes live on the SSD, `service_data/` on the HDD. `up` used to auto-restore only when the data folder, the volumes and the database were *all* missing, so a service whose folder survived started on an empty database (Uptime Kuma showed its first-run setup page), and the next nightly snapshot recorded that empty state and would have pruned the good ones within five nights. Now `up` restores, before starting, every named volume the newest snapshot holds that Docker lacks, and a shared database that is gone; volumes that exist are never touched, and `--fresh` still means blank. If a service already started empty, restore a good snapshot by hand before the retention prunes it: `uv run homeserver.py prod restore <service> --snapshot <timestamp>` (list them with `snapshots <service>`).

## Boot safety

On a reboot, `dockerd` restarts every `restart: unless-stopped` container itself, in parallel, with no `depends_on` ordering and without going through `homeserver.py`. On a host with separate data drives that produced two failure modes (both hit on 2026-09-25):

1. **Containers bind the empty directory under an unmounted data drive.** Both data drives are `nofail` in `/etc/fstab`, so the host boots without waiting for them — Docker started at 08:08:47, the data drive finished mounting at 08:08:56. Containers started in that window got bind mounts pointing at the root disk's empty directory under the mount point: data written there is on the wrong disk, and state files look missing (Beszel's agent regenerated its fingerprint → hub rejected it with `fingerprint mismatch` → "server down"; `cloudflared-watchdog` failed because an earlier race had auto-created `watchdog.sh` as a *directory* on the underlay). A `docker restart` of the affected container re-resolves the mount.
2. **`10.8.0.1` port binds fail.** Every prod service mirrors its ports to `10.8.0.1` (wg-easy's tunnel address), but `wg0` is created by the wg-easy *container*. Anything Docker autostarts first fails with `failed to bind host port 10.8.0.1:<port>/tcp: cannot assign requested address` — and Docker never retries a container that failed during network setup, so it stays `Exited`. The failed attempt can also leave the container with no network endpoint (then `could not translate host name "<x>-db"` / `EAI_AGAIN`) — `homeserver.py fix-network --yes` repairs that.

**Host fix — run once, as root:**

```bash
make host-check                           # which items are applied (no sudo)
make host-setup                           # all items, yes/no for each (YES=1: no questions)
make host-revert-<item> / make host-revert # put items back exactly as they were (see INSTALL.md "Going back")
make host-<item>                          # one item, e.g. make host-firewall (= --only firewall)
sudo bash docker/host-boot-safety.sh      # idempotent; --revert <item|all> undoes it from the saved original
# (run via 'bash' -- the file has no execute bit, so 'sudo docker/host-boot-safety.sh' fails)
```

The data drives are the `/etc/fstab` mount points that `DATA_DIR`, `MEDIA_DIR`, `BACKUP_ROOT` and the repo live on (root `.env`), worked out by `uv run homeserver.py paths`; on a single-disk machine there are none, so Docker never refuses to start. Override with `make host-setup HOST_DATA_MOUNTS=... HOST_MEDIA_MOUNTS=...`. Item names: `bash docker/host-boot-safety.sh --list`; [INSTALL.md](../INSTALL.md#4-host-setup-every-fix-this-stack-has-needed) has the table of what each one fixes.

It installs:

- `/etc/systemd/system/docker.service.d/wait-for-data-mounts.conf` — `RequiresMountsFor=<data drives> <media drives>` (Docker won't start at all without the repo/`service_data` drive or the media drive — better than writing to the wrong disk; the media drive is required too because Jellyfin/Nextcloud/Immich bind paths on it and dockerd's autostart bypasses `homeserver.py`'s check). Trade-off: a dead or unmounted media disk keeps the whole stack down until it is fixed (or the drop-in is removed with `--remove`). Takes effect from the next boot.
- `/etc/sysctl.d/90-homeserver-nonlocal-bind.conf` — `net.ipv4.ip_nonlocal_bind=1`, so docker-proxy can bind `10.8.0.1` before `wg0` exists. The firewall still gates who can reach it.
- `homeserver-docker-forward.service` (+ `/usr/local/bin/homeserver-docker-forward`) — re-allows forwarding for VM bridges and WireGuard clients (`HOST_FORWARD_IFACES`: libvirt `virbr+`, VirtualBox `vboxnet+`, VMware `vmnet+`, LXD `lxdbr+`, Incus `incusbr+`, `wg0`) past Docker's `FORWARD` DROP policy, re-applied every time Docker (re)starts. Without it a VM gets a DHCP lease but no internet (hit 2026-09-26 on the `win11` VM right after a Docker restart). See [09-firewall.md](09-firewall.md#docker-vs-vms-and-the-vpn).
- `homeserver-mount-watch.timer` — every 5 min, a script copied to `/usr/local/bin/` (so it still runs if the data drive itself is missing) checks each data drive is mounted and read-write, and alerts via ntfy's `homeserver-alerts` topic (token reused from `services/ntfy/.env`, re-alerts at most every 6h). Caveat: ntfy's own data lives on the data drive, so a missing data drive only reaches the journal (`journalctl -u homeserver-mount-watch`) — but with the drop-in above, Docker doesn't start at all in that case either.
- SELinux boolean `virt_use_fusefs=on` (`setsebool -P`, persistent). A drive mounted through ntfs-3g (`fuseblk`) is labelled `fusefs_t` by SELinux and can't be relabelled; with the boolean off, libvirt/QEMU VMs fail with `Could not open '<media drive>/OS-ISO/<file>.iso': Permission denied` even though the ISO is `rwxrwxrwx` (hit 2026-10-06 installing Win11 in virt-manager). Check with `getsebool virt_use_fusefs`; if it ever fails again, `sudo ausearch -m avc -ts recent` shows the denial. Applied on the host immediately; the script makes it survive a reinstall.
- Host firewall lockdown (firewalld): on the zone of the default-route interface (e.g. `FedoraWorkstation` / `wlp13s0`) it removes the `1025-65535` tcp+udp allows, keeps only `51820/udp` (WireGuard) and enables masquerade (wg-easy full-tunnel clients). The hand-applied fix from 2026-09-04 was lost in the 2026-10-04 reinstall, which left every high port reachable over the host's public IPv6 address and would have exposed GNOME RDP (3389) the moment it was switched on. Guacamole is unaffected (`guacd` reaches the host over the Docker bridges, firewalld's `docker` zone, target ACCEPT). `--remove` deliberately leaves the firewall as is. Background and manual commands: [09-firewall.md](09-firewall.md).
- wg-easy host prerequisites: `/etc/modules-load.d/wg-easy.conf` (`iptable_nat`, `ip6table_nat`) and `/etc/sysctl.d/99-wg-easy.conf` (IPv6 forwarding), both applied immediately. wg-easy is `network_mode: host`, so they can't be set from the container; without the modules `wg-quick` fails with `can't initialize iptables table 'nat'`. Lost in the 2026-10-04 reinstall. Details: [wg-easy](services/wg-easy.md#3-kernel-nat-modules).
- `/etc/systemd/resolved.conf.d/90-homeserver-dns.conf` — `DNS=1.1.1.1 9.9.9.9`, public resolvers next to the router's. On 2026-10-06 the router/ISP DNS timed out (cloudflared `lookup region1.v2.argotunnel.com: i/o timeout` at 10:30/11:00/12:26 IST; later the watchdog's `Could not resolve host`) while the public sites degraded for hours. `DNS=` is tried together with the per-link servers and fails over on timeout; `FallbackDNS=` would not help, since systemd-resolved only uses it when no other server is known. Containers pick it up when they are recreated (Docker reads `/run/systemd/resolve/resolv.conf`). Trade-off: some lookups leave via Cloudflare/Quad9 instead of the ISP.
- `/etc/sysctl.d/90-homeserver-inotify.conf` (item 12, `make host-inotify`) — `fs.inotify.max_user_instances=1024`, `max_user_watches=524288`. See [Host inotify limits](#host-inotify-limits-hit-when-running-many-containers-at-once). Not undone by `--remove`.
- WireGuard's `wg0` in firewalld's `trusted` zone (item 13, `make host-wg0-zone`) — without it VPN clients get nothing from `10.8.0.1:<port>`. See [09-firewall.md](09-firewall.md#restoring-fast-direct-access-safely-the-1001-pattern).
- `browser-lan-block.service` (item 14, `make host-browser-lan-block`) — remote browsers can't reach the LAN. Needs the `homeserver` network, so it is skipped with a warning until the stack has run once. See [browser-hub](services/browser-hub.md).
- `/etc/udev/rules.d/90-homeserver-sata-alpm.rules`, plus the tuned profile `balanced-nolpm` where tuned is installed. These keep every SATA link at `max_performance`, so the system SSD can't drop off the bus and freeze the host. See [System freezes / SSD drops off the bus](#system-freezes--ssd-drops-off-the-bus-sata-link-power).

**Repo-side guard (no setup needed):** `homeserver.py up`/`update`/`restart` refuse to start a service whose `DATA_ROOT` — or any path-valued var in its own `.env` (`UPLOAD_LOCATION`, `MEDIA_ROOT`, `OS_ISO_ROOT`, …) — sits on an `/etc/fstab` mount that is unmounted or read-only. This only covers starts through `homeserver.py`, not dockerd's own autostart — hence the host fix above.

**An NTFS media drive came up read-only.** The boot journal says `Metadata kept in Windows cache, refused to mount. Falling back to read-only mount` — Windows was last shut down with Fast Startup or hibernation, leaving the volume dirty. Permanent fix: in Windows, `powercfg /h off` (disables both), then shut down fully. To recover from Linux without booting Windows (discards any hibernated Windows session):

```bash
uv run homeserver.py prod down immich nextcloud jellyfin --no-backup
MEDIA=/mnt/media                                         # the drive MEDIA_DIR is on
sudo umount "$MEDIA"
sudo ntfsfix -d "$(findmnt -no SOURCE --fstab "$MEDIA")"   # or the partition, e.g. /dev/sdb1
sudo mount "$MEDIA" && findmnt -no OPTIONS "$MEDIA"         # should start with rw
uv run homeserver.py prod up immich nextcloud jellyfin
```

**After any reboot, check for containers bound to the wrong disk** (set `DATA` to the drive `DATA_DIR` is on; compares each bind under it by device inside the container with the real one; images without `sh`, e.g. `beszel`/`portainer`, can't be checked this way):

```bash
DATA=/mnt/data; real=$(mountpoint -d "$DATA"); for c in $(docker ps -q); do n=$(docker inspect $c --format '{{.Name}}'); for s in $(docker inspect $c --format '{{range .Mounts}}{{if eq .Type "bind"}}{{.Destination}}|{{.Source}} {{end}}{{end}}'); do dst=${s%%|*}; src=${s#*|}; case $src in "$DATA"/*) d=$(docker exec $c sh -c "grep -F ' $dst ' /proc/self/mountinfo | head -1 | cut -d' ' -f3" 2>/dev/null); [ -n "$d" ] && [ "$d" != "$real" ] && echo "BAD $n $dst dev=$d";; esac; done; done
```

### The host went to sleep: every site down for hours

**Symptom:** all public sites answer `530` (or are unreachable) and the cluster looks fine when you look, or the sites come back by themselves after you touch the machine. The `cloudflared` log is silent for hours.

**Cause (2026-10-05):** the desktop **suspended itself**. GNOME's default is "automatic suspend after 15 minutes of inactivity" (`org.gnome.settings-daemon.plugins.power sleep-inactive-ac-type 'suspend'`, timeout 900), even on mains power. The journal shows it exactly:

```text
10:19:37 systemd-logind: The system will suspend now!
10:19:38 NetworkManager: manager: NetworkManager state is now DISABLED (ASLEEP)
16:07:31 kernel: ACPI: PM: Waking up from system sleep state S3
```

While suspended nothing runs (Docker, the kind node, the tunnel). On waking, `cloudflared` still reported `readyConnections: 4`, but Cloudflare's edge had dropped its connections and returned `530 / error code: 1033`; restarting the pod (`kubectl -n apps rollout restart deploy/cloudflared`) re-registered it.

**Check:** `journalctl --since today | grep -E "will suspend|Waking up from system sleep"`, and `systemctl is-enabled suspend.target` (should say `masked`).

**Fix (permanent):** `sudo bash docker/host-boot-safety.sh` (item 6) masks `sleep`, `suspend`, `hibernate` and `hybrid-sleep`, so nothing (the desktop, the login screen, a key press) can suspend the host. Also switch off the desktop's own setting: `gsettings set org.gnome.settings-daemon.plugins.power sleep-inactive-ac-type 'nothing'`. `cluster.py verify` flags a host that can still sleep.

### System freezes / SSD drops off the bus (SATA link power)

**Symptom:** the whole machine freezes and the screen goes dark. Only a forced reboot helps, and the previous boot's journal just stops, with no error at the end, because the disk it would log to is gone. Before that, the same boot's kernel log has repeated link errors on one SATA port:

```text
ata8: SError: { PHYRdyChg CommWake UnrecFIS DevExch }
ata8.00: failed command: DATA SET MANAGEMENT ... (ATA bus error)
ata8: hard resetting link
```

On this host on 2026-10-02 there were 98 of these in a day on the system SSD (WD Green 240GB, which holds the OS, `/home` and every Docker volume), until a final drop froze the host.

**Cause:** SATA link power management (ALPM). With power saving on, the link sleeps between commands, and some drives (budget SSDs in particular) sometimes fail to wake it up (`PHYRdyChg CommWake`). Fedora's default **tuned** `balanced` power profile sets `alpm=med_power_with_dipm` on every port, overriding the kernel's own setting (even `ahci.mobile_lpm_policy=1` on the boot line). Others report the same failure with the same fix: [Fedora Discussion](https://discussion.fedoraproject.org/t/fc44-problem-with-link-power-management-policy-type-med-power-with-dipm-on-wd-gold-hdd/190748), [Arch forums](https://bbs.archlinux.org/viewtopic.php?id=303095), [Arch forums (WD drive)](https://bbs.archlinux.org/viewtopic.php?id=298023).

**Diagnose** (rule out the drive and cable before blaming power management):

```bash
# 1. Link errors in the previous boot (-b -1), per port
journalctl -k -b -1 | grep -E 'ata[0-9]+.*(hard resetting|SError|exception)' | grep -oE 'ata[0-9]+' | sort | uniq -c

# 2. Which disk is on that port
for p in /sys/class/ata_port/ata*; do d=$(ls -d $p/device/host*/target*/*/block/* 2>/dev/null | xargs -rn1 basename); [ -n "$d" ] && echo "$(basename $p) -> $d"; done

# 3. Drive health. UDMA_CRC_Error_Count > 0 means the cable/port;
#    reallocated/pending/grown bad blocks > 0 mean the drive is failing;
#    all 0 points to link power management.
sudo smartctl -A /dev/sdX | grep -E 'Reallocated|Pending|Grown_Bad|UDMA_CRC|Unexpected_Power_Loss'

# 4. Current policy: anything but max_performance on that port means power saving is on
grep . /sys/class/scsi_host/host*/link_power_management_policy
tuned-adm active
```

**Fix (permanent, item 5 of the boot-safety script):**

```bash
sudo bash docker/host-boot-safety.sh      # idempotent; --revert <item|all> undoes it from the saved original
```

It keeps every SATA link at `max_performance` in two ways:
- **A udev rule**, `/etc/udev/rules.d/90-homeserver-sata-alpm.rules`, for any distro. It is applied right away as well.
- **A tuned child profile** where tuned is installed (Fedora/RHEL). The profile, `/etc/tuned/profiles/balanced-nolpm/tuned.conf`, is `include=balanced` plus `[scsi_host] alpm=max_performance`. It's needed because tuned re-applies its own `alpm=` after udev. With tuned-ppd, `balanced=balanced-nolpm` in `/etc/tuned/ppd.conf` makes the desktop's "Balanced" power mode use it.

The equivalent by hand, for reference:

```bash
echo max_performance | sudo tee /sys/class/scsi_host/host*/link_power_management_policy   # until reboot
sudo mkdir -p /etc/tuned/profiles/balanced-nolpm
printf '[main]\ninclude=balanced\n\n[scsi_host]\nalpm=max_performance\n' | sudo tee /etc/tuned/profiles/balanced-nolpm/tuned.conf
sudo sed -i 's/^balanced=balanced$/balanced=balanced-nolpm/' /etc/tuned/ppd.conf
sudo systemctl restart tuned-ppd tuned && tuned-adm active      # -> balanced-nolpm
```

**Verify:** every port with a policy shows `max_performance`. Ports showing `keep_firmware_settings` have no ALPM support, so leave those alone. A day later this should print `0`, where before it was several per hour:

```bash
journalctl -k -b 0 | grep -c 'hard resetting link'
```

If errors continue at `max_performance`, the cause is hardware: reseat or replace the SATA data and power cables, try another port, and watch `UDMA_CRC_Error_Count` and `Unexpected_Power_Loss` in SMART.

**Trade-off:** about 1W per drive. Picking "Power Saver" in the desktop's power menu (tuned's `powersave` profile) turns ALPM back on, so stay on Balanced or Performance. On a laptop running on battery, tuned-ppd's `[battery]` mapping still uses `balanced-battery`, with ALPM on.

---

## Troubleshooting

Reactive fixes, keyed by symptom:

| Problem | Fix |
| --- | --- |
| Container not starting | `uv run homeserver.py dev up <service>` then check `uv run homeserver.py dev logs <service>` |
| `network homeserver not found` | `homeserver.py` auto-creates it — or run `docker network create homeserver` manually |
| Data drive not mounted / read-only; `homeserver.py` says "Not starting … fix the mount first" | See [Boot safety](#boot-safety) below |
| Host freezes and needs a forced reboot; `ata*: hard resetting link` / `PHYRdyChg CommWake` in the kernel log | SATA link power management. See [System freezes / SSD drops off the bus](#system-freezes--ssd-drops-off-the-bus-sata-link-power) |
| Tunnel not routing | `sudo systemctl restart cloudflared` → `journalctl -u cloudflared -f` |
| Nextcloud/Postgres data directory ownership or corruption error | **Do not delete the data to "fix" this** — Postgres/MariaDB/RabbitMQ data lives in a named Docker volume (not a bind mount), so this class of error shouldn't occur under normal operation. If it does, first `uv run homeserver.py dev restore <service>` from the last snapshot rather than resetting; see the `homeserver-postgres` skill for why bind-mounting DB data is unsafe and never worth reintroducing |
| Nextcloud trusted domain error | Should self-heal on next restart — `nextcloud/hooks/before-starting/02-configure-proxy.sh` sets `trusted_domains`/`trusted_proxies` via `occ` automatically on every startup. If it persists, check the hook actually ran: `docker exec nextcloud php occ config:system:get trusted_domains`; see [`docs/services/nextcloud.md`](services/nextcloud.md) |
| Immich `ENOTFOUND database` | `DB_URL` must use `immich-database` as hostname, not `localhost` |
| Immich `ENOTFOUND redis` | `REDIS_HOSTNAME: immich-redis` must be in environment block |
| Mealie DB connection error | Check `POSTGRES_SERVER` (not `POSTGRES_HOST`) in compose environment |
| Landing status always green | Container responding with 502 — check if service is actually running |
| Landing nginx fails to start | `host not found in upstream` — ensure `set $upstream` is used in `nginx.conf` |
| `docker ps` from Mac fails | Run `eval "$(ssh-agent -s)" && ssh-add ~/.ssh/id_ed25519` |
| `Host key verification failed` | Run `ssh-keyscan -H server-ip >> ~/.ssh/known_hosts` |

## Common gotchas

Preventive knowledge — things to know *before* they bite you, as opposed to the reactive fixes above:

- **Passwords in `.env`** — avoid `$`, `'`, `!`. Use alphanumeric or escape `$` as `$$`
- **Shared network** — must exist before any `docker compose up`. Re-create with `docker network create homeserver`
- **No SSL in the reverse proxy (Cloudflare path)** — Cloudflare terminates TLS. Adding certs causes double-encryption
- **Immich admin** — must be created via browser on first launch, not env vars
- **Vaultwarden signups** — disabled by default. Invite users via `/admin` panel
- **Mealie default login** — `changeme@example.com` / `MyPassword` — change immediately
- **Landing nginx config changes** — require container restart; `index.html` changes do not
- **compose.yml indentation** — use 2 or 4 spaces consistently, never tabs
- **Docker context is global** — switching affects all terminal windows

---

[← Landing Page](07-landing.md) | [Home](../setup.md) | [Next: Firewall →](09-firewall.md)

For every way to start and stop services, see [15 — Starting & Stopping Services](15-starting-services.md).

## Off-machine copy (`archive`)

```bash
uv run homeserver.py archive "/run/media/$USER/<external drive>/homeserver-backup"
```

Writes `homeserver-archive-<timestamp>.tar.gz` and a `.sha256` next to it, containing everything a fresh clone can't recreate:
- `homeserver/`: every git-ignored file in the repo (all `.env` secrets, `CLAUDE.md`/`AGENTS.md`/`.claude`, `research/`, …). The list comes from git itself, so new ignored files are covered automatically.
- `service_data/`: every snapshot (the **only** copy of the databases, which are Docker named volumes), the `reset-backup-*` folders, live data and database dumps. `cache/` is left out, since it's regenerable.
- `meta/`: README with restore steps, a MANIFEST (date, git commit, each service's latest snapshot) and a git bundle of the repo (keeps unpushed commits).

Files are read through a throwaway root container, so root-owned files can't be silently skipped. The command refuses a missing destination or too little space, and only writes the checksum after reading the whole archive back and finding all three parts. If services are running it warns, because their live data may be mid-write (snapshots are always consistent); run it after `down all` for a fully consistent copy. Media folders outside `service_data/` (e.g. on a media drive) aren't included and need their own sync.

Check a copy later with `sha256sum -c homeserver-archive-<timestamp>.tar.gz.sha256`.

### Restoring from an archive (new machine or a rebuilt disk)

You need Docker (or Podman), git and [uv](https://docs.astral.sh/uv/), and a user that can run Docker. The archive's `meta/README.txt` has the same steps in short form.

```bash
A=homeserver-archive-<timestamp>.tar.gz
sha256sum -c "$A.sha256"                           # the copy is intact

# 1. Unpack as root, with numeric owners: most files belong to app uids
#    (Grafana 472, Loki 10001, www-data 33, ...), not to you.
sudo mkdir -p /restore
sudo tar --numeric-owner -xpzf "$A" -C /restore

# 2. The repo, including unpushed commits, from the bundle
git clone /restore/meta/homeserver.bundle ~/homeserver
git -C ~/homeserver checkout <branch>              # "git: branch ..." line in /restore/meta/MANIFEST.txt
git -C ~/homeserver remote set-url origin <your GitHub URL>

# 3. The git-ignored files: every .env, CLAUDE.md, .claude/, ...
#    Use "/." and not "/*": the shell's * skips dotfiles such as the root .env.
cp -a /restore/homeserver/. ~/homeserver/

# 4. The data back in place: to DATA_DIR from the root .env (required, never guessed).
sudo mv /restore/service_data ~/homeserver/service_data      # or e.g. /mnt/data/homeserver when DATA_DIR says so
```

Then, in `~/homeserver`:

1. Check the root `.env` for this machine (`RUNTIME`, `DOCKER_SOCKET`). `DOMAIN` and every service's secrets come back unchanged.
2. Run `uv sync`.
3. Run `uv run homeserver.py prod restore all -y`. It loads every service's named volumes (the databases) and data folder from its latest snapshot. Apps on a shared database server start [shared-postgres](services/shared-postgres.md)/[shared-mariadb](services/shared-mariadb.md), recreate their own login and database, and load their dump. Services without a snapshot are skipped and keep the live data that came out of the archive. GitLab is MANUAL-tier, so restore it separately with `restore gitlab` if you use it.
4. Run `uv run homeserver.py prod up all`, or the tiers you actually want.
5. Copy the media back on its own (Immich photos, the Jellyfin library, Nextcloud user files). It isn't in the archive.

Plain `up` would *not* restore here. Auto-restore only fires when a service has no volumes **and** no `service_data/data/<service>/`, and moving `service_data` into place above already put the data folders back. That's why `restore all` has to be run explicitly.

## Copying a service's data back from another drive

Use this when a service came up empty (a data drive was missing and Docker created blank folders) and the real data is on another disk: a pendrive, a laptop, the old drive. It copies the service's whole `service_data/data/<service>/` folder over the empty one. The service must be stopped first: overwriting a live database corrupts it.

```bash
cd ~/homeserver

# 1. Stop the service. --no-backup skips the automatic snapshot, which would only record the empty state.
uv run homeserver.py prod down <service> --no-backup

# 2. Copy with sudo so the original owners and permissions are kept (containers expect their own uid).
#    BOTH paths must end in "/" so the contents land inside the folder.
sudo rsync -aH --info=progress2 /path/to/old/service_data/data/<service>/ ~/homeserver/service_data/data/<service>/

# 3. Start it again and check the logs.
uv run homeserver.py prod up <service>
docker logs <service> --tail 20
```

Example (Vaultwarden, old data on a pendrive):

```bash
uv run homeserver.py prod down vaultwarden --no-backup
sudo rsync -aH --info=progress2 /run/media/$USER/<pendrive>/homeserver/service_data/data/vaultwarden/ ~/homeserver/service_data/data/vaultwarden/
uv run homeserver.py prod up vaultwarden
```

Gotchas:

- **A missing trailing `/` on the source nests the data one level too deep** (`data/vaultwarden/vaultwarden/data/...`) and the service keeps reading its empty copy. This happened on 2026-10-17. If you see it, rerun the `rsync` with both slashes, then delete the extra nested folder.
- **Don't register a new account or log in first.** The copy replaces the whole database, so anything created on the empty instance is lost.
- **Not a snapshot restore.** For data that exists as a snapshot in `<BACKUP_ROOT>/<service>/`, use `restore <service>` instead (see above). This is for a plain copy of the live folder.
- **Named volumes aren't in the folder.** Databases and other Docker named volumes (Postgres, Nextcloud's `html`/`config`) live under `/var/lib/docker`, not `service_data/data/`. For those use a snapshot or the archive.
- **Secondary data roots** (`UPLOAD_LOCATION`, `MEDIA_ROOT`, … for Immich, Jellyfin, Nextcloud) are separate folders. Copy them on their own, and point the service's `.env` at the new location if it moved.

## Fresh start of a service (`reset`)

```bash
uv run homeserver.py prod reset <service>      # type 'reset' to confirm
uv run homeserver.py prod restore <service>    # undo
```

`reset` snapshots the service (volumes, `<DATA_DIR>/data/<service>/`, and its own database on a shared server) and verifies the snapshot holds all of it. It then keeps that snapshot as `<BACKUP_ROOT>/<service>/reset-backup-<timestamp>/`, wipes exactly that service and starts it blank. Reset backups sit outside the normal snapshot retention: regular `down` snapshots can never push them out, and the newest `RESET_BACKUP_RETENTION` (root `.env`, default 5) are kept per service. `reset` prints the exact undo command: `restore <service> --snapshot reset-backup-<timestamp>`. Plain `restore <service>` uses the newest *regular* snapshot instead. If the snapshot is incomplete, it deletes nothing. A tier target (`reset office`) means only that tier. It's never auto-confirmed: without a terminal it needs `-y`.

For the full MIN/CORE procedure (reset each service, check the empty install, restore its data, with every command used), see [16 — MIN/CORE reset runbook](16-min-core-reset-runbook.md).

`up --fresh` is different: it only skips the auto-restore of an existing snapshot and deletes nothing. Don't fake a reset with `--fresh` plus deleting volumes by hand. For an app on [shared-postgres](services/shared-postgres.md) or [shared-mariadb](services/shared-mariadb.md), that leaves its old database behind, so the app wouldn't actually start fresh.

## Tests (`homeserver.py` and repo consistency)

```bash
uv sync            # once — installs pytest (dev dependency only; homeserver.py stays pure-stdlib)
uv run pytest      # ~20s (the Kubernetes sync test renders every service with `docker compose config`); never changes Docker
```

Once per clone, also run `git config core.hooksPath .githooks`: the pre-commit hook refuses a commit that changes Compose, `.env.example`, `services.json` or the Kubernetes overrides while `kubernetes/generated/` is stale (details in [17 — Docker to Kubernetes](17-docker-to-kubernetes.md)).

- **`tests/test_lifecycle.py`, `tests/test_shared_db.py`** run the real `homeserver.py` code (`main()`, `do_up`, `do_down`, backup/restore…) against `FakeBackend` (`tests/conftest.py`), an in-memory implementation of the `DockerBackend` interface. Any real `subprocess.run` fails the test, so the live stack can't be touched. They cover:
  - the tier cascades and `down` semantics;
  - bundles never stopping `requires` infra;
  - snapshot retention and auto-restore;
  - the shared-database reference counting, provisioning, dumps and restore.
- **`tests/test_backend_interface.py`** checks that both backends implement the whole interface, and that nothing calls docker outside them.
- **`tests/test_repo_invariants.py`** checks that `services.json`, the compose files, `.env.example`, the docs and the `CLAUDE.md` tier lists agree:
  - prod ports are loopback-only and mirrored on `10.8.0.1`;
  - every compose variable is in `.env.example`;
  - every service has a doc;
  - doc image tags aren't stale;
  - `shared_db` apps are wired consistently.

  Legitimate exceptions are listed in that file with a reason.

Run it after any change to `homeserver.py`, `services.json`, a compose file, a `.env.example` or a doc.

**One test per check, not per service (since 2026-10-04).** A check that applies to every service, container or shared-database app is one test. It runs over all of them with `each()` from `tests/conftest.py` and fails once, listing every offender. The assertions are the same as one test per service, so nothing is lost, and a failure shows the whole picture at once. This took the suite from 1110 tests in about 4 minutes to 132 in about 20 seconds. Each merged check was verified by injecting a fault (an unknown tier, a missing VPN port mirror, a removed healthcheck) and seeing it reported by name. Write new per-service checks the same way: a `_check(item)` with plain asserts, and a `test_…()` that calls `each(items, _check)`. When you add a `DockerBackend` method, `FakeBackend` must implement it too: it subclasses the ABC, so the suite errors out until it does.

