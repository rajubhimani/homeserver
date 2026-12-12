# Beszel

[← Services Reference](../11-services-reference.md) | [Home](../../setup.md)

---

**Purpose:** Lightweight server monitoring — CPU, memory, disk, network, and Docker container stats with alerts.
**Port:** `8106` (host) → `8090` (container) | **Data:** `service_data/data/beszel/` | **Requires:** — | **Memory:** capped in compose.yml (added 2026-11-08): `beszel` 256M, `beszel-agent` 128M; measured idle ~42MB (hub + agent combined) 

## Setup

```bash
cp services/beszel/.env.example services/beszel/.env
uv run homeserver.py dev up beszel
```

Two containers start: `beszel` (hub, web UI + storage) and `beszel-agent` (monitors this Docker host). Until it has a token/key pair from the hub, the agent **waits** (since 2026-12-10; it used to crash-loop): its log says `waiting for BESZEL_AGENT_KEY`, it counts as healthy, and it starts monitoring once you pair it below and restart it. This is a **local choice**: upstream's own same-host compose ([beszel-docs](https://github.com/henrygd/beszel-docs/blob/main/en/guide/parts/hub-docker-instructions.md)) starts the agent with placeholder `KEY`/`TOKEN` and has you fill them in from **Add System**, then restart, and has no waiting mode. Pairing always needs that one step in the hub. Verified on 2026-12-11: fresh install with 0 agent restarts; then paired through the hub's API (`/api/beszel/info` key + universal token), the system showed **up** with live stats.

## Connecting an agent (the step that actually makes monitoring work)

Running `up beszel` alone gets you an empty hub — a system only shows up once its agent has a paired token/key. This is the concrete, one-time step per system; skipping it is why the bundled agent crash-loops on first start.

**This host (the bundled `beszel-agent` container, already in `compose.yml`):**

1. Browse to `http://<ip>:8106` — create the admin account on first launch.
2. Hub UI → **Add System** (top right) → give it a name/host, or use **Settings → Tokens** for a universal token → copy the token + public key it shows you.
3. Set them in `services/beszel/.env`:

   ```bash
   BESZEL_AGENT_TOKEN=<token from hub>
   BESZEL_AGENT_KEY=<public key from hub>
   ```

4. Restart: `uv run homeserver.py dev up beszel`

The system indicator in the hub UI turns green once the agent connects.

