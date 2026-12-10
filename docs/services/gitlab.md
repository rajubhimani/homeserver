# GitLab CE

[← Services Reference](../11-services-reference.md) | [Home](../../setup.md)

---

**Purpose:** Full DevOps platform — Git, CI/CD, registry, issue tracking.
**Port:** `8085` (web), `2224` (SSH) | **Data:** `service_data/data/gitlab/` | **Requires:** ~8 GB RAM minimum per GitLab's own docs (16 GB recommended for single-node) — corrected from a previous, lower unverified figure in this doc
**Tier:** manual-only — not started by `up min`/`core`/`all`, start with `uv run homeserver.py dev up gitlab` (redundant with Forgejo, already core in this stack, at far higher memory cost)

## Setup

```bash
cp services/gitlab/.env.example services/gitlab/.env
# set GITLAB_SSH_PORT/SIGNUP_ENABLED if you want non-default values (hostname/external URL derive from the root .env's DOMAIN)
uv run homeserver.py dev up gitlab
```

GitLab takes 2–3 minutes to fully start on first launch.

## First login

Browse to `http://<ip>:8085` — set the `root` password on first login. To reset it later:

```bash
docker exec -it gitlab gitlab-rake "gitlab:password:reset[root]"
```

## Registration

`SIGNUP_ENABLED` in `.env`, default `false` (closed) — `root` already exists from first login above, so public self-registration is never needed to get started. Add more accounts as the `root` (or any admin) user instead: **Admin Area → Users → New user**, works regardless of `SIGNUP_ENABLED`.

## Notes

- **Upgrade path (2026-12-10):** pinned to `19.5.10-ce.0`, runner `v19.5.5`. 19.5 is a [required upgrade stop](https://docs.gitlab.com/update/upgrade_paths/), so an install on 19.4 can't jump straight to 19.6. After this update, wait until **Admin → Monitoring → Background migrations** shows none pending, then bump to `19.6.x` (runner to the matching `v19.6.x`). 19.6.2+ removes merge request approvals on the first new push, so merge approved MRs before that hop.
- All config goes through `GITLAB_OMNIBUS_CONFIG` in compose (Ruby format)
- SSH clone port: `2224`; HTTP-only internally (`nginx['listen_https'] = false`) since Cloudflare/nginx-plain terminates TLS in front
- **Bundled Postgres/Redis** — the omnibus `gitlab-ce` image runs its own internal Postgres and Redis inside the single `gitlab` container; there's no separate `gitlab-db` container the way most other services in this stack have. Its data lives in the named volume `gitlab-data` (`/var/opt/gitlab`), which already follows the same named-volume-not-bind-mount rule as a standalone DB container, for the same reason (see the `homeserver-postgres` skill).
- **Memory cap:** `deploy.resources.limits.memory: 6G` — **this is below GitLab's own stated 8GB minimum** (see top of doc, docs.gitlab.com/install/requirements/), set here as a pragmatic tradeoff for a personal/small-scale homelab rather than GitLab's own recommended sizing, since omnibus bundles many components (Postgres, Redis, Puma, Sidekiq, Gitaly, Workhorse, its own nginx) that aren't individually tuned down the way a standalone Postgres container's `command:` flags would be — this is a backstop cap, not app-level tuning. **Measured idle usage is already 4.22GB (70% of the 6G cap) with zero users** — there is real risk of OOM-kill under actual CI/multi-user load. Raise the cap toward 8G if that happens; recreate just this container after changing it: `docker compose -f compose.yml -f compose.prod.yml up -d --no-deps gitlab`.
- **Outgoing email is wired to Mailpit** (`gitlab_rails['smtp_*']` block in `GITLAB_OMNIBUS_CONFIG`) for testing (e.g. password reset emails, notifications) — container `mailpit`, port `1025`, no auth/TLS. This is test-only mail capture, not real delivery — see [mailpit.md](mailpit.md) to view captured messages. `gitlab_email_from`/`gitlab_email_reply_to` are set to the placeholder `gitlab@example.com`; change them in `compose.yml` if you want a different sender identity to show up in captured mail.

## Connecting the Android app

The official **GitLab** app ([Google Play](https://play.google.com/store/apps/details?id=com.gitlab.gitlab)) supports pointing at a self-managed instance URL rather than gitlab.com — on first launch enter `https://gitlab.${DOMAIN}` and log in. Exact self-managed sign-in flow wasn't independently confirmed step-by-step in this pass; verify against the app's own current onboarding if it doesn't offer a self-managed option up front.

## Health endpoint

`services/gitlab/compose.yml` runs the Omnibus image's own `/opt/gitlab/bin/gitlab-healthcheck --fail --max-time 10` (interval 60s, `start_period: 600s`, because first boot takes several minutes; verified healthy on a fresh install 2026-10-02). One known upstream gotcha: it can report unhealthy *during a backup restore*, so never let anything auto-restart an unhealthy GitLab while restoring. GitLab also exposes its own `/-/readiness` and `/-/liveness` endpoints (JSON, 200 on healthy / 503 on failure) — both require either a token (`?token=...`, an instance-wide monitoring token set in the admin area) or the request coming from an IP on GitLab's monitoring allowlist (localhost by default), so they're not curl-from-outside-able without that setup.

## Runner (optional)

```bash
uv run homeserver.py dev up gitlab --profile runner
docker exec -it gitlab-runner gitlab-runner register
```

---

[← Services Reference](../11-services-reference.md) | [Home](../../setup.md)

## Memory limits

`compose.yml` caps these containers with `deploy.resources.limits.memory` (added 2026-11-08): `gitlab-runner` 256M. Limits are sized from measured idle with headroom, or upstream's documented minimum where one exists; a backstop against one container exhausting host RAM — raise it if `docker inspect <name> --format '{{.State.OOMKilled}}'` shows true.
