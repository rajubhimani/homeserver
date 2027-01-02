# 07 — Landing Page

[← Immich](06-immich.md) | [Home](../setup.md) | [Next: Maintenance →](08-maintenance.md)

---

A service dashboard served by Nginx Alpine, at **`status.<domain>`** (since 2026-10-17; `www.<domain>` is now a simple static company page, `services/nginx-plain/html/company/index.html`, served by nginx-plain itself. Uptime Kuma stays on `uptime-kuma.<domain>`; it used to share `status.<domain>`). Shows all services with **live status indicators** —
green when up, red when down, rechecked every 60 seconds.

## Files

| File | Purpose |
| --- | --- |
| `index.html` | Dashboard UI template with placeholders |
| `entrypoint.sh` | Replaces placeholders with `.env` values at startup |
| `nginx.conf` | Serves HTML + `/health/*` proxy endpoints |
| `docker-compose.yml` | Base config (no ports) |
| `compose.dev.yml` | Exposes port `8080` on all interfaces |
| `compose.prod.yml` | Exposes port `8080` on `127.0.0.1` only |
| `.env` | `DOMAIN`, `SITE_NAME`, `TAGLINE`, `AUTHOR`, `LOCATION`, `PLAUSIBLE_SCRIPT` |

## Dynamic configuration

The landing page is fully dynamic — no domain or personal info is hardcoded.
Set these in `services/landing/.env`:

```env
DOMAIN=yourdomain.com
SITE_NAME=MyServer
TAGLINE=Your data, your hardware, your control.
AUTHOR=Your Name
LOCATION=Your City
PLAUSIBLE_SCRIPT=script.js
```

`PLAUSIBLE_SCRIPT` is the analytics script filename from your own self-hosted [Plausible](services/plausible.md) instance's site Settings → Tracking → "site installation" — the embed loads from `https://plausible.${DOMAIN}/js/${PLAUSIBLE_SCRIPT}`. Leave it blank to disable the analytics embed entirely.

`entrypoint.sh` runs `sed` at container start to replace placeholders in `index.html`
before nginx serves it.

## How live status works

The browser fetches `services.json` once on page load to build every card, then polls each
card's health endpoint every 60 seconds — same-origin, no CORS issues. Nginx proxies each
request to the real container via the internal Docker network.

```mermaid
sequenceDiagram
    participant JS as Browser JS
    participant NX as nginx (landing)
    participant C as service container

    JS->>NX: fetch /services.json (once, on page load)
    NX-->>JS: card data — name, category, icon, desc, replaces
    loop every 60s, per card
        JS->>NX: fetch /health/<service>
        NX->>C: proxy_pass http://<container>:<port>
        alt container reachable
            C-->>NX: 2xx / redirect
            NX-->>JS: status → card turns green
        else unreachable or down
            NX-->>JS: error / timeout → card turns red
        end
    end
```

Health endpoints are in `nginx.conf`. The network's own DNS (Docker: `127.0.0.11`, Podman: its gateway), read from the container's
`/etc/resolv.conf`, with
`set $upstream` defers resolution — the landing container starts even if other services are down.

### Services on another server (public-URL fallback)

`/health/<service>` only reaches containers on this host's Docker network, so a service that runs on a different server would always read offline. When the local check fails, the page calls `/ping/<subdomain>` instead. Nginx (`nginx.conf`) requests `https://<subdomain>.${DOMAIN}` server-side and passes the real status back, so Cloudflare's 530 and nginx-plain's 502 read as offline, which a browser `no-cors` fetch couldn't tell apart from a 200. A 2xx or redirect (a login redirect to Authentik, for example) counts as online. Hovering the badge says which path answered ("Reachable on this host" or "Reachable via its public URL (another server)").

- Only runs when the local check fails, so services on this host add no extra requests. Fully stopped services do make one public request per minute each.
- Skipped for cards with a `path` in `services.json` (the individual Browser Hub browsers): the hub's subdomain being up says nothing about one browser.
- The subdomain is limited to `[a-z0-9-]` and the host is always `*.${DOMAIN}`, so `/ping/` can't be pointed at an arbitrary site.
- Nothing new in `.env`: the public hostname is built from the existing `DOMAIN`.

