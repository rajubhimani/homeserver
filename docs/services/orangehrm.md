# OrangeHRM

[← Services Reference](../11-services-reference.md) | [Home](../../setup.md)

---

**Purpose:** Open-source HR management — employee records, leave, time tracking, recruitment.
**Port:** `8125` (host) → `80` (container) | **Data:** named volume `orangehrm-webroot` (app files + installer config); records in the shared database | **Requires:** MariaDB

**Database:** on the shared MariaDB server ([shared-mariadb](shared-mariadb.md)), not its own container — since 2026-10-01. `homeserver.py` starts `shared-mariadb` before this service and creates its database and login from `MYSQL_DATABASE`, `MYSQL_USER`, `MYSQL_PASSWORD` in `services/orangehrm/.env` (the `shared_db` entry in `services.json`); snapshots include a dump of just this service's database.


## ⚠ Best-effort setup — OrangeHRM's Docker packaging is weaker than every other service in this stack

Two official-ish Docker paths exist for OrangeHRM, and neither is in great shape:

- **Bitnami's image** (`bitnami/orangehrm`) has proper env-var-driven DB wiring (matches this stack's usual pattern) but is **deprecated and archived** (`bitnami/orangehrm-archived`), stuck on an old PHP version with no further security patches. Not used here for that reason.
- **The actual official `orangehrm/orangehrm` image** (used here) has sparse, dated documentation: the upstream wiki's own install instructions still describe finding the container's IP via `docker inspect` and connecting the database through the web installer UI rather than any documented env-var scheme. There's no confirmed `ORANGEHRM_DATABASE_*`-style env var support in the current image.

