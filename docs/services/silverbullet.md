# SilverBullet

[← Services Reference](../11-services-reference.md) | [Home](../../setup.md)

---

**Purpose:** Markdown notes with a query language over your own space — lightweight, no plugin sprawl.
**Port:** `8113` (host) → `3000` (container) | **Data:** `service_data/data/silverbullet/` | **Requires:** nothing (plain markdown files on disk, no DB) | **Memory:** capped in compose.yml (added 2026-11-08): `silverbullet` 256M; measured idle ~2MB 

## Setup

```bash
cp services/silverbullet/.env.example services/silverbullet/.env
# set SB_USER to username:password
uv run homeserver.py dev up silverbullet
```

Open `https://silverbullet.<domain>/` (or `http://<host>:8113` in dev) and log in with the `SB_USER` credentials.

## Version 3 (2026-11-29: 2.12.1 → 3.0.1)

- **One-time migration, in the browser.** 3.0 dropped single-space mode. On first start a 2.x folder boots in *migration mode* (log: `This folder holds a single-space install that needs migrating`): open `http://<host>:8113/.setup/migrate/` (or `https://silverbullet.<domain>/.setup/migrate/`), sign in with `SB_USER` and finish the wizard. Until then every page answers 401. There is no documented headless way to do it. Snapshot first: `make backup s=silverbullet`.
- The data folder is now mounted at **`/data`** (same host folder, `service_data/data/silverbullet/space/`). After migration it holds `spaces.json` and one folder per space.
- Other 3.0 changes ([release post](https://no.silverbullet.md/3)): `space-lua`/`space-style` only run from `Library/`; `CONFIG.md` becomes `Library/Config.md` automatically; the Docker image no longer runs `CONTAINER_BOOT.md`; sessions last 30 days of use (`SB_SESSION_DAYS`); a daily update check (`SB_UPDATE_CHECK=0` turns it off). This space had only `index.md`, so nothing needed moving.

## Registration

None — single space, single basic-auth login set via `SB_USER` in `.env` (format `username:password`). No public signup exists to toggle.

## Installing it as an app (PWA)

SilverBullet is a Progressive Web App — installing it once makes it behave like a native app (own window/icon, works fully offline against a local IndexedDB copy of your space, syncs back once reconnected):

- **Desktop (Chrome/Edge):** click the install icon in the address bar, or browser menu → "Install SilverBullet."
- **iOS (Safari):** Share button → **Add to Home Screen**.
- **Android (Chrome):** browser menu → **Add to Home Screen** / **Install app**.

Either way, log in with the same `SB_USER` credentials — the installed app is just a chrome-less wrapper around the same login-gated page, not a separate account or a second space.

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
