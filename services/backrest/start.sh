#!/bin/bash
# Writes Backrest's settings from the environment on every start, then starts it. Backrest has no setting for a first
# user or repository, and its set-up screen would be open to whoever gets there first. Nothing set in the web page's
# Settings survives a restart, on purpose: homeserver.py makes the backups, this page shows them.
set -euo pipefail
umask 077
: "${BACKREST_USER:?}" "${BACKREST_PASSWORD:?}" "${BACKUP_STORE_PASSWORD:?run: homeserver.py backups setup}"

json() { local s=${1//\\/\\\\}; printf '"%s"' "${s//\"/\\\"}"; }  # a JSON string (the values are single-line)

# Backrest hashes the login password itself: ask a private copy, reachable only inside this container, for the hash.
tmp=$(mktemp -d)
BACKREST_PORT=127.0.0.1:19898 BACKREST_CONFIG=$tmp/config.json BACKREST_DATA=$tmp/data /backrest >/dev/null 2>&1 &
helper=$!
reply=$(json "$BACKREST_PASSWORD" | sed 's/^/{"value":/;s/$/}/' | curl -fsS --retry 30 --retry-delay 1 --retry-connrefused \
  -H 'Content-Type: application/json' --data-binary @- http://127.0.0.1:19898/v1.Authentication/HashPassword)
kill "$helper" && wait "$helper" 2>/dev/null || true
rm -rf "$tmp"
hash=$(sed -nE 's/.*"value": *"([A-Za-z0-9+\/=]+)".*/\1/p' <<<"$reply")
[ -n "$hash" ] || { echo "start.sh: Backrest gave no password hash" >&2; exit 1; }

# --no-lock: the drive is read-only here, and restic would retry its lock file for minutes.
cat > "$BACKREST_CONFIG" <<JSON
{"modno": 1, "version": 7, "instance": "homeserver",
 "repos": [{"id": "backup-drive", "uri": "/repo", "password": $(json "$BACKUP_STORE_PASSWORD"), "flags": ["--no-lock"],
            "prunePolicy": {"schedule": {"disabled": true}}, "checkPolicy": {"schedule": {"disabled": true}}}],
 "auth": {"users": [{"name": $(json "$BACKREST_USER"), "passwordBcrypt": "$hash"}]}}
JSON
unset BACKREST_PASSWORD BACKUP_STORE_PASSWORD
exec /docker-entrypoint /backrest
