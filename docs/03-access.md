# 03 — Choose Access Method

[← Docker + Network](02-docker-network.md) | [Home](../setup.md) | [Next: Nginx Proxy Manager →](04-nginx.md)

---

## Who can reach the server: `ACCESS`

`ACCESS` in the root `.env` decides who can reach the server. It is separate from the tiers, which decide what runs.

| | `ACCESS=local` | `ACCESS=internet` |
| --- | --- | --- |
| **Who** | This machine only | Anyone, through your domain (or your VPN) |
| **App address** | `http://immich.localhost` | `https://immich.yourdomain.com` |
| **Shortcut** | `http://localhost/immich` | `https://yourdomain.com/immich` |
| **`min` tier** | nginx-plain, landing | the same, plus cloudflared and acme |
| **Ports** | `127.0.0.1` only, also with `dev` | `dev`: every interface; `prod`: `127.0.0.1` and `10.8.0.1` |
| **Needs internet** | Only to download and update apps | Yes |

- **The example config starts as `local`.** A root `.env` without `ACCESS` counts as `internet`, so a server from before this setting keeps its tunnel.
- **Shortcuts redirect** to the app's own address: some apps, such as Immich, can't run under a path. Every app on the landing page has one, some with a friendlier name (`photos`, `files`, `passwords`, `movies`; `shortcuts` in `services.json`). On the internet they work only if the bare domain is routed to `nginx-plain`.
- **Port 80 in use?** The proxy refuses to start and says so. Set `PROXY_PORT=8180` and use `http://localhost:8180`.
- **Browsers trust `*.localhost` without HTTPS**, so Vaultwarden's web vault works there.
- **A headless server** has no browser of its own: use `internet`, or set `PROXY_PORT=8180`, run `ssh -L 8180:127.0.0.1:8180 <server>` on your computer and open `http://localhost:8180` there.

**Checked in local mode so far (2026-12-31):** the landing page, Vaultwarden, Immich and Nextcloud. Other apps start, but those with `https://<app>.${DOMAIN}` fixed in their compose file still build public links, and apps behind Authentik's login are not adapted yet.

There is no level for other devices at home yet; use Tailscale (below) for that.

## Reaching it from other devices

With `ACCESS=internet`, choose based on your goal:

```mermaid
flowchart LR
    S["02 — Docker + Network"] --> D{Choose access}
    D -->|production, public| CF["03a — Cloudflare Tunnel<br/>domain required, auto HTTPS"]
    D -->|testing, private| TS["03b — Tailscale<br/>no domain, HTTP over tailnet IP"]
    CF --> N["04 — Reverse Proxy"]
    TS --> N
```

| | [Cloudflare Tunnel](03a-cloudflare.md) | [Tailscale](03b-tailscale.md) |
| --- | --- | --- |
| **Use case** | Production, public access | Testing, local/private access |
| **Domain required** | Yes (on Cloudflare) | No |
| **HTTPS** | Automatic via Cloudflare | No (HTTP via IP) |
| **Port forwarding** | Not needed | Not needed |
| **Mobile app URL** | `https://immich.yourdomain.com` | `http://100.x.x.x:2283` |
| **Setup time** | ~15 min | ~5 min |

---

## Path A — Cloudflare Tunnel (production)

Exposes services publicly via your domain with automatic HTTPS. No open ports needed.

**→ [03a — Cloudflare Tunnel + DNS](03a-cloudflare.md)**

---

## Path B — Tailscale (testing)

Private access via Tailscale IP. Services are only reachable on your tailnet — not public.

**→ [03b — Tailscale](03b-tailscale.md)**

---

Both paths rejoin at [04 — Nginx Proxy Manager](04-nginx.md). Complete your chosen path first, then continue from there.

---

[← Docker + Network](02-docker-network.md) | [Home](../setup.md) | [Next: Nginx Proxy Manager →](04-nginx.md)
