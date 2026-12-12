# Firefly III (+ Data Importer)

[← Services Reference](../11-services-reference.md) | [Home](../../setup.md)

---

**Purpose:** Personal finance manager — income, expenses, budgets, accounts, recurring transactions.
**Port:** `8102` (host) → `8080` (container) | **Data:** `service_data/data/firefly/` (app storage) + named volume `firefly-postgres-alpine` (DB) | **Requires:** Postgres | **Memory:** capped in compose.yml (added 2026-11-08): `firefly-permissions` 64M, `firefly` 512M, `firefly-importer` 512M, `firefly-cron` 64M; DB capped 384M in compose.yml; measured idle ~141MB total (importer 59 + cron 2 + app 74 + db 6) 
**Pinned versions:** `fireflyiii/core:version-6.7.15` (6.7.14 → 6.7.15 and data-importer 2.3.7 → 2.3.10 on 2026-12-10; importer 2.3.8 warns that re-importing a file can create duplicate transactions; 6.7.9 → 6.7.14 and data-importer 2.3.5 → 2.3.7 on 2026-11-29; 6.7.8 → 6.7.9 on 2026-10-17, fixes the "Target class [hash] does not exist" error; before that 6.7.6 → 6.7.8 on 2026-10-11; 6.7.7 fixes a wrong running balance on transfers into a wallet-type account with a foreign-currency reference, issue 12433), `fireflyiii/data-importer:version-2.3.5` (bumped 2026-09-28 from 6.6.6 / 2.3.4). **6.7 is a full UI redesign**, and it runs DB upgrade steps automatically on first start (`upgrade:6xx-*` in the logs). It also has security fixes, including a possible MFA bypass. Two behaviour changes to know about: the rule engine's **expression engine is now off by default** — re-enable it under `/settings` if any rule uses expressions; and upstream lists a known issue where editing split transactions can display the splits out of order (the stored data isn't affected). OAuth tokens moved to their own page.

## Setup

```bash
cp services/firefly/.env.example services/firefly/.env
# APP_KEY: openssl rand -hex 16  (exactly 32 chars)
# STATIC_CRON_TOKEN: openssl rand -hex 16  (exactly 32 chars)
# set POSTGRES_PASSWORD and SITE_OWNER
uv run homeserver.py dev up firefly
# One-time only — see "OAuth keys" below before ever re-running this
docker exec -it firefly php artisan passport:install --force   # Docker
podman exec -it firefly php artisan passport:install --force   # Podman
```

No manual `mkdir`/`chmod` needed: `firefly-permissions` creates the whole `storage/` tree and hands it to www-data (33), and `firefly` runs as www-data itself (no `user: "0:0"`), so everything it creates, oauth keys included, is writable by PHP-FPM. Running it as root used to leave `storage/logs` and `storage/framework/*` root-owned on a fresh start, and every page returned HTTP 500 (`Permission denied` on `storage/logs/ff3-cli-*.log`).

**OAuth keys — do not re-run `passport:install --force` casually.** Keys are stored in `service_data/data/firefly/storage/` and persist across restarts, so the command above only needs to run once, on the very first start. **Running `--force` again rotates the keys and logs everyone out.**

## First login

Browse to `http://<ip>:8102` — the **first registration becomes admin**. Disable further signups at Administration → `/settings/configuration`.

## Using it day to day

Confirmed against Firefly III's own current documentation, not assumed from memory.

- **Accounts:** **Accounts** menu splits into **Asset accounts** (your actual checking/savings/cash — the accounts money lives in), **Expense accounts** (who you paid), **Revenue accounts** (who paid you), and **Liabilities** (debts, loans, credit cards with a balance). Create each from that same Accounts page — asset accounts are the ones you'll pick from when entering a transaction.
- **Budgets:** the `/budgets` page — set a maximum amount for each budget, which applies to the current period (a month, for most users). Every transaction can optionally be assigned to a budget so you can track spend-vs-budget per category of spending; **Categories** are a separate, unrelated grouping used mainly for reporting rather than a spending cap.
- **Recurring transactions:** **Recurring** → create one for any withdrawal, deposit, or transfer that repeats — give it a title/description and a repetition rule (every week on day X, every month on a fixed day, every month on the nth weekday, or yearly on a date) plus a first-fire date in the future. This stack's `firefly-cron` container checks daily at 03:00 and creates the actual transaction whenever one is due — nothing to trigger manually.
- **Rules:** **Automation → Rules** — a rule group holds ordered rules, each with triggers (e.g. description contains X, amount over Y, from a specific account) and actions (set category, set budget, add a tag, etc.). Rules can auto-apply to new transactions as they're entered/imported, or be run in bulk over existing transactions from the rule's own page — useful for auto-categorizing imports from the Data Importer below.
- **Investments / net worth:** Firefly can't price stocks or funds itself. Keep each broker as an asset account and let [Ghostfolio](ghostfolio.md#connecting-to-firefly-iii)'s `firefly-sync.sh` book the change in market value as a gain/loss transaction, so net worth stays current.

