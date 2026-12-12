# SilverBullet

[← Services Reference](../11-services-reference.md) | [Home](../../setup.md)

---

**Purpose:** Markdown notes with a query language over your own space — lightweight, no plugin sprawl.
**Port:** `8113` (host) → `3000` (container) | **Data:** `service_data/data/silverbullet/` | **Requires:** nothing (plain markdown files on disk, no DB) | **Memory:** capped in compose.yml (added 2026-11-08): `silverbullet` 256M; measured idle ~2MB 

## Setup

```bash
cp services/silverbullet/.env.example services/silverbullet/.env   # nothing to fill in for a fresh install
uv run homeserver.py dev up silverbullet
```

**Then create the admin account straight away.** SilverBullet 3.x keeps accounts in its Dashboard (`users.json` in
the data folder). A fresh server opens a **setup wizard** at `/.setup/`, and its first visitor creates the
administrator, then the first space ([upstream: Setup wizard](https://github.com/silverbulletmd/silverbullet/blob/3.0.1/docs/Administration/Server/Dashboard.md)).
Upstream has no command-line way to do this, and this service isn't behind Authentik. So finish the wizard on
`http://<host>:8113` right after the first start, before `https://silverbullet.<domain>/` is reachable from the
internet: until then, anyone who opens the site could claim the admin account. Every other page redirects to
`/.setup/` until it is done (the 2026-12-11 test saw exactly that).

`SB_USER` in `.env` is **not** a login any more: 3.0 ignores it on a fresh install and reads it only during the
one-time 2.x migration below.

## Version 3 (2026-11-29: 2.12.1 → 3.0.1)

- **One-time migration, in the browser.** 3.0 dropped single-space mode. On first start a 2.x folder boots in *migration mode* (log: `This folder holds a single-space install that needs migrating`): open `http://<host>:8113/.setup/migrate/` (or `https://silverbullet.<domain>/.setup/migrate/`), sign in with `SB_USER` and finish the wizard. Until then every page answers 401. There is no documented headless way to do it. Snapshot first: `make backup s=silverbullet`.
- The data folder is now mounted at **`/data`** (same host folder, `service_data/data/silverbullet/space/`). After migration it holds `spaces.json` and one folder per space.
- Other 3.0 changes ([release post](https://no.silverbullet.md/3)): `space-lua`/`space-style` only run from `Library/`; `CONFIG.md` becomes `Library/Config.md` automatically; the Docker image no longer runs `CONTAINER_BOOT.md`; sessions last 30 days of use (`SB_SESSION_DAYS`); a daily update check (`SB_UPDATE_CHECK=0` turns it off). This space had only `index.md`, so nothing needed moving.

## Registration

None by default. Accounts are created by an administrator in the Dashboard; the first one comes from the setup wizard (see Setup). There is no public signup.

## Installing it as an app (PWA)

SilverBullet is a Progressive Web App — installing it once makes it behave like a native app (own window/icon, works fully offline against a local IndexedDB copy of your space, syncs back once reconnected):

- **Desktop (Chrome/Edge):** click the install icon in the address bar, or browser menu → "Install SilverBullet."
- **iOS (Safari):** Share button → **Add to Home Screen**.
- **Android (Chrome):** browser menu → **Add to Home Screen** / **Install app**.

Either way, log in with your Dashboard account — the installed app is just a chrome-less wrapper around the same login-gated page, not a separate account or a second space.

## Using it day to day

- Pages are plain markdown; `[[Wiki-style links]]` create/navigate between pages, and `#tags` anywhere in a page make it queryable.
- **Command Palette** (`Ctrl+/` / `Cmd+/`) is the fastest route to any action — page creation, search, settings — from anywhere in the app.
- **Query blocks** (fenced ` ```query ` blocks) are the differentiator vs. a plain markdown folder — e.g. a live-updating table of every page tagged `#project`. See SilverBullet's own [Manual](https://silverbullet.md/Manual) for query syntax once running.
- Full-text search across the whole space via the Page Picker's search mode.

## Notes

- Notes are plain markdown files under `service_data/data/silverbullet/space/` — greppable, syncable, versionable like any other file tree.
- Health endpoint: `/.instance` (upstream's own `HEALTHCHECK` since 3.0). `/.ping`, used before, answers 401 while a 2.x space waits for migration, so it can't tell "up" from "needs setup".
- The Runtime API (headless-Chrome integration for things like link-preview screenshots) auto-enables itself only if Chrome/Chromium is present in the image — this image doesn't bundle one, so it's off by default; `SB_RUNTIME_API`/`SB_CHROME_PATH`/`SB_CHROME_DATA_DIR` in `.env.example`'s remaining-vars block would only matter if a Chrome binary were ever added to a custom image.

---

[← Services Reference](../11-services-reference.md) | [Home](../../setup.md)