**Monitoring another machine (any server outside this Docker host):** Beszel's whole point is a single hub watching a fleet, so this is the normal way it gets used beyond just this host. Hub UI → **Add System** → fill in the new system's name/host, and the dialog hands you a ready-to-run install command plus a `docker-compose.yml` snippet, both pre-filled with that system's token/key — copy whichever fits the target machine and run it there, pointed at this hub's reachable address (LAN IP or `beszel.${DOMAIN}` if it's off-LAN and the tunnel route is set up). Once the agent's running on the remote machine, click **Add System** again in the hub to confirm — the new system appears in the table, green once connected, red if the agent can't reach the hub.

Per-OS install, confirmed against Beszel's current agent-installation docs (all pull the same underlying script, just per-platform packaging):

- **Ubuntu / Fedora (Linux, native):** `curl -sL https://get.beszel.dev -o /tmp/install-agent.sh && chmod +x /tmp/install-agent.sh && /tmp/install-agent.sh` (needs root; accepts `-k` key, `-t` token, `-url` hub-url flags so it can run fully unattended, or just answer its prompts) — installs a systemd service.
- **Mac (Homebrew):** `curl -sL https://get.beszel.dev/brew -o /tmp/install-agent.sh && chmod +x /tmp/install-agent.sh && /tmp/install-agent.sh` — config lands in `~/.config/beszel/beszel-agent.env`, logs in `~/.cache/beszel/beszel-agent.log`.
- **Windows (PowerShell):** `& iwr -useb https://get.beszel.dev -OutFile "$env:TEMP\install-agent.ps1"; & Powershell -ExecutionPolicy Bypass -File "$env:TEMP\install-agent.ps1"` — installs NSSM to run the agent as a Windows service; reconfigure later with `nssm edit beszel-agent`.
- **Android:** no native agent — Beszel monitors hosts (Linux/Mac/Windows/Docker), not individual phones; not applicable here.
- **Any Docker host (alternative to the native installers above):** paste the hub's generated `docker-compose.yml` snippet and `docker compose up -d` it — same mechanism this repo's own bundled `beszel-agent` container uses.

## Using it day to day

Everything happens in the hub web UI (`http://<ip>:8106`), confirmed against Beszel's own current README/site.

- **Dashboard (home page):** every connected system as a grid of cards with live CPU/memory/disk/network at a glance — the place to spot which system is under load right now across the whole fleet.
- **System page:** click into any system for its historical charts — CPU, memory (incl. swap/ZFS ARC), disk usage and I/O per partition, network, load average, temperature/fan sensors, and (since this stack's agent also reads the Docker socket) per-container CPU/memory/network history.
- **Alerts:** configurable per system for CPU, memory, disk, bandwidth, temperature, fan speed, load average, and status (system unreachable) — threshold-based, so setting e.g. "CPU > 90%" notifies once a system crosses it.
- **Notification Settings (separate settings page):** where alert triggers actually get delivered — email, webhook, and a range of third-party integrations. Configure this once; alerts set on individual systems route through whatever's enabled here.
- **Multi-user:** each user manages their own systems by default; an admin can share a system with other users if more than one person needs to see the same fleet.

## Network monitors (0.20.0+)

Pinned image: `henrygd/beszel:0.21.2` / `henrygd/beszel-agent:0.21.2-alpine` (0.21.2 patch taken 2026-11-19; updated 2026-10-03 from 0.20.0; 0.21.0 adds pending package updates, TLS-expiry checks on HTTPS monitors and many disk-I/O and reconnect fixes) — hub and agent should be bumped together. 0.20.0 added **Network Monitors** ("Response time monitoring from agents"): an agent periodically probes a target and reports response time + packet loss to the hub (live, plus 1h avg/min/max rollups). The hub hides the feature for agents older than 0.20.0.

**The page is empty after upgrading — that's expected, not a bug.** Nothing is auto-discovered; each monitor is added by hand: Network Monitors page (or the command palette, `Ctrl+K`) → add → pick the **system** (which agent runs the probe), **protocol** (ICMP ping / TCP / HTTP(S) / DNS), **target** (+ port for TCP), and **interval**.

### Bulk setup (`setup-monitors.py`)

`services/beszel/setup-monitors.py` creates a sensible starting set in one go, all probed from this host's bundled agent every 60s:

- **ICMP** `1.1.1.1` (WAN reachability) and the LAN gateway (read from the host's default route).
- **DNS** a lookup of `${DOMAIN}` via the host's resolver.
- **HTTP** `https://${DOMAIN}`, `nextcloud.`, `immich.`, `vaultwarden.` — exercises the full Cloudflare tunnel → nginx path.
- **TCP** `localhost:8081` / `2283` / `8200` (the same three services' published ports) — direct, bypassing the proxy; works because the agent uses `network_mode: host`.

```bash
uv run services/beszel/setup-monitors.py                 # or: python3 services/beszel/setup-monitors.py
uv run services/beszel/setup-monitors.py --system Server --interval 30
```

Stdlib-only (PEP 723 header with no deps). Reads `DOMAIN` from the root `.env`, prompts for your Beszel login (not stored anywhere), auto-picks the system if the hub has only one (else pass `--system <name>`), and is safe to re-run — a monitor with the same protocol/target/port on that system is skipped. Edit `HTTP_SERVICES` at the top of the script to change which services get HTTP+TCP probes.

It deliberately goes through the hub's REST API (`/api/collections/network_monitors/records`), not a direct write to `data.db`: the hub's `OnRecordCreate`/`OnRecordAfterCreateSuccess` hooks on `network_monitors` are what push the new monitor config to the agent, and a raw SQLite insert would bypass them.

ICMP needs no extra config here: the agent runs as root with Docker's default `CAP_NET_RAW` (raw ICMP socket), and this host's `net.ipv4.ping_group_range` also permits the unprivileged-datagram fallback. This overlaps with uptime-kuma — uptime-kuma stays the alerting source; beszel's monitors are for response-time history as seen from each agent.

## S.M.A.R.T. disk health

The system page's S.M.A.R.T. panel ("Click on a device to view more information") shows per-disk health, temperature, power-on hours and the raw attribute table. It needs three things on `beszel-agent`, all set in `compose.yml`:

- **The `:alpine` image variant** (`henrygd/beszel-agent:0.21.2-alpine`). The bare image is scratch-based with no `smartctl`, so the panel stays empty without any error. Keep the `-alpine` suffix when bumping versions.
- **`devices:`**: each disk is passed through by its stable `/dev/disk/by-id/...` path and mapped onto an `sdX` name inside the container, so a reboot reordering `sdX` on the host can't mix up which drive is which. Pass the whole disk, never a partition (`sda`, not `sda1`). The disk comes from `BESZEL_SMART_DISK` in `.env` (empty = `/dev/null`, no S.M.A.R.T. data); for more disks add `- /dev/disk/by-id/<id>:/dev/sdb` lines under `devices:`. USB drives are deliberately left out (see below). Find IDs for a new disk with `ls -l /dev/disk/by-id/`.
- **`cap_add: SYS_RAWIO`** for SATA. An NVMe drive would also need `SYS_ADMIN`, and should be mapped as `/dev/nvme0n1:/dev/nvme0` (controller path in the container, namespace device on the host).

Gotchas:

- **A by-id name containing `:` can't be used.** Compose splits device entries on `:`, so USB-style names like `usb-WD_My_Passport_...-0:0` break the entry. Use the same drive's `ata-...` or `wwn-...` link instead.
- **Only internal disks are mapped, on purpose.** If a mapped source device is missing, Docker refuses to create the container, so a removable USB drive would stop the whole agent (CPU, memory, network, container stats included) every time it's unplugged. The USB My Passport was tested (its bridge does pass S.M.A.R.T. through, via `-d sat`) and then removed for this reason. Check it by hand when needed with `sudo smartctl -a -d sat /dev/sdX`.
- **Data refreshes every `SMART_INTERVAL` (`1h`)**, so it can take up to an hour after startup to appear.
- **Rootless Podman can't do this.** It can't grant the device access or capability. It works with `RUNTIME=docker` (this host) or rootful Podman.

## Health endpoint

Both containers' healthchecks were confirmed live on this host:

- **Hub** (`beszel` container): `/beszel health --url http://localhost:8090` — the hub binary's own subcommand, not a raw HTTP probe. It calls the hub's `/api/health` endpoint internally; confirmed directly too — `curl http://localhost:8106/api/health` returns `{"message":"API is healthy.","code":200,"data":{}}`.
- **Agent** (`beszel-agent` container): `/agent health` — the agent binary's own subcommand (checks it's listening on its configured socket/port), prints `ok` on success. No HTTP endpoint of its own to curl — it only exists to serve the hub over the shared socket.

## Additional env knobs available but not previously exposed

The image supports more configuration than this stack previously wired up. Added to `compose.yml` at their defaults (no behavior change) since this repo threads beszel's config through plain env vars, not a mounted YAML file like some other services:

- **Hub — `HEARTBEAT_URL`:** if set, the hub pings this URL on an interval (see also `HEARTBEAT_INTERVAL`/`HEARTBEAT_METHOD`, image defaults, not added here) — a natural fit for this stack's own uptime-kuma Push monitor type, letting uptime-kuma alert if the hub itself goes dark. Blank/unset (current state) disables it entirely.
- **Agent — `FILESYSTEM`:** overrides which device the agent reports as "root" for disk usage/IO; blank auto-detects (picks the device with the most reads), which is normally fine but can pick the wrong device on unusual disk layouts.
- **Agent — `EXTRA_FILESYSTEMS`:** comma-separated extra mountpoints/devices to track alongside root — useful if this host has additional data disks worth graphing separately. Blank tracks root only.
- **Agent — `EXCLUDE_CONTAINERS`:** comma-separated name/ID patterns to hide from per-container stats — useful to cut noise from containers you don't care to chart. Blank reports every container.

Other hub knobs exist (`DISABLE_PASSWORD_AUTH`, `USER_CREATION` for OIDC, `MFA_OTP`, `TRUSTED_AUTH_HEADER`, `CSP`) but weren't added — they only matter if OAuth/SSO or a reverse-proxy auth header gets wired up for beszel specifically, which this stack doesn't currently do (beszel has its own login, separate from Authentik).

## Architecture notes

`beszel-agent` runs with `network_mode: host` instead of joining the `homeserver` bridge network — it's the only service that does. This is required for it to report real host-level network throughput; on the bridge network it would only see its own virtual interface. It talks to the hub over a shared local Unix socket (`${DATA_ROOT}/socket`), not the Docker network, so it has no need to resolve other containers by name.

Because of the host-network mode, the agent's `HUB_URL` (in `.env` since 2026-10-04, previously hardcoded in `compose.yml`) must point at the hub's **published host port** (`http://localhost:8106`), not its container port (`8090`); update it if the hub's port mapping ever changes. On Kubernetes the agent reaches the hub's Service instead (`http://beszel:8090`, set by `kubernetes/overrides/beszel.yaml`).

`TOKEN`/`KEY` are blank on first start — the agent refuses to run without them and crash-loops (`Failed to load public keys: no key provided`) until paired as above. The crash-loop is expected/harmless (`restart: unless-stopped`), not a bug.

It also reports per-container Docker stats via the mounted `${DOCKER_SOCKET}` (read-only).

## Real client IPs

Beszel is built on PocketBase, which records the client IP in its request logs and uses it for rate limits. PocketBase reads a forwarded header only when *Settings → Application → User IP proxy headers* names one (stored in the database; Beszel has no environment variable for it, and `TRUSTED_PROXY_IPS` belongs to a different feature). Set it to `X-Real-IP` in the PocketBase admin panel (`/_/`), leaving *use leftmost IP* off. The edge and nginx-plain both set that header from Cloudflare's `CF-Connecting-IP`, so it's correct and can't be faked through the tunnel. Until then Beszel logs the proxy's address (seen on Kubernetes: `10.244.0.126`).

## Troubleshooting

**`update beszel` fails with `Conflict. The container name "/beszel" is already in use`:** an earlier interrupted recreate left a stray container named `<hash>_beszel` in `Created` state (never started) carrying the same compose labels, so Compose picks the wrong one to rename. Find it with `docker ps -a --filter name=beszel`, confirm it's `Created` (not the real, previously-running `beszel`), `docker rm` it, then re-run the update. Hit on 2026-09-25 during the 0.19.0 → 0.20.0 bump.


## Fresh-install verification (2026-10-03)

Reset to an empty install, came up healthy, then restored from its `reset-backup-*` snapshot and came up healthy again: the agent reconnected to the restored hub (its key was accepted). Procedure: [16 — MIN/CORE reset runbook](../16-min-core-reset-runbook.md).

---

[← Services Reference](../11-services-reference.md) | [Home](../../setup.md)

## On Kubernetes: "fingerprint mismatch" after the move

The hub stores one fingerprint per token record: it sets it on an agent's first connection and refuses any later agent whose fingerprint differs (`internal/hub/agent_connect.go`: "fingerprint mismatch"). The agent on Kubernetes runs on the kind node, a different machine identity from the Docker host's, so the imported hub rejects it and the system shows as down (agent log: `WebSocket connected ... reason=fingerprint mismatch`). Fix, in the hub UI: **Settings -> Tokens & Fingerprints**, open the row's menu on the system, **Delete fingerprint**. The agent reconnects within seconds and the hub records its new fingerprint. (Beszel's docs don't cover this; the page and the reset are in its source, `tokens-fingerprints.tsx`.) The agent now reports the kind node, not the physical host's CPU, memory and disks.