## Notes

- `APP_KEY` and `STATIC_CRON_TOKEN` must each be **exactly 32 characters**
- `APP_URL` must be `https://firefly.${DOMAIN}` and `TRUSTED_PROXIES` must be `"**"` — both required by Firefly III's own docs for it to generate `https://` links instead of `http://` (a mismatched scheme gets blocked by the browser's CSP `connect-src`, e.g. on the transaction-delete API call)
- Includes an alpine `firefly-cron` container that triggers recurring transactions daily at 03:00
- Healthchecks: `firefly` and `firefly-importer` use their images' own `HEALTHCHECK` (curl `$HEALTHCHECK_PATH`, `/healthcheck` for the core app, with a 300s start period for first-boot migrations). Upstream's compose defines none, so `compose.yml` doesn't either.
- The landing page's status checks (`/health/firefly`, `/health/firefly-importer`) call that same `/healthcheck`. Until 2026-10-04 they called `/`, which redirects a logged-out request to `/login`, and Laravel logged `production.ERROR: Unauthenticated.` every 30 seconds while the landing page was open.

## Data Importer

**Port:** `8104` — starts automatically alongside Firefly.

One-time setup after Firefly III is running:

1. Firefly III → Profile → OAuth → **OAuth Clients** → Create new client
2. Redirect URL: `https://firefly-import.yourdomain.com/callback` — uncheck "Keep a secret?"
3. Copy the resulting **Client ID** (a UUID like `019f0fc9-379d-73bf-bc43-7ec7c6fb4ac9`)
4. Set `FIREFLY_III_CLIENT_ID=<uuid>` in `services/firefly/.env` and restart the importer:

   ```bash
   uv run homeserver.py prod up firefly
   ```

This pre-fills the Client ID for all users. Each user then authenticates with their own Firefly III account via OAuth — no shared token needed. Browse to `https://firefly-import.yourdomain.com` to import CSV, YNAB exports, or connect bank accounts via Nordigen.

## Troubleshooting: `firefly-db` crash-loops with `PANIC: could not locate a valid checkpoint record`

This means the WAL (write-ahead log) is corrupted — usually from an interrupted copy/migration of the volume, an unclean host shutdown, or disk issues. It is **not** the same as `FATAL: data directory has wrong ownership` (a permissions problem, not corruption) — check `docker logs firefly-db` for the exact message first.

**Before doing anything else, check whether the last shutdown was clean:**

```bash
docker logs firefly-db 2>&1 | grep "database system was"
```

- `database system was shut down at ...` (clean) → recovery below is low-risk; all committed data was already flushed to disk before the WAL got corrupted afterward.
- `database system was interrupted; last known up at ...` (crash) → recovery is lossier; anything after that timestamp may be gone regardless of method.

**Recovery — always validate on a disposable copy first, never the live volume directly:**

```bash
# 1. Copy the corrupted volume to a scratch volume and try pg_resetwal there
docker volume create firefly-recovery-test
docker run --rm -v firefly_firefly-postgres-alpine:/from:ro -v firefly-recovery-test:/to alpine:3.25.0 sh -c "cp -a /from/. /to/"
docker run --rm -u 70:70 -v firefly-recovery-test:/var/lib/postgresql postgres:18.7-alpine pg_resetwal -f /var/lib/postgresql/18/docker

# 2. Boot postgres against the scratch copy and verify with pg_dump — not just SELECT count(*),
#    which can look fine while page-level corruption still exists
docker run -d --name firefly-recovery-test -v firefly-recovery-test:/var/lib/postgresql -e POSTGRES_DB=firefly -e POSTGRES_USER=firefly -e POSTGRES_PASSWORD=test postgres:18.7-alpine
docker exec firefly-recovery-test pg_dump -U firefly -d firefly -f /tmp/dump.sql && echo OK

# 3. Only once that validates cleanly: back up the real volume, then apply the same fix to it
docker run --rm -v firefly_firefly-postgres-alpine:/from:ro -v "$(pwd)/service_data/backup/firefly:/backup" alpine:3.25.0 sh -c "tar czf /backup/firefly-postgres-precorrupt.tar.gz -C /from ."
docker run --rm -u 70:70 -v firefly_firefly-postgres-alpine:/var/lib/postgresql postgres:18.7-alpine pg_resetwal -f /var/lib/postgresql/18/docker

# 4. Clean up the scratch volume/container
docker rm -f firefly-recovery-test
docker volume rm firefly-recovery-test
```

Verify row counts (accounts/transactions/users) after bringing `firefly-db` back up match what you expect before trusting it.


## Fresh-install verification (2026-10-03)

Reset to an empty install, came up healthy, then restored from its `reset-backup-*` snapshot and came up healthy again: 1,576 transactions restored; `firefly` and `firefly-importer` on their images' own checks. Procedure: [16 — MIN/CORE reset runbook](../16-min-core-reset-runbook.md).

---

[← Services Reference](../11-services-reference.md) | [Home](../../setup.md)