This `compose.yml` uses standard container-name networking (`shared-mariadb` on the shared `homeserver` network) instead of the wiki's manual IP-lookup approach, which should work the same way every other multi-container service here does — but **the DB connection step still has to be completed through OrangeHRM's own web installer on first visit**, pointing it at host `shared-mariadb`, port `3306`, and the `MYSQL_DATABASE`/`MYSQL_USER`/`MYSQL_PASSWORD` values from `.env` (homeserver.py has already created that database and user on the shared server; choose the installer's "existing empty database" option). This is not fully pre-wired like every other service in this stack.

### Storage: OrangeHRM's own layout (fixed 2026-12-11)

`compose.yml` mounts the named volume `orangehrm-webroot` on the whole webroot, `/var/www/html`. This is OrangeHRM's
own layout, from its official cloud package
([`aws/compose.yml`](https://github.com/orangehrm/orangehrm-os-cloud-packages/blob/main/aws/compose.yml)).
`/var/www/html` is also the folder the image declares as a `VOLUME`, so Docker never creates a nameless volume.

The web installer writes `lib/confs/Conf.php` there, holding the database settings. If you turn on data encryption,
it also writes `lib/confs/cryptokeys/key.ohrm`. Attachments are stored in MariaDB.

Until 2026-12-11 nothing was mounted. Every `down`/`up` then sent OrangeHRM back to the installer although its
tables were still in the database, and each recreation left an ~86 MB nameless volume behind. A live test confirmed
the fix: install, then `down`/`up`, and the login page and admin login still work.

### Upgrading

The webroot volume holds the old version's code, so a new image only takes effect once the volume is replaced. These
steps follow OrangeHRM's own upgrade script
([`aws/scripts/update`](https://github.com/orangehrm/orangehrm-os-cloud-packages/blob/main/aws/scripts/update)):

1. `uv run homeserver.py prod backup orangehrm`
2. If data encryption is on, save the key:
   `docker cp orangehrm:/var/www/html/lib/confs/cryptokeys/key.ohrm ./key.ohrm`
3. `uv run homeserver.py prod down orangehrm --no-backup` (step 1 just made one), then
   `docker volume rm orangehrm_orangehrm-webroot`
4. Change the image tag in `compose.yml`, then `uv run homeserver.py prod up orangehrm --fresh`. **`--fresh` is
   required:** without it, `up` sees the webroot volume missing and restores it from step 1's snapshot, which puts
   the old version's code back (the upgrader then says "This system already installed"). `--fresh` only skips those
   restores; the database still exists, so it is untouched.
5. If you saved a key, put it back:
   `docker cp ./key.ohrm orangehrm:/var/www/html/lib/confs/cryptokeys/key.ohrm`, then
   `docker exec orangehrm chown www-data:www-data /var/www/html/lib/confs/cryptokeys/key.ohrm`
6. Run OrangeHRM's own upgrader, which rewrites `Conf.php` and migrates the database. Load the values from `.env`
   first, so the password isn't typed on the command line:
   ```bash
   set -a; . services/orangehrm/.env; set +a
   docker exec orangehrm php installer/console upgrade:run --dbHost shared-mariadb --dbPort 3306 \
     --dbName "$MYSQL_DATABASE" --dbUser "$MYSQL_USER" --dbUserPassword "$MYSQL_PASSWORD"
   ```

### Application URL (5.9.1+)

Since 5.9.1, OrangeHRM sends password-reset emails only after its Application URL is set. The installer and the
upgrader ask for it. If it was skipped, set it once:

```bash
docker exec orangehrm php bin/console orangehrm:set-base-url https://orangehrm.<your domain>
```

## Setup

```bash
cp services/orangehrm/.env.example services/orangehrm/.env
# set MYSQL_ROOT_PASSWORD and MYSQL_PASSWORD
uv run homeserver.py dev up orangehrm
```

Open `https://orangehrm.<domain>/` (or `http://<host>:8125` in dev) and complete the web installer's database step. `services/orangehrm/.env`'s `MYSQL_DATABASE`/`MYSQL_USER` already exist and are pre-granted full privileges on that database by the time you reach this screen (the official MariaDB image creates both automatically from those env vars on first boot) — so pick **"Existing Empty Database"**, not "New Database":

### Select Database to Use → Existing Empty Database

| Field | Value |
| --- | --- |
| Database Host Name | `shared-mariadb` |
| Database Host Port | `3306` |
| Database Name | `MYSQL_DATABASE` from `.env` |
| OrangeHRM Database Username | `MYSQL_USER` from `.env` |
| OrangeHRM Database User Password | `MYSQL_PASSWORD` from `.env` |
| Enable Data Encryption | Recommended if this will ever hold real employee PII — not otherwise verified against this stack's backup/restore tooling, so treat encrypted DB dumps as something to test-restore once before relying on it |

Click Next to continue.

### If you ever use "New Database" instead (not this stack's default path)

Only relevant if the database doesn't already exist yet — e.g. you're pointing the installer at a fresh MariaDB instance that hasn't run the container's own `MYSQL_DATABASE` auto-create. The installer creates the database and (optionally) the app user itself, so it needs root, not the scoped app user:

| Field | Value |
| --- | --- |
| Database Host Name | `shared-mariadb` |
| Database Host Port | `3306` |
| Database Name | `MYSQL_DATABASE` from `.env` (or any new name) |
| Use the same Database User for OrangeHRM | Leave unchecked — don't run the app as `root` day-to-day |
| Privileged Database Username | `root` |
| Privileged Database User Password | `MYSQL_ROOT_PASSWORD` from `.env` |
| OrangeHRM Database Username | `MYSQL_USER` from `.env` |
| OrangeHRM Database User Password | `MYSQL_PASSWORD` from `.env` |
| Enable Data Encryption | Same recommendation as above |

## Connecting the Android app

Official **OrangeHRM Open Source** app ([Google Play](https://play.google.com/store/apps/details?id=com.orangehrm.opensource)) — needs Web Version `5.4+`; this stack pins `5.9.1` (`orangehrm/orangehrm:5.9.1`), so it clears that. On first launch, enter the instance URL `https://orangehrm.${DOMAIN}` and log in with an employee account. Requires a valid SSL certificate on the URL (Cloudflare Tunnel already provides this) — covers leave requests, attendance, and performance from the app.

## Registration

None — HR admin creates employee accounts from inside the app after setup. No public signup, no env var toggle applies.

## Notes

- OrangeHRM requires MariaDB `>5` and `<12` (confirmed via the web installer's own compatibility check). That's why the shared MariaDB server is pinned to the 11.8 LTS line: don't move `shared-mariadb` to 12+ while OrangeHRM uses it. (Before 2026-10-01 it ran its own `orangehrm-db` on 11.4 for the same reason.)
- No confirmed health/status endpoint — both the compose healthcheck and the landing-page health route just check that `/` responds.

---

[← Services Reference](../11-services-reference.md) | [Home](../../setup.md)

## Memory limits

`compose.yml` caps these containers with `deploy.resources.limits.memory` (added 2026-11-08): `orangehrm` 512M. Limits are sized from measured idle with headroom, or upstream's documented minimum where one exists; a backstop against one container exhausting host RAM — raise it if `docker inspect <name> --format '{{.State.OOMKilled}}'` shows true.
