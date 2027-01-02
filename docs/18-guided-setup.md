# 18 — Guided setup and your stack

`homeserver.py setup` asks five questions about what you want the server for. It then picks the apps and the support services they come with, writes every `.env` file (generating passwords and keys), and starts everything. Your answers are saved in `stack.toml`. After that, six commands run the server:

| Command | What it does |
|---|---|
| `setup` | Answer the five questions, review the plan, write the settings, start. Run it again to change your answers: they are offered as the defaults. |
| `add <app ...>` | Add apps later: preview, settings written, support attached, started. |
| `remove <app ...>` | Take apps out of your stack and stop them, with a snapshot first. Their data is kept, and `add` brings them back. |
| `start` | Start the base and every app in your stack, in order. Apps already running are left alone. |
| `stop` | Stop every app in your stack, with a snapshot of each (`--no-backup` skips them). The base stays up. |
| `status` | Your stack first (● running, ○ stopped, and why each one is there), then anything running outside it. |

Two more read-only commands help you decide: `plan [quick start | app ...]` shows what would start and why, and `why <app>` explains why one app runs.

```bash
uv run homeserver.py setup            # or: make setup
uv run homeserver.py plan family      # what the Family quick start would run, without starting anything
uv run homeserver.py add jellyfin     # or: make add s=jellyfin
uv run homeserver.py why clamav       # "comes with nextcloud"
```

`up` and `down` ([15 — Starting services](15-starting-services.md)) still work for trying one app. They never change `stack.toml`.

**Prefer a browser?** `make web` asks the same questions on a page ([19 — Web page](19-web-page.md)).

## Coming from another computer

