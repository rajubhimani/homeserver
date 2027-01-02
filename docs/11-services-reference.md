# 11 — Services Reference

[← New Services](10-new-services.md) | [Home](../setup.md) | [Kubernetes Pilot (experimental) →](12-kubernetes-pilot.md)

---

Quick reference for all services — ports and proxy config. For setup steps, credentials, architecture, and troubleshooting per service, see [docs/services/](services/) — linked per-service below and from [10 — New Services](10-new-services.md). For which services have real per-person accounts vs. a single shared password vs. no login at all, see [13 — Auth Posture](13-auth-posture.md). For services that overlap in function (multiple chat apps, wikis, project trackers, etc.), memory cost side by side, and which is behind on updates, see [14 — Service Comparison](14-service-comparison.md).

---

## Service Tiers

Services are grouped into additive tiers, plus a manual-only group. Each tier builds on the previous.

| Tier | Command | Services |
| --- | --- | --- |
| `min` | `uv run homeserver.py dev up min` | nginx-plain, landing; plus what `ACCESS` needs: cloudflared, acme or local-names ([03](03-access.md)) |
| `core` | `uv run homeserver.py dev up core` | min + adguard-home, authentik, vaultwarden, firefly, immich, clamav, nextcloud, onlyoffice, whiteboard, jellyfin, forgejo, wg-easy, guacamole, it-tools, mailpit |
| `monitoring` | `uv run homeserver.py dev up monitoring` | min + core + beszel, portainer, docs, ntfy, uptime-kuma, observability, dozzle — **opt-in, never implied by `up core`** |
| `daily` | `uv run homeserver.py dev up daily` | min + core + monitoring + every daily service below — **opt-in, never implied by `up core`**; turned on/off explicitly |
| `browser` | `uv run homeserver.py dev up browser` | min + core + monitoring + daily + the Browser Hub's 10 browsers — **opt-in, never implied by `up daily`** |
| `office` | `uv run homeserver.py dev up office` | min + core + monitoring + daily + browser + every office service below — **opt-in, never implied by `up browser`** |
| `automation-ai` | `uv run homeserver.py dev up automation-ai` | min + core + monitoring + daily + browser + office + every automation/AI service below — **opt-in, never implied by `up office`** |
| `extra` | `uv run homeserver.py dev up extra` | min + core + monitoring + daily + browser + office + automation-ai + every extra service below — **opt-in, never implied by `up automation-ai`** |
| `all` | `uv run homeserver.py dev up all` | core + monitoring + daily + browser + office + automation-ai + every extra service (manual-only services excluded) |

**`up core`/`up monitoring`/`up daily`/`up office`/`up automation-ai`/`up extra` bootstrap, they don't
restart**: each checks which of its lower tier(s) are already running and
only starts what's missing — an already-running lower tier is left
untouched, not force-recreated.

