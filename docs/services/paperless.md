# Paperless-ngx

[← Services Reference](../11-services-reference.md) | [Home](../../setup.md)

---

**Purpose:** Scan, OCR, and archive documents with full-text search.
**Port:** `8010` (host) → `8000` (container) | **Data:** `service_data/data/paperless/` | **Requires:** Postgres + Redis | **Containers:** `paperless`, `paperless-redis`, `paperless-tika`, `paperless-gotenberg` | **Memory:** capped in compose.yml (added 2026-11-08): `paperless-redis` 256M, `paperless` 2G, `paperless-tika` 1G and `paperless-gotenberg` 1G (added 2026-12-11; measured right after converting a Word file, a spreadsheet and an email: Tika ~195MB, Gotenberg ~610MB); database on `shared-postgres` (counted there); measured idle ~582MB total (app 521 + db 53 + redis 8), measured before the 2026-10-01 move to the shared server — closely matches community-reported idle figures (~600-900MB). **OCR ingestion of scanned documents spikes this to 1.5-2GB + 100% CPU on one core**, not reflected in the idle number 

**Database:** on the shared Postgres server ([shared-postgres](shared-postgres.md)), not its own container — since 2026-10-01. `homeserver.py` starts `shared-postgres` before this service and creates its database and login from `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD` in `services/paperless/.env` (the `shared_db` entry in `services.json`); snapshots include a dump of just this service's database.


## Setup

```bash
cp services/paperless/.env.example services/paperless/.env
# set POSTGRES_PASSWORD, PAPERLESS_SECRET_KEY, PAPERLESS_ADMIN_USER/PASSWORD
uv run homeserver.py dev up paperless
```

## Office documents and emails (Tika + Gotenberg)

Paperless takes Word, Excel and PowerPoint files (and their LibreOffice counterparts) and `.eml` emails, not just PDFs and images. Two helper containers come with it, set up as in paperless-ngx's own `docker/compose/docker-compose.postgres-tika.yml`:

- **`paperless-tika`** (Apache Tika) reads the text out of the file.
- **`paperless-gotenberg`** (Gotenberg) turns it into the archived PDF. Emails go through its Chromium route, started with upstream's flags: JavaScript off, and only local `/tmp` files allowed, so tracking pixels and remote content never load.
- Paperless finds them through `PAPERLESS_TIKA_ENABLED`, `PAPERLESS_TIKA_ENDPOINT` and `PAPERLESS_TIKA_GOTENBERG_ENDPOINT` in `compose.yml`, with nothing to set in `.env`.
- Both sit only on `paperless-processing`, an internal Docker network (upstream's `document-processing`). They're reachable only by Paperless, and they can't reach the internet. On Kubernetes the generated NetworkPolicy limits who can reach them, but not their outbound traffic.
- **Versions:** upstream pins `gotenberg 8.38` and `tika 3.3.1.0`. This stack uses the newest patch of the same major versions (`8.40.0`, `3.4.0.0`). Gotenberg 9 and Tika 4 exist, but Paperless hasn't moved to them; when it does, follow its compose file.
- **Health checks:** neither image has its own. Gotenberg's uses its documented `/health` endpoint with the image's `curl`. Tika's image has no curl or wget, so its check sends `GET /tika` over bash's `/dev/tcp` and looks for "Tika Server" (a local choice).
- **Tested 2026-12-11:** a `.docx`, an `.xlsx` and an `.eml` uploaded through the API were each consumed in about 3 seconds. The stored text held each file's content, each got an archived PDF, both helpers recovered from a restart, and `curl https://example.org` from Gotenberg failed (no internet).

## Admin account

Auto-created from `PAPERLESS_ADMIN_USER` / `PAPERLESS_ADMIN_PASSWORD` on first start. To create another:

```bash
docker exec -it paperless python manage.py createsuperuser
```

## Connecting the Android app

**Paperless Mobile** ([F-Droid](https://f-droid.org/packages/de.astubenbord.paperless_mobile/) or Google Play), by community developer astubenbord, is the commonly used unofficial Android client — there's no official first-party mobile app. On first launch, enter the server URL `https://paperless.${DOMAIN}` and log in with the same account created above; it authenticates via the same Django user account (bearer token fetched at login, not a separate API-key setup step). Requires the login user to have `Users → View` and `UISettings → View` permissions — the default admin account already has both.

## Using it day to day

- **Consumption folder:** drop PDFs, office files or `.eml` emails into `service_data/data/paperless/app/consume/` to auto-import — this is the main non-UI ingestion path (e.g. a scanner that saves directly to a watched network folder).
- **Uploading from the web UI or mobile app:** both support direct upload/photo capture in addition to the consumption folder.
- **Tags/correspondents/document types** are the three main ways to organize documents for search — set them per-document (manually or via auto-detection rules) rather than relying on folder structure, since Paperless is flat-storage-plus-metadata, not folder-based.

## Health endpoint

No explicit `healthcheck:` block for the main `paperless` container in `services/paperless/compose.yml` (only `paperless-redis`, `paperless-tika` and `paperless-gotenberg` have one) — but the upstream image bakes its own `HEALTHCHECK` into the Dockerfile (a `curl` against the local webserver), so `docker inspect paperless` still reports a health status even without an explicit override here. Paperless waits for all three helpers to be healthy before it starts.

## Usage notes

- No public signup — always admin-managed

---

[← Services Reference](../11-services-reference.md) | [Home](../../setup.md)
