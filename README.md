# Homeserver

A self-hosted personal cloud on your own hardware, run with Docker Compose. It replaces Google Drive and Photos, Netflix, password managers, Slack and dozens more, with individual logins for the family. Over 60 services live in one repo, each in its own folder under `services/`, and one script manages all of them.

> Installing from scratch: **[INSTALL.md](INSTALL.md)** (every step is a `make` command; `make help` lists them all). The full guide, with the whole service list, is **[setup.md](setup.md)**. Every service has its own page under [`docs/services/`](docs/services/).

## Quick start

You need Docker (or Podman), git and [uv](https://docs.astral.sh/uv/).

```bash
git clone https://github.com/rajubhimani/homeserver.git && cd homeserver
uv sync                                   # once
cp .env.example .env && chmod 600 .env    # set DATA_DIR, MEDIA_DIR and BACKUP_ROOT

uv run homeserver.py env nginx-plain landing vaultwarden   # writes their settings, passwords generated
uv run homeserver.py prod up min          # the proxy and a page listing your apps: about 32 MB of memory
uv run homeserver.py prod up vaultwarden  # then one app at a time
```

Open `http://localhost`. No domain, account or internet connection is needed to use it (only to download the apps), and nothing is reachable from another device. `http://localhost/vaultwarden` or `http://localhost/passwords` opens Vaultwarden. To reach the server from anywhere later, see [Choose access](docs/03-access.md).

`homeserver.py` is the only entrypoint (Python standard library only). The `Makefile` wraps it in short single-purpose commands (`make up-core`, `make up s=nextcloud`, `make host-firewall`, `make models-pull`). Every start and stop command, and what each does automatically: [docs/15-starting-services.md](docs/15-starting-services.md). `make setup` asks five questions (who, how you reach it, where data lives, what you want it to do, real email or not), writes every `.env` with passwords generated and starts your stack: [docs/18-guided-setup.md](docs/18-guided-setup.md). Follow the numbered guides in [setup.md](setup.md#setup-path) for the first install: data drive, Docker network, Cloudflare Tunnel or Tailscale, reverse proxy.

## How it is organised

| Tier | Contents | Start with |
| --- | --- | --- |
| min | proxy and landing page (plus the Cloudflare tunnel and certificates with `ACCESS=internet`) | `up min` |
| core | Nextcloud, Immich, Jellyfin, Forgejo, Vaultwarden, Authentik, AdGuard Home, WireGuard and more | `up core` |
| monitoring | Beszel, Portainer, the docs site, ntfy, Uptime Kuma, Grafana/Prometheus/Loki, Dozzle | `up monitoring` |
| daily | notes, bookmarks, inventory, code-server, Syncthing and similar | `up daily` |
| browser | remote browsers behind one login | `up browser` |
| office | PDF tools, tasks, calendar, newsletters, RSS, project tools | `up office` |
| automation-ai | Airflow, Dagster, Temporal, Ollama, Open WebUI with a code sandbox, n8n | `up automation-ai` |
| extra | documents, chat, ERP, finance, and other opt-in apps | `up extra` |

Tiers add up: `up core` also starts `min`. `up all` starts everything, and `down` snapshots running services before stopping them. [`services.json`](services.json) is the source of truth for tiers, categories and the landing page.

- **Access:** setup asks who can open your apps: only this machine (the default), your home network, your own devices through a VPN, or the internet ([03](docs/03-access.md)).
- **Traffic (internet):** Cloudflare terminates TLS and reaches the server through an outbound tunnel, so no inbound port is opened. nginx routes by hostname to containers on the `homeserver` Docker network.
- **Data:** everything persistent lives where the root `.env` says, each set by you (nothing is guessed): `DATA_DIR` holds `data/` for config and state and `cache/` for re-creatable files, `MEDIA_DIR` the irreplaceable media, `BACKUP_ROOT` the snapshots. Databases use named Docker volumes.
- **Config:** all per-deployment settings live in each service's `.env`, with `.env.example` as the template. Nothing is hardcoded in compose files.
- **Versions:** every component runs its project's LTS line, or the newest supported release where none exists.

## Layout

```text
homeserver.py          the manager (up / down / restart / update / backup / restore / reset)
services.json          service registry: tiers, groups, landing-page cards
services/<name>/       compose.yml + compose.dev.yml + compose.prod.yml + .env(.example)
docs/                  numbered guides, plus docs/services/<name>.md for every service
tests/                 behaviour tests on a fake Docker backend, plus repo-consistency checks
kubernetes/            retired 2026-10-05, kept as a reference (see docs/17-docker-to-kubernetes.md)
```

## Tests

```bash
uv run pytest
```

Run them after any change to `homeserver.py`, `services.json`, compose files, `.env.example` or the docs. They check ports, env templates, docs coverage and tier lists against each other. Details: [docs/08-maintenance.md](docs/08-maintenance.md#tests-homeserverpy-and-repo-consistency).

## Docs

- [setup.md](setup.md): the guide and the full service list
- [Services reference](docs/11-services-reference.md): ports, proxy hosts, tiers
- [Adding a service](docs/10-new-services.md)
- [Maintenance and troubleshooting](docs/08-maintenance.md)
- [CLAUDE.md](CLAUDE.md): conventions for working in this repo with Claude Code
- A searchable copy of all of this runs as the `docs` service (Docsify) on your own server.
