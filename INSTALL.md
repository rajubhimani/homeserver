# Installation guide

From a bare machine to a running stack, in order. Each step uses a `make` command. Every target is a thin wrapper around `homeserver.py` or a script in `docker/`; run `make help` for the full list. The detailed background for each step lives in the numbered guides under [`docs/`](docs/), linked at each step.

> **Windows / macOS:** `make` and the host fixes are Linux-only. On Windows use WSL2 (see [docker/README.md](docker/README.md)) or call `uv run homeserver.py ...` directly; the `make` targets print the exact command they run (`make -n <target>`).

---

## 0. What you need

| | |
| --- | --- |
| Machine | Any x86-64 box, 8 GB+ RAM (4 GB runs only `min` + a few apps) |
| OS | Fedora (this host) or Ubuntu/Debian LTS. Both are covered below |
| Disks | One for the OS + Docker (SSD), one for data (`service_data/`), optionally one for media |
| Network | Nothing for use on the machine itself. A domain on Cloudflare for public HTTPS, or Tailscale for private access from other devices |
| Tools | `git`, `make`, Docker Engine + compose plugin, [uv](https://docs.astral.sh/uv/) |

```bash
sudo dnf install -y git make      # Fedora
sudo apt install -y git make      # Ubuntu / Debian
```

## 1. Docker and uv

```bash
git clone https://github.com/rajubhimani/homeserver.git && cd homeserver
make tools-docker     # Docker Engine + compose from get.docker.com, adds you to the docker group
make tools-uv         # uv, which runs homeserver.py with the pinned Python version
# log out and back in (or: newgrp docker), then:
make prereqs          # ✔ docker, compose, daemon reachable, git, uv
```

Details: [02 — Docker + shared network](docs/02-docker-network.md). Podman can be used instead: pick it in `make setup` ([what differs, and what has been checked](docs/18-guided-setup.md#docker-or-podman)), or set `RUNTIME=podman` and `DOCKER_SOCKET` in `.env` (step 3).

## 2. Data drive

Optional: on a single disk, skip this step. Otherwise format and mount the drive(s) and add them to `/etc/fstab`, as in [01 — Prepare data drive](docs/01-data-drive.md). Note the folders you want the data and the media in; step 3 asks for them.

## 3. Repo setup

> **The short way:** `make setup` asks a few questions, writes every setting and starts your apps. With a backup drive from another computer, it brings everything back instead ([guided setup](docs/18-guided-setup.md)). The steps below are the same by hand.

```bash
make install
```

Runs `uv sync`, creates `.env` from `.env.example` (mode 600), switches git to the repo's hooks (`.githooks`), and creates the `homeserver` Docker network with `HOMESERVER_SUBNET`. Then edit `.env`:

| Key | Set to |
| --- | --- |
| `ACCESS` | `local` (the example's value): only this machine, `http://<app>.localhost`, no domain needed. `home`: also your home network. `private`: also your own devices through a VPN. `internet`: `https://<app>.<DOMAIN>` through the tunnel. **Missing counts as `internet`**, so a server set up before this setting keeps working ([03](docs/03-access.md)) |
| `DOMAIN` | for every `ACCESS` but `local`: your domain, e.g. `home.mydomain.net`, or `local` with `ACCESS=home` for `http://<app>.local`. The example's `yourdomain.com` then stops every start. Ignored with `local` |
| `PROXY_PORT` | the proxy's http port. Empty: 80 for addresses without https, otherwise 8180 |
| `HOME_NETWORK`, `HTTPS_PORT` | `on` also lets the home network in with `private` or `internet`. The https port for home and VPN devices, 443 when empty |
| `HOMESERVER_ENV` | `dev` (ports on every interface) or `prod` (127.0.0.1 + 10.8.0.1 only). The default for every `make` target; override per command with `ENV=prod` |
| `DATA_DIR` / `MEDIA_DIR` / `BACKUP_ROOT` | **required**, nothing is guessed: where every service's data, the media and the snapshots go, e.g. `~/service_data`, `~/service_data/media`, `~/service_data/backup` on one disk, or `/mnt/data/homeserver`, `/mnt/media`, `/mnt/backup` with more drives. A command that needs an empty one stops and names it. `uv run homeserver.py paths` shows the result, and `make host-setup` finds the drives they're on. Note `BACKUP_ROOT` down outside this machine: if `.env` is lost, `restore-host-config --from <BACKUP_ROOT>` brings it back |
| `HOMESERVER_USERS` | how many people use it (scales memory limits) |
| `WG_TUNNEL` | `on` for the 24/7 server with WireGuard, `off` for a laptop |
| `RUNTIME`, `DOCKER_SOCKET` | Docker (default) or Podman |
| `BACKUP_RETENTION` | snapshots kept per service |

> **Use `prod` once the host has a public IPv6 address.** In `dev` every published port is reachable on that address. That is how this host was exposed on 2026-09-04 ([09 — Firewall](docs/09-firewall.md)). `make firewall-exposure` lists what is published beyond loopback.

## 4. Host setup: every fix this stack has needed

Each item fixes a problem that actually took this host down or exposed it. All of them were lost once in a reinstall, so they live in [`docker/host-boot-safety.sh`](docker/host-boot-safety.sh) and are applied with `make`, one target per fix. Apply only the ones you want: each target asks for your sudo password and is idempotent.

```bash
make host-check       # which fixes are applied (read-only, no sudo); prints the target for each missing one
make host-setup       # go through all of them: yes/no for each (YES=1: all, no questions)
make host-firewall    # ...or one at a time
```

| Target | Fixes | Skip it when |
| --- | --- | --- |
| `host-inotify` | `too many open files` / containers crash-looping with many containers up: inotify instances 128 → **1024**, watches → 524288 | never |
| `host-firewall` | default-deny inbound on whichever firewall the host runs (`HOST_FIREWALL=auto`: firewalld, else ufw, else nftables): only SSH (`HOST_FIREWALL_ALLOW`, default `22/tcp`) and WireGuard (51820/udp) stay open, Docker bridges still reach the host, and any `1025-65535` allow is removed. **Also applies `host-docker-forward`**, so VMs and VPN clients keep internet access (Docker's `FORWARD` DROP is what cuts them off, not the inbound lockdown). Details per firewall: [09](docs/09-firewall.md#default-deny-inbound-make-host-firewall) | a machine you only reach from its own keyboard and never expose |
| `host-wg0-zone` | VPN clients get nothing from `10.8.0.1:<port>`: `wg0` is let through the firewall (firewalld `trusted` zone, `ufw allow in on wg0`, or an nftables accept) | `WG_TUNNEL=off` |
| `host-browser-lan-block` | remote-browser containers could reach your LAN and router. Run it after the stack has started once (it needs the `homeserver` network) | you don't run the Browser Hub |
| `host-docker-forward` | (included in `host-firewall`) VMs have no internet once Docker starts (Docker's `FORWARD` DROP): re-allows libvirt/virt-manager/GNOME Boxes, VirtualBox, VMware, LXD, Incus and wg-easy clients (`HOST_FORWARD_IFACES`), while keeping them out of unpublished container ports | no VMs, no VPN |
| `host-mounts` | containers wrote to the empty folder under an unmounted data drive at boot: Docker waits for the drives `DATA_DIR`/`MEDIA_DIR` are on | single disk |
| `host-mount-watch` | ntfy alert every 5 min while a data drive is unmounted or read-only | single disk |
| `host-nonlocal-bind` | prod ports on `10.8.0.1` fail ("cannot assign requested address") before wg-easy is up | `WG_TUNNEL=off` |
| `host-wireguard` | wg-easy: `can't initialize iptables table 'nat'`: NAT modules + IPv6 forwarding | `WG_TUNNEL=off` |
| `host-dns` | router/ISP DNS timeouts took the tunnel down: adds 1.1.1.1 and 9.9.9.9 | you trust your resolver |
| `host-no-sleep` | the desktop suspended itself, every site answered 530 for hours | laptop you carry around |
| `host-sata-power` | SSD dropped off the SATA bus and froze the host (link power saving) | no SATA disks |
| `host-nightly-backup` | 03:00 snapshot of every running service onto the data drive | you back up another way |
| `host-selinux` | VMs can't open ISOs on the NTFS media drive | no SELinux / no VMs |

Every fix can be undone exactly; see [Going back](#11-going-back). Background for each: [08 — Maintenance, "Boot safety"](docs/08-maintenance.md#boot-safety).

### Optional: cap Docker's total resources

```bash
make docker-limits-check     # creates docker/.env on first run: set cores, memory, disk
make docker-limits-apply     # restarts Docker
```

See [docker/README.md](docker/README.md).

## 5. Firewall commands

| Command | Does |
| --- | --- |
| `make firewall-status` | which firewall is used and its inbound rules |
| `make firewall-exposure` | container ports bound beyond 127.0.0.1, and the host's public IPv6 addresses |
| `make firewall-open PORT=51820/udp` | open one port inbound (firewalld, ufw or nftables) |
| `make firewall-close PORT=3389/tcp` | close it again |
| `make firewall-allow-lan LAN=192.168.1.0/24` | trust your LAN for direct access without the VPN ([09](docs/09-firewall.md#optional-restoring-lan-direct-access-skipping-the-vpn-entirely)) |

## 6. Access: Cloudflare Tunnel or Tailscale

Skip this with `ACCESS=local` or `home`. To reach the server from anywhere, pick one: [03 — Choose access method](docs/03-access.md), then [03a Cloudflare](docs/03a-cloudflare.md) (public HTTPS, no inbound port) or [03b Tailscale](docs/03b-tailscale.md). The reverse proxy is in [04](docs/04-nginx.md).

## 7. Service configuration

Every service reads its settings and secrets from `services/<name>/.env`. The quickest way is `make setup`: five questions, then every `.env` your apps need is written and they start ([18 — Guided setup](docs/18-guided-setup.md)). Steps 7 and 8 are the same thing by hand.

```bash
make env s="nginx-plain landing"   # write each .env, passwords generated (ACCESS=internet: also cloudflared acme)
make env-check            # which services still have no .env
```

`make env` generates every password and key and fills in your `DOMAIN`. It leaves empty only the values you must give yourself (a tunnel token, a LAN address) or that an app makes once it runs, and names each one. It never changes a value already in a `.env`. Its `docs/services/<name>.md` explains every key. `make env-all` writes all of them at once. `make check-config` lists every key still to set (`s=<name>` for one service), without starting anything.

## 8. First start

```bash
make up-min               # proxy and landing page (ACCESS=internet: also the tunnel and certificates)
make status               # ● running / ○ stopped, tier by tier
make up-core              # Nextcloud, Immich, Vaultwarden, Authentik, ...
make up-daily             # opt-in tiers: daily, browser, office, automation-ai, extra
make up s=open-webui      # or single services / groups: make up g=notes
make logs s=nextcloud
```

Tiers add up: `up-core` also starts `min`, and `down-core` stops only core. Tier commands show the service list and ask first; add `ARGS=--yes` to skip that. Per-service first-login steps are in each `docs/services/<name>.md`.

Then:

- `make host-browser-lan-block` if you skipped it in step 4 because the network didn't exist yet.
- `make up s=ollama` and `make models-pull` to download the models in `OLLAMA_PULL_MODELS` (`services/ollama/.env`), or `make models-pull m="qwen3:14b"`.
- `make doctor` checks tools, network, `.env` files and host fixes in one go.

## 9. Day to day

| Task | Command |
| --- | --- |
| Start / stop / restart | `make up s=x`, `make down s=x`, `make restart s=x` (`g=<group>`, `-<tier>` targets) |
| Stop without a snapshot | `make down s=x ARGS=--no-backup` |
| Update images | `make update-running` or `make update s=x` |
| Snapshot / restore | `make backup s=x`, `make snapshots s=x`, `make restore s=x [SNAP=<ts>]` |
| Everything on another disk, photos included | `make backups-setup` once, then `make backups-save`; `make backups` shows what is saved ([Backup drive](docs/08-maintenance.md#backup-drive)) |
| Undo an update | `make rollback s=x` (config + data), see [Going back](#11-going-back) |
| Wipe a service to fresh | `make reset s=x` (keeps a verified snapshot first) |
| Free disk space | `make gc`, `make orphaned-volumes` |
| Container unreachable while "healthy" | `make fix-network` |
| Off-machine copy | `make archive DEST=/run/media/<you>/<disk>/homeserver-backup` |
| Where data, media and backups go | `make paths` (from `DATA_DIR`/`MEDIA_DIR`/`BACKUP_ROOT` in `.env`) |
| Database dump / new Postgres image | `make dump s=x`, `make migrate s=x [ARGS="--image <tag>"]` |
| Ollama models | `make models-list`, `models-pull`, `models-rm m=x`, `models-rm-all`, `models-update` |
| Tests | `make check` (lint + env layout + tests) |

All actions and flags: [15 — Starting & stopping services](docs/15-starting-services.md).

## 10. When something breaks

| Symptom | Fix |
| --- | --- |
| `too many open files`, `failed to create inotify fd`, containers crash-loop when many are up | `make host-inotify` |
| VPN client connects but services on `10.8.0.1` time out | `make host-wg0-zone` |
| `cannot assign requested address` for `10.8.0.1` after a reboot | `make host-nonlocal-bind`, then `make fix-network` |
| `could not translate host name "<x>-db"` / container healthy but unreachable | `make fix-network` |
| VM has a DHCP lease but no internet | `make host-docker-forward` |
| All sites return 530 after the machine was idle | `make host-no-sleep`, restart cloudflared |
| Tunnel logs `lookup ... i/o timeout` | `make host-dns` |
| Host freezes, `hard resetting link` in the journal | `make host-sata-power` |
| Services lost data after a reboot / wrote to the OS disk | `make host-mounts`, see [08](docs/08-maintenance.md#boot-safety) |
| Something published to the internet that shouldn't be | `make firewall-exposure`, `make host-firewall`, switch to `HOMESERVER_ENV=prod` |

More: [08 — Maintenance](docs/08-maintenance.md) (troubleshooting, common gotchas). Moving to a new machine: `make archive`, then [restoring from an archive](docs/08-maintenance.md#restoring-from-an-archive-new-machine-or-a-rebuilt-disk).

## 11. Going back

Everything above can be undone, and every undo puts back what was there before, not a generic default.

### Host fixes

The first time a fix changes anything, the script saves what it is about to change under `/var/lib/homeserver-host/original/<item>/`: the files it writes (or the fact that they didn't exist), the firewall's rule files it edits (firewalld zones, ufw's rule files, or its own nftables files), and the values it changes (sysctl settings, the SELinux boolean, which sleep targets were masked, the tuned profile, SATA link policies). Re-running a fix never overwrites that copy.

| Command | Does |
| --- | --- |
| `make host-saved` | which fixes have a saved original (no sudo) |
| `make host-revert-<item>` | put one fix back as it was, e.g. `make host-revert-dns` |
| `make host-revert` | go through every applied fix, yes/no for each (default no) |
| `make host-revert YES=1` | revert all of them, no questions |

- A fix applied before this existed has no saved original; reverting it removes what the script installed and says so.
- Reverting `firewall` restores the firewall's rules exactly as they were, which can re-open `1025-65535` to the internet; the script warns before doing it.
- `make host-setup` asks the same way: one yes/no per fix with its current state (already-applied fixes default to no). `YES=1` applies all without asking; without a terminal and without `YES=1` it refuses.

### Service updates

`make update`, `make update-<tier>` and `make update-running` take a snapshot of the service before pulling (`NO_SNAPSHOT=1` skips it). To undo an update:

```bash
make rollback s=zulip                     # config from git HEAD + data from the newest snapshot
make rollback s=zulip SNAP=20261129-211717 REF=HEAD~1    # a specific snapshot / commit
make rollback-config s=zulip              # only the config, data untouched
```

`rollback` shows what changes first and asks. The config part (`scripts/rollback_pins.py`) restores the service's tracked files from git and sets each changed version key in the real `.env` back to that commit's value. A value you changed by hand is reported and left alone. The data part is `homeserver.py restore`, which snapshots the current state before overwriting it, so a rollback can itself be rolled forward. List snapshots with `make snapshots s=<svc>`.

Uncommitted changes count against `HEAD`. Once an update is committed, roll back to the commit before it with `REF=HEAD~1` (or any commit or tag).