On the first run, setup asks "Bring back apps from a backup drive?". Answer yes, and it asks only for a data folder, the drive and the backup password, then restores the settings and every app ([Backup drive](08-maintenance.md#backup-drive)). Enter skips it.

## Docker or Podman

Setup first asks what should run your apps, and says so if one of the two isn't ready on this machine.

| | Docker | Podman |
| --- | --- | --- |
| **Runs as** | A root service | Your own user, without a root service |
| **You install** | Docker Engine with the compose plugin | `podman` and `docker-compose` |
| **Local address** | `http://localhost` | `http://localhost:8180`: a normal user usually may not use port 80 |
| **Setup also** | – | turns on Podman's socket, starting your apps again after a reboot, and keeping them running after you log out |

- **It sets** `RUNTIME`, `DOCKER_SOCKET` and, when needed, `PROXY_PORT` or `HTTPS_PORT` in the root `.env`.
- **The apps' own network is checked too.** If your home network, a VPN or another container network already uses `172.19.0.0/16`, setup picks a free range and saves it as `HOMESERVER_SUBNET`. Once the `homeserver` network exists, its range is kept.
- **Both use the same compose files.** For Podman, `homeserver.py` adds `security_opt: label=disable` to every container when it starts, so apps can use your folders on systems with SELinux (Fedora).
- **Switching later doesn't move your apps' data.** Save everything to a [backup drive](08-maintenance.md#backup-drive), stop your apps, run `make setup` and pick the other one, then `make backups-restore s=all`.
- **Checked on Podman 6.2 (2027-01-02):** the proxy, the landing page and Vaultwarden start and open, and Vaultwarden was saved to a backup drive and restored. Uptime Kuma, ntfy and Mailpit start. No other app has been checked yet, and neither has a switch between the two.
- **Expect trouble** with apps that need root on the host, such as wg-easy (the VPN). The host fixes (`make host-setup`) and the nightly timer are written for Docker.

## The five questions

1. **Who will use it?** Pick a quick start (Just me, Family, Small company, Developer) or start empty. A quick start only ticks goals at question 4, and you can untick any of them. The number of people sets `HOMESERVER_USERS`, which sizes memory limits.
2. **Who can open your apps?** This computer always can. Add your home network, your own devices from anywhere (WireGuard or Tailscale), the internet (Cloudflare Tunnel), or a mix. Only the home network works without a domain. This sets `ACCESS`, `HOME_NETWORK` and `WG_TUNNEL`; [03](03-access.md) compares the levels. With the plan, setup lists what is left for you to do, such as a DNS record or a firewall rule.
3. **Where should your data live?** One folder (`~/homeserver-data` if you press Enter). Photos go in `media/` and snapshots in `snapshots/` inside it. Say yes to "a separate folder or drive" to choose `DATA_DIR`, `MEDIA_DIR` and `BACKUP_ROOT` yourself. Folders are checked for write access and free space, and you get a warning if snapshots sit on the same disk as the data.
4. **What do you want it to do?** A checklist in everyday words (back up photos, keep notes, chat with a team…), from `setup.json`. When a goal has more than one app, you choose right there, with the lighter app listed first. Pick one or more (`1 2`): for notes, SilverBullet for quick lists and Trilium as a wiki can run side by side. Each goal shows the service it replaces ("Back up photos and videos from phones · instead of Google Photos", from `replaces` in `services.json`), and so does each choice. Next to each ticked goal, the list shows any support the app comes with.
5. **Should apps send real email?** No (the default): Mailpit keeps every message on the server so you can still read password resets. Yes: no Mailpit. Each app's SMTP settings stay in its own `.env`, as written there (`SMTP_HOST=mailpit`), so **point them at your mail server yourself**. Until you do, their email goes nowhere. There is no shared mail-server setting yet.

Then the plan is shown. Setup asks for the few values only you have (see below), and writes:

- the root `.env`: `ACCESS`, `DOMAIN` (when used), the three folders, `HOMESERVER_USERS`, `WG_TUNNEL` and `HOMESERVER_ENV=prod`. Other lines are kept.
- `stack.toml`: your answers.
- `services/<app>/.env` for the base, every app, its support and the shared databases it uses.

Finally it starts everything (`--no-start` skips this step).

## Apps come complete

A quick start decides which apps you want, never whether they are safe or work fully. Support services belong to their app (`comes_with` in `services.json`). They start with it in every profile, and stop with it:

| App | Comes with |
|---|---|
| Nextcloud | ClamAV (every upload scanned), OnlyOffice (office files open in the browser), Whiteboard |
| Paperless | Tika and Gotenberg, inside its own compose file: reads office documents and emails ([paperless](services/paperless.md)) |
| Every server | Uptime Kuma and ntfy: a phone alert when anything stops |

Nextcloud's side of the wiring (its antivirus, ONLYOFFICE and Whiteboard apps) is done for you: `start` and `add` run `services/nextcloud/configure-family-apps.py` (`after_start` in `services.json`) whenever Nextcloud or one of its support services has just started. Without it Nextcloud downloads office files instead of opening them. It runs without prompts, so its optional cleanup of enterprise apps is skipped; run the script by hand for that ([05 — Nextcloud](05-nextcloud.md)). Support you took out stays switched off on Nextcloud's side afterwards.

`remove clamav` asks first and says what Nextcloud loses. It also switches off Nextcloud's antivirus app (`occ app:disable files_antivirus`), so uploads keep working, unscanned. The same goes for OnlyOffice and Whiteboard.

## How apps relate

Each app can list four relations in `services.json`:

| Relation | What happens | Examples |
|---|---|---|
| `needs` | Started first, every time. Stopped only when nothing left running needs it. | Code-server, Dozzle, Excalidraw, Coolify, Dagster, Temporal, Ollama and the browsers need Authentik (their hostnames sit behind its login). Whiteboard needs Nextcloud. |
| `comes_with` | Started right after the app, stopped with it. | Nextcloud: ClamAV, OnlyOffice, Whiteboard |
| `uses` | Not forced. The plan says what won't work without it. | 28 apps send email through Mailpit; AdGuard Home and Uptime Kuma send alerts through ntfy. |
| `pairs_with` | Suggested, never started. Setup's checklist shows "goes well with" next to a ticked goal, with the number to tick; `plan` and `why` say what the two do together and how to connect them. | Miniflux + Wallabag or Karakeep (save an article from your feeds, [Miniflux integrations](https://miniflux.app/docs/integrations.html)). Karakeep + Ollama (AI tags). n8n + Ollama (an AI step). Firefly III + Ghostfolio (investments in your net worth). |

Shared databases (`shared_db`, `shared_cache`) work as before: started with the first app that uses them, and stopped when the last one stops.

The rules:

- **The base comes first and is never stopped by these commands.** The base is the min tier (the proxy and landing page, with the tunnel and certificates for `ACCESS=internet`), plus wg-easy while `WG_TUNNEL` is on, minus cloudflared when the server isn't reached through the domain.
- **Needs resolve all the way down.** A loop or an unknown app stops the plan before anything starts.
- **Stopping something another running app needs is refused**, and the message names that app. `--with-dependents` stops those apps too.
- **Memory is shown before anything starts:** measured idle use (`idle_mb`, from each app's doc) and the compose limits, against this machine's RAM. A warning appears when idle use alone passes 80% of RAM.

## Settings that write themselves

Every `.env.example` is already the schema ([10 — New services](10-new-services.md#config-rules--check-lines)). The writer reads each key from it:

| The example has | The `.env` gets |
|---|---|
| a placeholder (`your_strong_password`, `changeme`), or nothing for a `required` key | a strong value generated to fit its `@check` rules (length, hex, `base64:`, Supabase JWTs signed with its `JWT_SECRET`, Immich's database URL with its password) |
| an example domain or address (`yourdomain.com`, `admin@example.com`) | your `DOMAIN` |
| `DOMAIN` and the other values set from the root `.env` | the root `.env`'s value |
| `# @ask <question>` above it | your answer, asked during setup and typed hidden for tokens and keys. Press Enter to skip; the config check then names what is missing. |
| `# @ask later <where>` above it | left empty: the value only exists once the app runs (Beszel's agent token, the ntfy alert token, Outline's Authentik client, Immich's API key). Setup lists where to make each one. |
| anything else | the example's value |

An existing `.env` is never overwritten. Only keys missing from it are added, under a dated comment, which also covers upgrades that add a setting. Files are mode 600, and values are never printed: messages name keys only.

To write or complete one app's `.env` without setup, run `uv run homeserver.py env <app ...>` (or `make env s=<app>`). `make env-all` does every app.

The values only you can give, today:

| App | Key | Asked |
|---|---|---|
| cloudflared | `TUNNEL_TOKEN` | during setup (from the Cloudflare dashboard) |
| acme | `CLOUDFLARE_DNS_API_TOKEN` | during setup (Enter to skip: no HTTPS certificate until set) |
| adguard-home | `DNS_BIND_IP` | during setup (this server's LAN address) |
| beszel | `BESZEL_AGENT_TOKEN`, `BESZEL_AGENT_KEY` | later, in Beszel (checked: a UUID and an `ssh-ed25519` key) |
| ntfy, adguard-home | `NTFY_ALERT_TOKEN` | later, `docker exec ntfy ntfy token add --label=homeserver-alerts <user>` |
| outline | `OIDC_CLIENT_ID`, `OIDC_CLIENT_SECRET` | later, in Authentik |
| immich | `IMMICH_OFFLINE_API_KEY` | later, in Immich |

## First-run guard

Some apps make the first visitor their admin. Through the tunnel, that could be anyone. Apps with `first_run` in `services.json` start with **their own hostname held**: nginx-plain answers "setup in progress" (503) there, and every other site keeps working. `start` and `add` print the local address where you finish setup:

```
portainer: make its admin account at http://127.0.0.1:9000 (from another computer:
ssh -L 9000:127.0.0.1:9000 <this server>), then run 'homeserver.py start' to open portainer.<domain>
```

The next `start` asks the app itself whether its admin exists, and opens the hostname once it does. `status` marks held apps.

| App | Its own check (prod, `127.0.0.1`) |
|---|---|
| Portainer | `GET :9000/api/users/admin/check` answers 204 once the admin exists |
| Beszel | `GET :8106/api/beszel/first-run` answers `{"firstRun": false}` |

Only apps whose check was confirmed live carry the flag. Held hostnames are listed in `<nginx-plain DATA_ROOT>/held/first-run.map`, read by the `$first_run_held` map in nginx-plain's template. The guard runs on Docker Compose only (the Kubernetes manifests have no held folder, so nothing is held there).

## stack.toml

```toml
users = 5
reach = ["domain", "vpn"]
goals = ["photos", "files", "movies", "passwords", "notes"]
email = "catch"

# Apps you added or took out by hand, on top of the goals
add = ["audiobookshelf"]
remove = []

[choices]
"files" = ["cloud"]
"notes" = ["simple", "wiki"]
```

It holds your answers, not a frozen app list. The apps are worked out from the answers each time, so a better default for a goal reaches you, unless you changed that app yourself. It sits in the repo root, git ignores it, and every host snapshot saves it next to the root `.env` ([08 — Maintenance](08-maintenance.md#config-in-snapshots)).

**Rebuilding a server:** run `restore-host-config` (which brings back the root `.env` and `stack.toml`), then `uv run homeserver.py setup --answers stack.toml --yes`. It asks nothing. It needs `DOMAIN` and the three folders already set in the root `.env`, and stops if they aren't (nothing is guessed).

## Adding a goal or an app

- An app setup should offer goes in a goal in `setup.json`: an everyday label, then one app or several choices with the lighter one first. A choice can give a new `.env` values (`"env": {"open-webui": {"OLLAMA_BASE_URL": "http://ollama:11434"}}`). `tests/test_stack.py` fails when a service is in no goal and is neither support, base nor a shared server.
- Relations, `first_run` and `idle_mb` go in the app's `services.json` entry ([10 — New services](10-new-services.md)).