Redirects (e.g. GitLab's 302) are treated as online using `redirect: 'manual'` in the
JS fetch call — opaque responses count as up.

## Card content

`desc` (what the service does, written for both technical and non-technical readers) is
shown as visible text on every card. `replaces` (the familiar product it substitutes for,
e.g. `"Google Drive"`) is optional — services with no direct commercial equivalent
(Portainer, Dozzle, Airflow, etc.) omit it — and isn't shown as its own line on the card;
instead `buildCard()` folds it into the card's `title` attribute alongside `desc`, so
hovering (or tap-and-hold on mobile) any card shows both in one native tooltip.

`buildCard()` skips the `" Replaces: X."` suffix when `desc` already names that product
(case-insensitive substring check on each `/`-separated alternative) — several `desc`
strings read more naturally by naming the familiar equivalent directly (e.g. nextcloud's
`"...Google Drive alternative with calendar, contacts, and more."`), and appending
`"Replaces: Google Drive."` after that would just say it twice.

This mirrors the tooltip pattern used for every service link in `setup.md`'s "What's in
the stack" section and in `_sidebar.md` — same computed text (same `desc`, same
redundancy-skip rule), three places, kept in sync deliberately (see the
`homeserver-add-service` skill's index-files step).

## Start

```bash
uv run homeserver.py dev up landing
```

## Access

- **Cloudflare path:** `https://yourdomain.com` (nginx-plain proxies `landing:80`)
- **Tailscale / dev path:** `http://<server-ip>:8080`

## Add a new service to the dashboard

Cards are no longer hand-written in `index.html` — they're generated at page load from
`services.json` (repo root), which is also `homeserver.py`'s source of truth for tier
membership. One entry drives both, so there's no second file to keep in sync.

1. Add one entry to the `services` array in `services.json` — `slug`/`tier` plus, for a
   landing card, `name`/`category`/`icon`/`svg`/`desc`, and optionally `replaces` (see the
   `homeserver-add-service` skill for the full field reference)
2. Add a `/health/<service>` location block in `landing/nginx.conf`
3. `services.json` is a live bind mount — editing it takes effect on the next browser
   refresh, **no container restart needed**. `nginx.conf` changes do need one, since
   `entrypoint.sh` only re-templates it at container start.

   In practice, though, if `services.json` ever 404s or the landing page shows stale
   cards right after an edit, recreate the container anyway — `services.json` is bind-mounted
   as a single file, and an editor that saves via write-temp-then-rename (or a `git switch`/`merge` that touches the file) replaces the
   underlying inode, orphaning the running container's mount even though `docker inspect`
   still lists it. `uv run homeserver.py dev restart landing` does a full recreate, which
   fixes it. Hit this in practice; see [docs](services/docs.md)'s Notes for the same
   failure mode with `setup.md`.

```bash
uv run homeserver.py dev up landing
```


## Health checks: DNS resolver (Compose and Kubernetes)

The service cards' status comes from `/health/<service>` routes in `nginx.conf`, which proxy through a variable (`set $upstream http://<container>:<port>`), so nginx needs an explicit `resolver`. Two `.env` settings make it work in both runtimes:

- `NGINX_RESOLVER=auto` (default): the entrypoint takes the container's own nameserver from `/etc/resolv.conf`, which is Docker's embedded DNS (`127.0.0.11`) under Compose and kube-dns under Kubernetes. Until 2026-10-03 it was hardcoded to `127.0.0.11`, so on Kubernetes every check failed (`resolver: 127.0.0.11:53 ... Connection refused`) and the page showed 0 online.
- `UPSTREAM_SUFFIX`: empty under Compose. Kubernetes sets `.apps.svc.cluster.local` (`kubernetes/overrides/landing.yaml`), because nginx's resolver doesn't apply the pod's search domains.

Under Compose the rendered config is unchanged.

---

[← Immich](06-immich.md) | [Home](../setup.md) | [Next: Maintenance →](08-maintenance.md)

`WG_EASY_HOST` (`.env`): wg-easy runs on the host network, so its status check reaches it by address. Under Compose that's the `homeserver` bridge's gateway, `172.18.0.1`; Kubernetes sets the `wg-easy` Service in `kubernetes/overrides/landing.yaml`. It used to be hardcoded in `nginx.conf`.
