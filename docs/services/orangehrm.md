# OrangeHRM

[← Services Reference](../11-services-reference.md) | [Home](../../setup.md)

---

**Purpose:** Open-source HR management — employee records, leave, time tracking, recruitment.
**Port:** `8125` (host) → `80` (container) | **Data:** named volume `orangehrm-confs` (installer config); everything else in the shared database | **Requires:** MariaDB

**Database:** on the shared MariaDB server ([shared-mariadb](shared-mariadb.md)), not its own container — since 2026-10-01. `homeserver.py` starts `shared-mariadb` before this service and creates its database and login from `MYSQL_DATABASE`, `MYSQL_USER`, `MYSQL_PASSWORD` in `services/orangehrm/.env` (the `shared_db` entry in `services.json`); snapshots include a dump of just this service's database.


## ⚠ Best-effort setup — OrangeHRM's Docker packaging is weaker than every other service in this stack

Two official-ish Docker paths exist for OrangeHRM, and neither is in great shape:

- **Bitnami's image** (`bitnami/orangehrm`) has proper env-var-driven DB wiring (matches this stack's usual pattern) but is **deprecated and archived** (`bitnami/orangehrm-archived`), stuck on an old PHP version with no further security patches. Not used here for that reason.
- **The actual official `orangehrm/orangehrm` image** (used here) has sparse, dated documentation: the upstream wiki's own install instructions still describe finding the container's IP via `docker inspect` and connecting the database through the web installer UI rather than any documented env-var scheme. There's no confirmed `ORANGEHRM_DATABASE_*`-style env var support in the current image.

This `compose.yml` uses standard container-name networking (`shared-mariadb` on the shared `homeserver` network) instead of the wiki's manual IP-lookup approach, which should work the same way every other multi-container service here does — but **the DB connection step still has to be completed through OrangeHRM's own web installer on first visit**, pointing it at host `shared-mariadb`, port `3306`, and the `MYSQL_DATABASE`/`MYSQL_USER`/`MYSQL_PASSWORD` values from `.env` (homeserver.py has already created that database and user on the shared server; choose the installer's "existing empty database" option). This is not fully pre-wired like every other service in this stack.

### What is kept: the installer's config file (fixed 2026-12-11)

The web installer writes one file outside the database: `lib/confs/Conf.php`, the database settings. Found by running
the installer on 5.9 and listing what changed. It wrote no encryption key (`lib/confs/cryptokeys/` stays empty), and
OrangeHRM 5 stores attachments in MariaDB. The image declares the whole app root `/var/www/html` as an anonymous
volume, which a recreated container doesn't get back. So until 2026-12-11, every `down`/`up` sent OrangeHRM back
to the installer, even though its tables were still in the database.

`compose.yml` now mounts the named volume `orangehrm-confs` on `/var/www/html/lib/confs` only, never the app root.
On first use Docker fills it from the image, and the installer's `Conf.php` then survives recreation and goes
into snapshots with the service's other volumes. A live test confirmed it: install, then `down`/`up` twice, and the
login page still loads.

**After an image update**, run `down` then `up` instead of a bare `up`. `docker compose up` on a changed image
carries the old anonymous volume, holding the old version's app files, into the new container. `down` drops it,
so the new code is used, and `Conf.php` stays in its named volume.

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

Official **OrangeHRM Open Source** app ([Google Play](https://play.google.com/store/apps/details?id=com.orangehrm.opensource)) — needs Web Version `5.4+`; this stack pins `5.9` (`orangehrm/orangehrm:5.9`), so it clears that. On first launch, enter the instance URL `https://orangehrm.${DOMAIN}` and log in with an employee account. Requires a valid SSL certificate on the URL (Cloudflare Tunnel already provides this) — covers leave requests, attendance, and performance from the app.

## Registration

None — HR admin creates employee accounts from inside the app after setup. No public signup, no env var toggle applies.

## Notes

- OrangeHRM requires MariaDB `>5` and `<12` (confirmed via the web installer's own compatibility check). That's why the shared MariaDB server is pinned to the 11.8 LTS line: don't move `shared-mariadb` to 12+ while OrangeHRM uses it. (Before 2026-10-01 it ran its own `orangehrm-db` on 11.4 for the same reason.)
- No confirmed health/status endpoint — both the compose healthcheck and the landing-page health route just check that `/` responds.

---

[← Services Reference](../11-services-reference.md) | [Home](../../setup.md)

## Memory limits

`compose.yml` caps these containers with `deploy.resources.limits.memory` (added 2026-11-08): `orangehrm` 512M. Limits are sized from measured idle with headroom, or upstream's documented minimum where one exists; a backstop against one container exhausting host RAM — raise it if `docker inspect <name> --format '{{.State.OOMKilled}}'` shows true.
