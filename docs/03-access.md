# 03 — Choose Access Method

[← Docker + Network](02-docker-network.md) | [Home](../setup.md) | [Next: Nginx Proxy Manager →](04-nginx.md)

---

## Who can reach the server: `ACCESS`

`ACCESS` in the root `.env` decides who can reach the server. It is separate from the tiers, which decide what runs.

| | `local` | `home` | `private` | `internet` |
| --- | --- | --- | --- | --- |
| **Who can open your apps** | This machine | and devices on your home network | and your own devices, from anywhere | Anyone who has the address |
| **How** | – | The proxy answers on your network | WireGuard or Tailscale | Cloudflare Tunnel |
| **Domain** | No | Optional | Yes | Yes |
| **App address** | `http://immich.localhost` | `https://immich.yourdomain.com`, or `http://immich.local` without a domain | `https://immich.yourdomain.com` | `https://immich.yourdomain.com` |
| **`min` tier adds** | – | acme, or local-names without a domain | acme (and wg-easy for WireGuard) | cloudflared, acme |
| **Ports open to others** | None | The proxy's, on every IPv4 interface | The proxy's, on the VPN | `dev`: every app's; `prod`: on `10.8.0.1` only |

`make setup` and the web page ask this and set it for you. `HOME_NETWORK=on` adds the home network to `private` or `internet`.

### Home network

- **Without a domain** (`DOMAIN=local`), open `http://homeserver.local` on any device; apps are at `http://<app>.local`. [local-names](services/local-names.md) answers for those names, so there is nothing to set up on the devices.
- **There is no https without a domain.** Anyone on your Wi-Fi could read what you send, and some apps refuse: Vaultwarden's web vault doesn't work on other devices.
- **With a domain** you get https from [acme](services/acme.md). Give this machine a fixed address in your router and add a DNS record `*.yourdomain.com` → that address ("DNS only" at Cloudflare).
- **Only the proxy answers other devices.** Every other port stays on `127.0.0.1`.
- **On a laptop,** "home network" means whatever network it is on, such as a café's. Use `local` or `private` there.
- **Setup refuses a machine with a public IPv4 address,** because "home" would then be the internet.
- **Firewall:** setup shows the `ufw` command. Docker's ports get past `ufw` anyway ([09](09-firewall.md)); Podman's under your own user don't.
- **Podman under your own user** may not use ports 80 and 443, so addresses end in `:8180` (http) or `:8444` (https).

### Private network

Your domain's DNS record points to an address that only VPN devices can reach. Setup prints the record and, for Tailscale, the commands to run.

- **WireGuard** runs here as [wg-easy](services/wg-easy.md). It needs root on the host, so with Podman choose Tailscale.
- **Tailscale** you install yourself on this machine and your devices ([03b](03b-tailscale.md)).

**Checked so far (2027-01-02):** on rootless Podman, the home network without a domain (the landing page, Vaultwarden and Miniflux open through the proxy at the machine's own address, and the names are found) and with one (https on 8444, with a test certificate). Only from the server itself, not yet from a phone. With Docker only the settings and port lists are tested. The private level, and a certificate from Let's Encrypt at home, have not been tried yet.

### Good to know

- **The example config starts as `local`.** A root `.env` without `ACCESS` counts as `internet`, so a server from before this setting keeps its tunnel.
- **Shortcuts redirect** to the app's own address: some apps, such as Immich, can't run under a path. Every app on the landing page has one, some with a friendlier name (`photos`, `files`, `passwords`, `movies`; `shortcuts` in `services.json`). On the internet they work only if the bare domain is routed to `nginx-plain`.
- **Port 80 in use?** The proxy refuses to start and says so. Set `PROXY_PORT=8180` and use `http://localhost:8180`.
- **Browsers trust `*.localhost` without HTTPS**, so Vaultwarden's web vault works there.
- **A headless server** has no browser of its own: use `internet`, or set `PROXY_PORT=8180`, run `ssh -L 8180:127.0.0.1:8180 <server>` on your computer and open `http://localhost:8180` there.

**Checked in local mode so far (2026-12-31):** the landing page, Vaultwarden, Immich and Nextcloud. Other apps start, and since 2027-01-02 nearly every app takes its own address from `ACCESS`, but most have not been tried without https. Apps behind Authentik's login are not adapted yet.

## Setting it up by hand

To reach the server from anywhere, choose based on your goal:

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
