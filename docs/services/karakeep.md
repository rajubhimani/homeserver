# Karakeep (formerly Hoarder)

[← Services Reference](../11-services-reference.md) | [Home](../../setup.md)

---

**Purpose:** Self-hosted bookmark manager with AI auto-tagging and full-text search of saved pages.
**Port:** `8117` (host) → `3000` (container) | **Data:** `service_data/data/karakeep/` | **Requires:** bundled SQLite (no external DB), plus Meilisearch and a headless Chrome container | **Memory:** capped in compose.yml (added 2026-11-08): `karakeep-chrome` 1G, `karakeep-meilisearch` 1G, `karakeep` 1G; measured idle ~263MB total across all 3 containers (app 236 + meilisearch 8 + chrome 19) 

## Setup

```bash
cp services/karakeep/.env.example services/karakeep/.env
# set NEXTAUTH_SECRET and MEILI_MASTER_KEY to long random strings
uv run homeserver.py dev up karakeep
```

Open `https://karakeep.<domain>/` (or `http://<host>:8117` in dev) and register the first account.

## Connecting the mobile apps and browser extensions

The web UI alone only covers browsing what's already saved — actually capturing bookmarks day to day happens through the official clients, all of which point at this server the same way:

1. In the web UI: **Settings → API Keys** → create a new key, copy it.
2. Install the client:
   - **Android:** official Karakeep app (Google Play).
   - **Chrome/Firefox:** official browser extension (Chrome Web Store / Firefox Add-ons) — works the same way on Ubuntu, Fedora, Windows, and Mac.
   - **Safari (Mac only):** official Safari extension, also available.
3. In the client's own settings, set the **Server Address** to `https://karakeep.<domain>/` and paste the API key from step 1.

Once connected, the mobile app's share-sheet ("Share → Karakeep" from any other app) and the browser extension's toolbar button are the actual day-to-day capture path — save first, let the background workers (screenshot, full-text extraction, AI tagging if enabled) fill in the rest asynchronously.

## Registration

`DISABLE_SIGNUPS` in `.env`, default `true` (closed) — create your own account first, before setting this. Karakeep has no admin "create user" panel; to add another account later, temporarily set this back to `false`, have them sign up, then set it back to `true`.

## Architecture — three containers

- `karakeep` — the app itself (web UI + background workers combined), SQLite database and uploaded assets under `service_data/data/karakeep/data/`.
- `karakeep-meilisearch` — full-text search index. Data lives in a named Docker volume (`karakeep-meilisearch`), not under `service_data/data/` — it's a rebuildable index, not source data. Meilisearch is pinned to `v1.55.0` (2026-11-29), the version Karakeep's own `docker/docker-compose.yml` uses. `MEILI_UPGRADE_DB=true` (compose.yml) lets a newer Meilisearch upgrade the index in place on startup, but there's no in-place *downgrade*: an index written by a newer Meilisearch (this one briefly ran `v1.54.2` on 2026-09-30) won't open on an older one. In that case, stop karakeep, remove the `karakeep_karakeep-meilisearch` volume and use Karakeep's admin **Reindex all bookmarks** to rebuild it.
- `karakeep-chrome` — headless Chrome, used for fetching/rendering pages so bookmarks get proper screenshots and content extraction. Uses Karakeep's own maintained chrome image, `ghcr.io/karakeep-app/karakeep-chrome`. Upstream's `docker-compose.yml` uses the moving `:release` tag; this stack pins the versioned tag it points to (`158.0.8127.88-r1` since 2026-11-29, the Chrome version; same digest as `release` on 2026-10-04), so the image only changes on a deliberate bump. To update: list the tags (`ghcr.io/v2/karakeep-app/karakeep-chrome/tags/list`) and pick the versioned one whose digest matches `release`. (Previously `gcr.io/zenika-hub/alpine-chrome:124`; switched after that image started failing to pull with a Google Cloud "billing must be enabled on this project" error — an upstream GCR change, not anything specific to this stack.)

## Notes

- AI auto-tagging is optional and off by default. This stack already runs Ollama — point Karakeep at it instead of paying for OpenAI by uncommenting the `OPENAI_BASE_URL`/`OPENAI_API_KEY`/`INFERENCE_*` block in `.env` (see the comments there). Requires `ollama` to be running (`uv run homeserver.py dev up ollama`).
- `karakeep-chrome` has no healthcheck, matching Karakeep's own `docker/docker-compose.yml` (the image ships no wget/curl, and a self-made bash probe didn't pass on 2026-10-02). The `karakeep` container is the one to watch: it reports when the browser is unreachable.
- Health endpoint: `/api/health` (already baked into the image's own Dockerfile `HEALTHCHECK`; the `compose.yml` entry here just mirrors it for `docker ps`/`depends_on` visibility).

---

[← Services Reference](../11-services-reference.md) | [Home](../../setup.md)