**`down` is tier-scoped, not cascading**: `down core` stops only core (`min`
stays up), `down monitoring` stops only monitoring (`min`/`core` stay up), `down daily` stops only daily (`min`/`core`/`monitoring` stay up), `down
office` stops only office (`min`/`core`/`daily` stay up), `down
automation-ai` stops only automation-ai (`min`/`core`/`daily`/`office` stay
up); `down extra` stops only extra. Every `down` command stops every optional Compose-profile container for
the selected service(s), too (such as GitLab's CI runner). `down all` is the
one command that stops the entire stack, in reverse order — no list to
maintain.

**Monitoring services** (alerting, uptime, metrics and logs — started with `up monitoring`/`up all` or individually):
ntfy, uptime-kuma, observability, dozzle.

**Daily services** (regular-use apps that aren't core infra — started with `up daily`/`up all` or individually):
coolify, code-server, excalidraw, karakeep, homebox, silverbullet, syncthing, trilium,
wallabag.

**Office services** (firm/business apps — started with `up office`/`up all` or individually):
stirling-pdf-lite, stirling-pdf, vikunja, appflowy, plane, calcom, listmonk, miniflux.

**Automation & AI services** (workflow/automation/AI apps — started with `up automation-ai`/`up all` or individually):
airflow, dagster, temporal, ollama, open-webui, n8n, plausible.

**Browser services** (the Browser Hub's remote browsers — started with `up browser`/`up all` or individually; `group:browser` acts on just these without the lower-tier cascade):
brave, chromium, firefox, mullvad-browser, librewolf, zen, helium, chrome, edge,
vivaldi, browser (the hub's virtual card).

**Extra services** (started with `up extra`/`up all` or individually):
dockge,
paperless, bookstack, audiobookshelf, mealie,
supabase, nocodb, outline, penpot, valkey, kafka,
documenso, invoiceshelf, erpnext, ghostfolio, openproject, mattermost,
rocketchat, zulip, mail-archiver, bichon, orangehrm.

**Manual-only services** (never started by any tier — start individually with `up <service>`):
gitlab (redundant with forgejo at far higher memory cost), backrest (needs a backup drive first: `make backups-setup`).

---

## Port Reference

| Service | Container | Dev port | Container port | Tier |
| --- | --- | --- | --- | --- |
| Beszel | `beszel` | 8106 | 8090 | monitoring |
| nginx-plain | `nginx-plain` | 8180 / 8443 | 80 / 443 | min |
| Backrest | `backrest` | 8165 | 9898 | manual |
| Portainer | `portainer` | 9000 / 9445 | 9000 / 9443 | monitoring |
| Docs | `docs` | 8144 | 80 | monitoring |
| Landing Page | `landing` | 8080 | 80 | min |
| ntfy | `ntfy` | 8118 | 80 | monitoring |
| AdGuard Home | `adguard-home` | 8123 (web UI) / 53 (DNS, LAN-wide) | 3000 / 53 | core |
| Authentik | `authentik-server` | 8088 / 9444 | 9000 / 9443 | core |
| Vaultwarden | `vaultwarden` | 8200 | 80 | core |
| Firefly III + Importer | `firefly` / `firefly-importer` | 8102 / 8104 | 8080 | core |
| Immich | `immich-server` | 2283 | 2283 | core |
| ClamAV | `clamav` | 8152 | 3310 | core |
| Nextcloud | `nextcloud` | 8081 | 80 | core |
| ONLYOFFICE | `onlyoffice` | 8150 | 80 | core |
| Nextcloud Whiteboard | `whiteboard` | 8151 | 3002 | core |
| Jellyfin | `jellyfin` | 8096 | 8096 | core |
| Forgejo | `forgejo` | 3002 / 2223 (SSH) | 3000 / 22 | core |
| wg-easy | `wg-easy` | 51820/UDP, 51821 (admin) | same — `network_mode: host`, no port remapping | core |
| Atuin | `atuin` | 8122 | 8888 | daily |
| Guacamole | `guacamole` | 8107 | 8080 | core |
| IT-Tools | `it-tools` | 8119 | 80 | core |
| Mailpit | `mailpit` | 8140 | 8025 | core |
| Observability (Grafana) | `grafana` | 8134 | 3000 | monitoring |
| Observability (Prometheus) | `prometheus` | 8135 | 9090 | core |
| Uptime Kuma | `uptime-kuma` | 3001 | 3001 | monitoring |
| Plausible | `plausible` | 8130 | 8000 | automation-ai |
| Coolify | `coolify` | 8132 | 8080 | daily |
| Excalidraw | `excalidraw` | 8116 | 80 | daily |
| Karakeep | `karakeep` | 8117 | 3000 | daily |
| HomeBox | `homebox` | 8136 | 7745 | daily |
| SilverBullet | `silverbullet` | 8113 | 3000 | daily |
| code-server | `code-server` | 8163 | 8080 | daily |
| Syncthing | `syncthing` | 8087 | 8384 | daily |
| Trilium Notes | `trilium` | 8112 | 8080 | daily |
| Wallabag | `wallabag` | 8121 | 80 | daily |
| Stirling PDF Lite | `stirling-pdf-lite` | 8090 | 8080 | office |
| Stirling PDF Full | `stirling-pdf` | 8089 | 8080 | office |
| Vikunja | `vikunja` | 8111 | 3456 | office |
| AppFlowy | `appflowy-nginx` | 8103 | 80 | office |
| Plane | `plane-proxy` | 8100 | 80 | office |
| Cal.com | `calcom` | 8129 | 3000 | office |
| Listmonk | `listmonk` | 8127 | 9000 | office |
| Miniflux | `miniflux` | 8093 | 8080 | office |
| Airflow | `airflow-apiserver` | 8137 | 8080 | automation-ai |
| Dagster | `dagster-webserver` | 8139 | 3000 | automation-ai |
| Temporal | `temporal-ui` | 8138 | 8080 | automation-ai |
| Ollama | `ollama` | 8110 | 11434 | automation-ai |
| Open WebUI | `open-webui` | 8109 | 8080 | automation-ai |
| Open Terminal | `open-terminal` | 8164 | 8000 | automation-ai |
| n8n | `n8n` | 8120 | 5678 | automation-ai |
| Brave | `brave` | 8148 | 3000 | browser |
| Chromium | `chromium` | 8146 | 3000 | browser |
| Firefox | `firefox` | 8145 | 3000 | browser |
| Mullvad Browser | `mullvad-browser` | 8149 | 3000 | browser |
| LibreWolf | `librewolf` | 8156 | 3000 | browser |
| Zen | `zen` | 8157 | 3000 | browser |
| Helium | `helium` | 8158 | 3000 | browser |
| Chrome | `chrome` | 8159 | 3000 | browser |
| Edge | `edge` | 8160 | 3000 | browser |
| Vivaldi | `vivaldi` | 8161 | 3000 | browser |
| Dockge | `dockge` | 5001 | 5001 | extra |
| Dozzle | `dozzle` | 9999 | 8080 | monitoring |
| Paperless-ngx | `paperless` | 8010 | 8000 | extra |
| BookStack | `bookstack` | 8115 | 80 | extra |
| Audiobookshelf | `audiobookshelf` | 8094 | 80 | extra |
| Mealie | `mealie` | 9925 | 9000 | extra |
| Supabase | `supabase-envoy` (alias `supabase-kong`) | 8133 | 8000 | extra |
| Valkey (shared) | `valkey` | 6379 | 6379 | extra |
| Kafka | `kafka` | 9092 | 9092 | extra |
| NocoDB | `nocodb` | 8126 | 8080 | extra |
| Outline | `outline` | 8114 | 3000 | extra |
| Penpot | `penpot-frontend` | 8131 | 8080 | extra |
| Documenso | `documenso` | 8128 | 3000 | extra |
| InvoiceShelf | `invoiceshelf` | 8101 | 8080 | extra |
| ERPNext | `erpnext` | 8153 | 8080 | extra |
| Ghostfolio | `ghostfolio` | 8162 | 3333 | extra |
| OpenProject | `openproject` | 8099 | 80 | extra |
| Mattermost | `mattermost` | 8141 | 8065 | extra |
| Rocket.Chat | `rocketchat` | 8142 | 3000 | extra |
| Zulip | `zulip` | 8143 | 80 | extra |
| Mail-Archiver | `mail-archiver` | 8155 | 5000 | extra |
| Bichon | `bichon` | 8154 | 15630 | extra |
| OrangeHRM | `orangehrm` | 8125 | 80 | extra |
| GitLab CE | `gitlab` | 8085 / 2224 (SSH) | 80 / 22 | manual |
| Nginx Proxy Manager | `nginx-proxy-manager` | 8180 / 8443 / 8181 (admin) | same | manual (optional) |

Observability's other four containers (`loki`, `alloy`, `cadvisor`, `node-exporter`) have no host port — they're only reached over the internal `homeserver` network (Prometheus scrapes cadvisor/node-exporter; Grafana queries Prometheus/Loki), and none of them have auth, so none get a public nginx-plain route either — only Grafana is public-facing.

**Next available ports:** web `8163`, SSH `2225`. (Coolify also uses `6001`/`6002` for its realtime websocket service — not part of the sequential web-port pool.) (Port `53` is claimed by AdGuard Home for LAN-wide DNS — not part of the sequential web-port pool, don't reassign it.) Always check this table before assigning a port to a new service — every host dev port and SSH port must be unique, even for manual-only services (they may run alongside `all`).

**In `prod` mode, every service above is also reachable at `10.8.0.1:<same port>`** over the WireGuard tunnel (whether the service is currently running or not — the binding is in `compose.prod.yml`, applied whenever it's next started) (in addition to `127.0.0.1`, not instead of it) — e.g. `10.8.0.1:2283` for Immich, `10.8.0.1:8096` for Jellyfin. See [09 — Firewall § Restoring fast direct access, safely](09-firewall.md#restoring-fast-direct-access-safely-the-10801-pattern) for why this is safe and how to add it to a new service.

---

**Shared database servers** (`shared-postgres`, `shared-mariadb`) publish no ports. They're reached only over the `homeserver` network, and `homeserver.py` starts and stops them automatically for the services above CORE that use them. See [shared-postgres](services/shared-postgres.md).

## Reverse Proxy Config

### nginx-plain (default)

Config lives in `nginx-plain/templates/default.conf.template`.
Domain is injected from `DOMAIN` in root `.env` at container start.

Each service gets a `server_name <service>.<DOMAIN>` block pointing to its container name.
No UI — edit the template file and recreate the container to reload.

### Nginx Proxy Manager (optional)

UI at `http://<server>:8181`. Add proxy hosts manually through the web interface.

> Run only one proxy at a time — both bind to ports 80/443 inside the container.
> To switch: `uv run homeserver.py dev up nginx` (or `up nginx-plain`) — `homeserver.py` detects the conflict and automatically stops the other proxy.

**Forward Hostname** = Docker container name (NPM resolves via `homeserver` network).
**Scheme** = `http` for all (Cloudflare handles TLS).

| Domain | Forward Hostname | Forward Port | Tier |
| --- | --- | --- | --- |
| `beszel.yourdomain.com` | `beszel` | `8090` | monitoring |
| `backrest.yourdomain.com` | `backrest` | `9898` | manual |
| `portainer.yourdomain.com` | `portainer` | `9000` | monitoring |
| `docs.yourdomain.com` | `docs` | `80` | monitoring |
| `ntfy.yourdomain.com` | `ntfy` | `80` | monitoring |
| `nextcloud.yourdomain.com` | `nextcloud` | `80` | core |
| `onlyoffice.yourdomain.com` | `onlyoffice` | `80` | core |
| `whiteboard.yourdomain.com` | `whiteboard` | `3002` | core |
| `vaultwarden.yourdomain.com` | `vaultwarden` | `80` | core |
| `forgejo.yourdomain.com` | `forgejo` | `3000` | core |
| `firefly.yourdomain.com` | `firefly` | `8080` | core |
| `firefly-import.yourdomain.com` | `firefly-importer` | `8080` | core |
| `immich.yourdomain.com` | `immich-server` | `2283` | core |
| `photos.yourdomain.com` | `immich-server` | `2283` | core |
| `jellyfin.yourdomain.com` | `jellyfin` | `8096` | core |
| `guacamole.yourdomain.com` | `guacamole` | `8080` | core |
| `authentik.yourdomain.com` | `authentik-server` | `9000` | core |
| `it-tools.yourdomain.com` | `it-tools` | `80` | core |
| `mailpit.yourdomain.com` | `mailpit` | `8025` | core |
| `atuin.yourdomain.com` | `atuin` | `8888` | daily |
| `plausible.yourdomain.com` | `plausible` | `8000` | automation-ai |
| `uptime-kuma.yourdomain.com` | `uptime-kuma` | `3001` | monitoring |
| `status.yourdomain.com` | `landing` | `80` | min |
| `www.yourdomain.com` | static company page (`services/nginx-plain/html/company`) | — | min |
| `grafana.yourdomain.com` | `grafana` | `3000` | monitoring |
| `adguard-home.yourdomain.com` | `adguard-home` | `3000` | core |
| `stirling-pdf-lite.yourdomain.com` | `stirling-pdf-lite` | `8080` | office |
| `stirling-pdf.yourdomain.com` | `stirling-pdf` | `8080` | office |
| `homebox.yourdomain.com` | `homebox` | `7745` | daily |
| `syncthing.yourdomain.com` | `syncthing` | `8384` | daily |
| `miniflux.yourdomain.com` | `miniflux` | `8080` | office |
| `plane.yourdomain.com` | `plane-proxy` | `80` | office |
| `appflowy.yourdomain.com` | `appflowy-nginx` | `80` | office |
| `open-webui.yourdomain.com` | `open-webui` | `8080` | automation-ai |
| `ollama.yourdomain.com` | `ollama` | `11434` | automation-ai |
| `vikunja.yourdomain.com` | `vikunja` | `3456` | office |
| `trilium.yourdomain.com` | `trilium` | `8080` | daily |
| `silverbullet.yourdomain.com` | `silverbullet` | `3000` | daily |
| `code-server.yourdomain.com` | `code-server` | `8080` | daily |
| `excalidraw.yourdomain.com` | `excalidraw` | `80` | daily |
| `karakeep.yourdomain.com` | `karakeep` | `3000` | daily |
| `browser.yourdomain.com` | *(doesn't fit this table — subpath-routed to 10 different containers behind one shared login, not a single forward host)* | *(use NPM's Advanced tab with a custom nginx snippet — see [browser-hub.md](services/browser-hub.md))* | browser |
| `n8n.yourdomain.com` | `n8n` | `5678` | automation-ai |
| `airflow.yourdomain.com` | `airflow-apiserver` | `8080` | automation-ai |
| `temporal.yourdomain.com` | `temporal-ui` | `8080` | automation-ai |
| `dagster.yourdomain.com` | `dagster-webserver` | `3000` | automation-ai |
| `wallabag.yourdomain.com` | `wallabag` | `80` | daily |
| `listmonk.yourdomain.com` | `listmonk` | `9000` | office |
| `calcom.yourdomain.com` | `calcom` | `3000` | office |
| `coolify.yourdomain.com` | `coolify` | `8080` | daily |
| `dozzle.yourdomain.com` | `dozzle` | `8080` | monitoring |
| `dockge.yourdomain.com` | `dockge` | `5001` | extra |
| `paperless.yourdomain.com` | `paperless` | `8000` | extra |
| `mealie.yourdomain.com` | `mealie` | `9000` | extra |
| `audiobookshelf.yourdomain.com` | `audiobookshelf` | `80` | extra |
| `openproject.yourdomain.com` | `openproject` | `80` | extra |
| `invoiceshelf.yourdomain.com` | `invoiceshelf` | `8080` | extra |
| `erpnext.yourdomain.com` | `erpnext` | `8080` | extra |
| `ghostfolio.yourdomain.com` | `ghostfolio` | `3333` | extra |
| `outline.yourdomain.com` | `outline` | `3000` | extra |
| `bookstack.yourdomain.com` | `bookstack` | `80` | extra |
| `mattermost.yourdomain.com` | `mattermost` | `8065` | extra |
| `rocketchat.yourdomain.com` | `rocketchat` | `3000` | extra |
| `zulip.yourdomain.com` | `zulip` | `80` | extra |
| `mail-archiver.yourdomain.com` | `mail-archiver` | `5000` | extra |
| `bichon.yourdomain.com` | `bichon` | `15630` | extra |
| `orangehrm.yourdomain.com` | `orangehrm` | `80` | extra |
| `nocodb.yourdomain.com` | `nocodb` | `8080` | extra |
| `documenso.yourdomain.com` | `documenso` | `3000` | extra |
| `penpot.yourdomain.com` | `penpot-frontend` | `8080` | extra |
| `supabase.yourdomain.com` | `supabase-kong` (alias of `supabase-envoy`) | `8000` | extra |
| `gitlab.yourdomain.com` | `gitlab` | `80` | manual |

---

## Service Notes

Per-service setup, credentials, architecture, and troubleshooting now live under [docs/services/](services/) — one doc per service, indexed in [10 — New Services](10-new-services.md#per-service-setup-guides).

---

[← New Services](10-new-services.md) | [Home](../setup.md) | [Kubernetes Pilot (experimental) →](12-kubernetes-pilot.md)
