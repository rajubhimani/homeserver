# Portainer CE

[← Services Reference](../11-services-reference.md) | [Home](../../setup.md)

---

**Purpose:** Docker container management UI.
**Port:** `9000` (HTTP) or `9445` (HTTPS, host-mapped off the image's default `9443` — that port is claimed locally by the `kind` k8s-pilot cluster's ingress) | **Data:** `service_data/data/portainer/` | **Requires:** — | **Memory:** capped in compose.yml (added 2026-11-08): `portainer` 512M; measured idle ~38MB 
**Pinned version:** `portainer/portainer-ce:2.45.5` (LTS patch, 2026-12-10; 2.45.4 matched the `lts` tag's digest on 2026-11-19). Portainer runs two tracks: LTS (`2.39.x`, `2.45.x`) and short-term STS releases (`2.44.0`). Stay on the LTS line, and take patch bumps within it — `2.45.0` → `2.45.1` on 2026-09-28, then `2.45.2` on 2026-10-17 was CVE fixes plus SSRF hardening, with no removed features. `2.45.3` and `2.45.4` followed as patches (2.45.4 taken 2026-11-19).

## Setup

```bash
cp services/portainer/.env.example services/portainer/.env
uv run homeserver.py dev up portainer
```

## First login

Create the admin account on first visit — the setup prompt times out after a few minutes, so don't leave it sitting.

This container already manages **this** host out of the box — it mounts `${DOCKER_SOCKET}` directly, so the `local` environment is there with nothing further to connect.

## Connecting another Docker host

Only needed if you want this same Portainer to manage a *second* machine's containers — this stack's own services (all on this one host) need nothing here. Confirmed against Portainer CE's own current docs.

1. On the target machine, run the agent Portainer gives you (**Environments** → **Add environment** → **Docker Standalone** → **Start Wizard** → **More options** → **Agent**) — it shows the exact `docker run` command for that OS, publishing the Portainer Agent on port `9001` and mounting that host's Docker socket (plus `/:/host` for host-level features).
2. Back in this Portainer, finish the wizard: give the environment a **Name**, and for **Environment URL** enter the remote host's DNS name/IP plus `:9001` (the agent's default port).
3. Click **Connect**. The new environment then shows up in the environment switcher, with its own Containers/Images/Volumes/Stacks views, independent of this host's.

## Using it day to day

Everything happens in the Portainer web UI, confirmed against Portainer CE's own current docs.

- **Containers** (left nav): the main list of every container on this host — including ones started outside Portainer entirely, like this whole stack via `homeserver.py`. Start/stop/restart, view logs, open a console/exec session, and check per-container CPU/memory stats, all without dropping to the CLI.
- **Images:** shows whether each running container's image is up to date against its registry (green check / orange cross / grey dash) — pull a newer image or remove an unused one from here.
- **Volumes:** browse and remove Docker volumes directly — useful for spotting orphaned volumes left behind by a container that was torn down manually instead of through `homeserver.py down`.
- **Stacks:** Portainer's own compose-deployment feature (web editor, file upload, or a Git repo). This repo's services aren't managed as Portainer stacks — `homeserver.py` is the entrypoint for those — but Stacks is there for one-off compose experiments independent of this repo's tooling.
- In short: the fastest way to answer "what's actually running and how much RAM is it using right now" without `docker ps`/`docker stats` on the host itself.


## Fresh-install verification (2026-10-03)

Reset to an empty install, came up healthy, then restored from its `reset-backup-*` snapshot and came up healthy again: data restored (no healthcheck by design). Procedure: [16 — MIN/CORE reset runbook](../16-min-core-reset-runbook.md).

---

[← Services Reference](../11-services-reference.md) | [Home](../../setup.md)
