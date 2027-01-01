# Backrest

[← Services Reference](../11-services-reference.md) | [Home](../../setup.md)

---

**Purpose:** See the backup drive in the browser: every saved copy of every app, what is in it, and download single files.
**Port:** `8165` (host) → `9898` (container) | **Requires:** a backup drive (`make backups-setup`) | **Memory:** capped at 512M; 57 MB measured after start with a tiny drive

## Setup

```bash
make backups-setup                       # once: the drive and its password
uv run homeserver.py env backrest        # writes .env with a generated login password
uv run homeserver.py prod up backrest
```

Log in with `BACKREST_USER` and `BACKREST_PASSWORD` from `services/backrest/.env`. Whoever has this login can read every backup, passwords and photos included, so keep it to yourself.

## Using it

Open **backup-drive**. Copies are grouped by app (`app:immich`, ...). Open one to browse its folders:

| Folder | Holds |
| --- | --- |
| `/apps/<app>/folders/` | The app's files and photos |
| `/apps/<app>/volumes/` | Its databases and other Docker volumes |
| `/apps/<app>/meta/` | Its settings, and the dump of a database on a shared server |

Use it to look and to fetch a file. To bring back a whole app, use `make backups-restore s=<app>`: it also handles the database, the settings and stopping the app.

## Notes

- **It only reads.** The drive is mounted read-only. "Backup now", "Prune" and "Check" in the page fail; `make backups-save` and `make backups-check` do that.
- **Changes in its Settings are lost at the next start.** `start.sh` writes the configuration from `.env` each time, because Backrest has no setting for a first user and would otherwise show an open set-up page to the first visitor. This is our own design; the project documents only the set-up page.
- **`--no-lock`** is set because restic can't write its lock file on a read-only drive and would retry for minutes.
- **The drive must be plugged in.** Without it, `up` stops with a message. If you unplug it while Backrest runs, restart Backrest after plugging it back in.
- **Version:** v1.15.1, the newest stable release; the project has no LTS line. Its restic is its own copy; the drive's format is the same.
- **Tier `manual`:** it can't start before a backup drive exists, so `up all` leaves it out.

---

[← Services Reference](../11-services-reference.md) | [Home](../../setup.md)
