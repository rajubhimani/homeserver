#!/usr/bin/env python3
"""homeserver.py — manage all homeserver services (Python port of homeserver.sh)

Usage:
  python homeserver.py <env> <up|down|restart|logs|update|backup|restore|snapshots|reset> <min|core|monitoring|daily|browser|office|automation-ai|extra|all|running|group:<name>|service...> [--profile <name>] [--no-backup] [--no-ml] [--no-wg] [--fresh] [--snapshot <ts>] [--with-config] [--yes]

  Any command targeting a tier keyword (min/core/monitoring/daily/browser/office/automation-ai/extra/all/running),
  'group:<name>', or a bare bundle name (e.g. 'browser') prints the exact
  resolved service list and asks for confirmation before acting — pass
  --yes/-y to skip the prompt (e.g. non-interactive/cron use). Naming
  explicit service(s) directly (e.g. 'up nextcloud vaultwarden') never
  prompts — you already said exactly what you want.
  Exception: 'reset' always asks (type 'reset'), even for named services,
  and refuses outright when stdin isn't a terminal unless --yes is given.
  python homeserver.py <env> -r <service...>   (shorthand for restart)
  python homeserver.py <env> up group:notes    start every service in category/subcategory
                                                'notes' (or any other group — see services.json's
                                                'category'/'subcategory' fields for valid names).
                                                Works with every action, same as min/core/all.
  python homeserver.py <env> precreate <min|core|all|service...> [--update]
                                                create containers without starting them, so a
                                                never-started service shows up as a stack in
                                                Portainer (auto-detected by its labels) and can be
                                                started from there later — skips anything that
                                                already has containers. Manual-tier services aren't
                                                included in 'all' here either — list them by name
                                                alongside 'all' if you want them too.
                                                --update: force-recreate containers that already
                                                exist (e.g. after an .env/compose edit) instead of
                                                skipping them — still refuses to touch a service
                                                that's currently running (use 'up' for that).
  python homeserver.py gc [--yes]              reclaim Docker disk space (prune + Windows VHDX compaction)
  python homeserver.py orphaned-volumes [service|all] [--yes]
                                                list/remove volumes not declared in a service's current compose.yml
  python homeserver.py status (or ps)          list every known service, tier by tier, marking which are running,
                                                plus every group and exactly which services 'group:<name>' resolves to
  python homeserver.py fix-network [--yes]     detect + recreate any running container left detached from the
                                                'homeserver' network (looks running/healthy but unreachable by
                                                everything else — a plain restart does not fix this)

Service tiers:
  min    — bare minimum to run the server (nginx-plain, landing; plus cloudflared, acme with ACCESS=internet)
  core   — full default stack, includes min. 'up core' bootstraps any of min
           NOT already running (idempotent otherwise); 'down core' stops
           ONLY core, min is left running — 'down all' is the only command
           that also stops min.
  monitoring — alerting, uptime, metrics and logs (ntfy, uptime-kuma,
           observability, dozzle); opt-in, NOT included by 'up core'. 'up
           monitoring' bootstraps any of min/core NOT already running, then
           starts monitoring; 'down monitoring' stops ONLY monitoring.
  daily  — apps used regularly but not core infra; opt-in, NOT included by
           'up core'. 'up daily' bootstraps any of min/core/monitoring NOT
           already running, then starts daily; 'down daily' stops ONLY daily,
           min/core/monitoring are left running. You flip this tier on/off
           yourself as needed.
  browser — the Browser Hub's remote browsers (firefox, chromium, brave,
           mullvad-browser, librewolf, zen, helium, chrome, edge, vivaldi);
           opt-in, same idiom as daily but bootstraps min/core/monitoring/daily first.
           'browser' is the tier keyword — it takes precedence over the
           same-named bundle; use 'group:browser' to act on just the
           browsers without the lower-tier cascade (e.g. restart/update).
  office — firm/business apps (calcom, listmonk, plane, vikunja, appflowy,
           stirling-pdf-lite, stirling-pdf); opt-in, same idiom as daily but
           bootstraps min/core/monitoring/daily/browser first.
  automation-ai — workflow/automation/AI apps (ollama, open-webui, n8n,
           airflow, temporal, dagster); opt-in, bootstraps
           min/core/monitoring/daily/browser/office first.
  extra  — everything else, opt-in (observability, paperless, erpnext, ...);
           bootstraps min/core/monitoring/daily/browser/office/automation-ai first.
  all    — core + monitoring + daily + browser + office + automation-ai + extra (everything)

  Every `down` target (a service, group, tier, or all) also stops containers
  from every optional Compose profile declared by the selected service.
  extra  — optional services, started with 'up all' or individually
  manual — never auto-started by any tier (VPN services, gitlab, stirling-pdf
           full) — start individually with 'up <service>'

IMPORTANT: When adding a new service —
  - Add to SERVICES_CORE if it should auto-start with 'up core'
  - Add to SERVICES_DAILY if it's used regularly but shouldn't auto-start
    with core — the user turns it on/off explicitly with 'up/down daily'
  - Add to SERVICES_BROWSER only if it's a Browser Hub member browser
  - Add to SERVICES_OFFICE/SERVICES_AUTOMATION_AI if it fits one of those
    opt-in groupings (firm/business apps, or workflow/automation/AI apps)
    instead of general-purpose daily
  - Add to SERVICES_EXTRA if it is optional/manual
  - Add to SERVICES_MANUAL if it duplicates another always-on service at much
    higher cost, or should only ever start deliberately (VPN)
  - That is all — 'up all' and 'down all' derive everything automatically

Backups: 'down' snapshots a service's named volumes + data dir into
service_data/backup/<service>/<timestamp>/ by default every time it stops —
pass --no-backup to skip. Snapshots beyond BACKUP_RETENTION (root .env,
default 5, -1 = unlimited) are auto-pruned, oldest first. 'restore' uses the
latest snapshot unless --snapshot <timestamp> is given; 'snapshots <service>'
lists what's available.

This is a pure functional port of homeserver.sh — same behavior, same CLI
shape. It exists to eliminate an entire class of bugs found running the
shell version through Git Bash/MSYS on Windows: MSYS auto-converts
POSIX-looking paths in both argv and environment variables before spawning
native Windows processes, which silently corrupted the DOCKER_SOCKET env var
and any docker exec/run argument containing a container-internal path (e.g.
/var/log/...). subprocess.run() with list-form args never goes through a
shell at all, so none of that applies here — no workarounds needed.
"""

from __future__ import annotations

import base64
import contextlib
import hashlib
import hmac
import io
import ipaddress
import json
import os
import re
import secrets
import shutil
import socket
import string
import subprocess
import sys
import tarfile
import tempfile
import time
from abc import ABC, abstractmethod
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from pathlib import Path

import stack as stacklib
import store as storelib

# ── Paths & config ──────────────────────────────────────────────────

BASE_DIR = Path(__file__).resolve().parent
# Every service's own directory (compose.yml, .env, etc.) lives under
# services/<name>/, one level deeper than the repo root — keeps the root
# itself to just this script, service_data/, docker/, kubernetes/, and docs.
SERVICES_DIR = BASE_DIR / "services"
# DATA_DIR (root .env, required) holds everything a service keeps:
#   data/<service>/                       live data, bind-mounted into containers (snapshotted)
#   cache/<service>/                      regenerable (never snapshotted)
#   db_dump/<service>/<YYYYMMDD-HHMMSS>/  logical dumps for 'dump'/'migrate'
# MEDIA_DIR (root .env, required) holds the big media folders: <service>/. BACKUP_ROOT (required) the snapshots.
# Set below, once the root .env is read.
LEGACY_DATA_DIR = BASE_DIR / "service_data"  # what every .env.example's ../../service_data/... means


def env_value(raw: str) -> str:
    """A .env value the way Docker Compose reads it: inside the quotes when quoted, else up to a ' #'
    comment. The Makefile's envget and kubernetes/generate.py follow the same rule (test_env_parsing.py),
    so make, these scripts and the containers never see different values."""
    v = raw.strip()
    if v[:1] in ("'", '"'):
        end = v.find(v[0], 1)
        if end > 0:
            return v[1:end]
    return re.split(r"\s+#", v, maxsplit=1)[0].rstrip()


def load_env_file(path: Path) -> dict[str, str]:
    """Minimal KEY=VALUE .env parser — comments, blank lines, quoted values (env_value)."""
    result: dict[str, str] = {}
    if not path.is_file():
        return result
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, val = line.partition("=")
        key = key.strip()
        val = val.strip()
        result[key] = env_value(val)
    return result


def _env_path(service: str, val: str) -> Path:
    """A path from services/<service>/.env the way Compose reads it: absolute, ~, or relative to the service folder."""
    p = Path(os.path.expanduser(val))
    return Path(os.path.normpath(p if p.is_absolute() else SERVICES_DIR / service / p))


def _under_data_dir(rel: Path) -> Path:
    """service_data/<rel> moved to where DATA_DIR/MEDIA_DIR say: data/ -> SERVICE_DATA_ROOT, media/ -> MEDIA_DIR,
    anything else (cache/, stacks/, ...) -> DATA_DIR."""
    head, *rest = rel.parts or (".",)
    if head == "data":
        return SERVICE_DATA_ROOT.joinpath(*rest)
    if head == "media":
        return MEDIA_DIR.joinpath(*rest)
    return DATA_DIR.joinpath(head, *rest)


def managed_path_keys(service: str) -> list[str]:
    """The service's path settings that follow DATA_DIR/MEDIA_DIR: DATA_ROOT, plus every key whose .env.example
    value is under ../../service_data/ (UPLOAD_LOCATION, MEDIA_ROOT, CACHE_ROOT, MODELS_ROOT, ...)."""
    example = load_env_file(SERVICES_DIR / service / ".env.example")
    keys = [k for k, v in example.items() if _env_path(service, v).is_relative_to(LEGACY_DATA_DIR)] if example else []
    return keys if "DATA_ROOT" in keys else ["DATA_ROOT", *keys]


def service_path(service: str, key: str) -> Path | None:
    """Where a service's path setting KEY lives on the host. A value in its .env that points somewhere else
    (absolute, ~, or relative to the service folder) wins. Empty, unset, or anywhere under the repo's
    service_data/ (every .env.example default) follows DATA_DIR/MEDIA_DIR, so existing .env files move with
    them. None when KEY isn't a path setting at all."""
    val = load_env_file(SERVICES_DIR / service / ".env").get(key, "").strip()
    if not val:
        val = load_env_file(SERVICES_DIR / service / ".env.example").get(key, "").strip()
        if not val:
            return None
    p = _env_path(service, val)
    return _under_data_dir(p.relative_to(LEGACY_DATA_DIR)) if p.is_relative_to(LEGACY_DATA_DIR) else p


_MOUNT_BELOW = re.compile(r"\$\{(\w+)[^}]*\}/([^:\s\"']+):")


def mounted_subfolders(service: str, compose_texts: list[str]) -> list[Path]:
    """Host folders a compose file bind-mounts below one of the service's path settings (${DATA_ROOT}/home:...).
    Docker creates a missing bind source as root, which an image running as uid 1000 then can't write (code-server
    crash-looped on its root-owned home); 'up' creates these as the host user first, as it does the roots. A source
    with a file extension (${DATA_ROOT}/cert.p12) is a file the user provides, so it is left alone."""
    keys = set(managed_path_keys(service))
    found: list[Path] = []
    for text in compose_texts:
        for key, rest in _MOUNT_BELOW.findall(text):
            if key not in keys or Path(rest).suffix:
                continue
            root = data_root_for(service) if key == "DATA_ROOT" else service_path(service, key)
            if root:
                found.append(root / rest)
    return found


def data_root_for(service: str) -> Path:
    """Where a service's DATA_ROOT lives on the host: a custom DATA_ROOT from its .env, else the automatic
    SERVICE_DATA_ROOT/<service>. Every caller (compose's DATA_ROOT, backup, restore, reset, mount check) goes
    through this, so a custom path is backed up and restored from where the data really is."""
    return service_path(service, "DATA_ROOT") or SERVICE_DATA_ROOT / service



def load_services_json(path: Path) -> dict:
    """services.json is the single source of truth for both tier membership
    (this file) and landing-page grouping (services/landing/index.html,
    fetched at page load) — one entry per service instead of two hand-synced
    lists. See the homeserver-add-service skill for the schema. Called at
    module load time, before the colored-output helpers below exist yet —
    plain stderr on failure, not error()/warn()."""
    if not path.is_file():
        print(f"{path} not found — this repo can't run without it (services/tiers are defined there).", file=sys.stderr)
        sys.exit(1)
    return json.loads(path.read_text(encoding="utf-8"))


_ROOT_ENV = load_env_file(BASE_DIR / ".env")


def root_path(root_env: dict[str, str], key: str) -> Path | None:
    """A folder from the root .env: absolute, ~, or relative to this repo. Unset or empty = None: never guessed."""
    val = root_env.get(key, "").strip()
    return Path(os.path.normpath(BASE_DIR / os.path.expanduser(val))) if val else None


# Where data, media and snapshots live: set by the user in the root .env, each one, or not at all (decided
# 2026-12-10). A guessed default once sent restore-host-config to the repo's service_data/ when the root .env was
# missing, where it reported "no snapshot" instead of "location unknown". None until set; every command that
# touches data checks paths_ready() first, and other tools use require_path().
PATH_KEYS = ("DATA_DIR", "MEDIA_DIR", "BACKUP_ROOT")
DATA_DIR = root_path(_ROOT_ENV, "DATA_DIR")
MEDIA_DIR = root_path(_ROOT_ENV, "MEDIA_DIR")
SERVICE_DATA_ROOT = DATA_DIR / "data" if DATA_DIR else None
DB_DUMP_ROOT = DATA_DIR / "db_dump" if DATA_DIR else None


class Access(StrEnum):
    """Who can reach this server (ACCESS in the root .env). It decides addresses and port binding, not which apps run."""

    LOCAL = "local"  # this machine only: http://<app>.localhost, every port on 127.0.0.1, no domain or internet needed
    HOME = "home"  # devices on the home network: https://<app>.<DOMAIN>, or http://<app>.local with DOMAIN=local
    PRIVATE = "private"  # the user's own devices through a VPN: https://<app>.<DOMAIN>, no tunnel
    INTERNET = "internet"  # the domain: https://<app>.<DOMAIN>, through the Cloudflare Tunnel (or the VPN)

    __repr__ = str.__repr__


def access_level(root_env: dict[str, str]) -> Access:
    """ACCESS from the root .env. Unset = internet: how every install worked before the setting existed.
    ValueError on an unknown value."""
    return Access(root_env.get("ACCESS", "").strip().lower() or Access.INTERNET)


try:
    ACCESS = access_level(_ROOT_ENV)
except ValueError:
    print(f"ACCESS={_ROOT_ENV.get('ACCESS')!r} in .env: use one of {', '.join(Access)}", file=sys.stderr)
    sys.exit(1)
LOCAL_ACCESS = ACCESS is Access.LOCAL
# Local apps live under *.localhost, which browsers resolve to this machine and trust without HTTPS.
DOMAIN = "localhost" if LOCAL_ACCESS else _ROOT_ENV.get("DOMAIN", "yourdomain.com")
LOCAL_NAMES = "local"  # DOMAIN=local: no domain of one's own, services/local-names answers for <app>.local


def plain_http(access: Access, domain: str) -> bool:
    """Whether apps are on plain http: on this machine, and with .local names, which can't have a certificate."""
    return access is Access.LOCAL or (access is Access.HOME and domain == LOCAL_NAMES)


PLAIN_HTTP = plain_http(ACCESS, DOMAIN)
# Whether the proxy, and only the proxy, also answers devices on the home network. Can go together with the VPN or
# the tunnel (HOME_NETWORK=on).
HOME_NETWORK = ACCESS is Access.HOME or (not LOCAL_ACCESS and _ROOT_ENV.get("HOME_NETWORK", "").strip().lower() == "on")
# The host port nginx-plain answers on. Local addresses carry it unless it is 80; the domain's never do (the tunnel
# reaches nginx-plain inside Docker).
PROXY_PORT = _ROOT_ENV.get("PROXY_PORT", "").strip() or ("80" if PLAIN_HTTP else "8180")
# Where home and VPN devices reach the proxy over https. Not 443 only where that port isn't allowed (rootless Podman).
HTTPS_PORT = _ROOT_ENV.get("HTTPS_PORT", "").strip() or "443"
if not (PROXY_PORT.isdigit() and 1 <= int(PROXY_PORT) <= 65535):
    print(f"PROXY_PORT={PROXY_PORT!r} in .env: needs a port number (1-65535)", file=sys.stderr)
    sys.exit(1)
if not (HTTPS_PORT.isdigit() and 1 <= int(HTTPS_PORT) <= 65535):
    print(f"HTTPS_PORT={HTTPS_PORT!r} in .env: needs a port number (1-65535)", file=sys.stderr)
    sys.exit(1)
URL_SCHEME = "http" if PLAIN_HTTP else "https"
URL_PORT = (f":{PROXY_PORT}" if PLAIN_HTTP and PROXY_PORT != "80"
            else f":{HTTPS_PORT}" if ACCESS in (Access.HOME, Access.PRIVATE) and not PLAIN_HTTP and HTTPS_PORT != "443" else "")
RUNTIME = _ROOT_ENV.get("RUNTIME", "docker")
RUNTIMES = {"docker": "Docker", "podman": "Podman"}
# Packs and unpacks volumes. The full name: Podman doesn't guess docker.io for a short one without a terminal.
HELPER_IMAGE = "docker.io/library/alpine:3.21"
# dev or prod for the commands that take no env argument (check-config, env, start, stop, add, remove, setup).
HOMESERVER_ENV_DEFAULT = "prod" if ACCESS is not Access.INTERNET else _ROOT_ENV.get("HOMESERVER_ENV") or "dev"
# WG_TUNNEL=off (root .env): this machine doesn't run the WireGuard VPN (a laptop/dev box next to the 24/7 server).
# wg-easy then behaves like a manual-tier service, prod never asks to start it, and services start without their
# 10.8.0.1 port mapping. Default on = the server's behaviour. Always off with ACCESS=local.
WG_TUNNEL = not LOCAL_ACCESS and _ROOT_ENV.get("WG_TUNNEL", "on").strip().lower() not in ("off", "false", "no", "0")
DOCKER_SOCKET = _ROOT_ENV.get("DOCKER_SOCKET", "/var/run/docker.sock")
# The 'homeserver' network's subnet is pinned, never left to Docker. The browser containers have fixed IPs
# inside it (compose: ipv4_address ${BROWSER_NET}.<n>, derived from this subnet below; the LAN-isolation rules
# in services/nginx-plain/browser-lan-block.sh read the live network). When the network was recreated without a
# subnet on 2026-10-05, Docker picked 172.19.0.0/16 instead of the old 172.18.0.0/16 and every browser failed to
# create ("no configured subnet contains IP address"). Set HOMESERVER_SUBNET in the root .env to change it.
HOMESERVER_SUBNET = _ROOT_ENV.get("HOMESERVER_SUBNET", "172.19.0.0/16")
# HOMESERVER_USERS (root .env): how many people use this server. Every compose.yml memory limit is sized for
# SIZING_BASELINE_USERS (a household). Above that, each container with a "per_user_memory" rate in
# services.json gets <compose limit> + rate x (users - baseline), through a throwaway override written by
# _sizing_override(). Below the baseline nothing shrinks: the compose limits are already the small-home size.
SIZING_BASELINE_USERS = 5
try:
    HOMESERVER_USERS = max(1, int(_ROOT_ENV.get("HOMESERVER_USERS", str(SIZING_BASELINE_USERS))))
except ValueError:
    print(f"HOMESERVER_USERS={_ROOT_ENV.get('HOMESERVER_USERS')!r} in .env: needs a whole number of users", file=sys.stderr)
    sys.exit(1)


def browser_net(subnet: str = HOMESERVER_SUBNET) -> str:
    """First three octets of the browsers' fixed-IP block: <a>.<b>.255, the top /24 of the pinned /16
    (a.b.255.240-250). compose_env injects it as BROWSER_NET."""
    import ipaddress
    net = ipaddress.ip_network(subnet)
    if net.version != 4 or net.prefixlen > 16:
        print(f"HOMESERVER_SUBNET={subnet}: needs an IPv4 subnet of /16 or larger (the browsers use its x.y.255.* block)", file=sys.stderr)
        sys.exit(1)
    a, b = net.network_address.packed[:2]
    return f"{a}.{b}.255"


def network_gateway(subnet: str = HOMESERVER_SUBNET) -> str:
    """The 'homeserver' network's first address. Podman answers the containers' DNS there (Docker: 127.0.0.11)."""
    import ipaddress
    return str(ipaddress.ip_network(subnet).network_address + 1)


# Snapshots to keep per service before auto-pruning the oldest; -1 = unlimited
BACKUP_RETENTION = int(_ROOT_ENV.get("BACKUP_RETENTION", "5"))
# reset-backup-<ts> folders (each reset's verified pre-wipe snapshot) to keep
# per service; they never count against BACKUP_RETENTION. -1 = unlimited.
RESET_BACKUP_RETENTION = int(_ROOT_ENV.get("RESET_BACKUP_RETENTION", "5"))
# Every service's snapshots: <BACKUP_ROOT>/<service>/<timestamp>/, reset-backup-*, and _host/.
BACKUP_ROOT = root_path(_ROOT_ENV, "BACKUP_ROOT")
# The backup drive (optional): a folder on another disk with every app's encrypted, incremental copies, photos
# included. `backups setup` sets both. Empty = not in use.
BACKUP_STORE = root_path(_ROOT_ENV, "BACKUP_STORE")
BACKUP_STORE_PASSWORD = _ROOT_ENV.get("BACKUP_STORE_PASSWORD", "").strip()
STORE_WEB_SERVICE = "backrest"  # the web page that shows what is on it


def missing_paths() -> list[str]:
    return [k for k in PATH_KEYS if globals()[k] is None]


def paths_ready() -> bool:
    """True when DATA_DIR, MEDIA_DIR and BACKUP_ROOT are all set; otherwise say which aren't, and how to get the
    root .env back if it was lost."""
    missing = missing_paths()
    if missing:
        error(f"{', '.join(missing)} not set in the root .env ({BASE_DIR / '.env'}): nothing is guessed")
        error("  set them there (see .env.example), or, if the .env was lost, bring it back from a backup:")
        error("  uv run homeserver.py restore-host-config --from <the folder your snapshots are in>")
    return not missing


def require_path(key: str) -> Path:
    """DATA_DIR, MEDIA_DIR or BACKUP_ROOT for a tool outside main() (kubernetes/): stops when it isn't set."""
    val = globals()[key]
    if val is None:
        sys.exit(f"{key} is not set in the root .env ({BASE_DIR / '.env'}): set it (see .env.example)")
    return val
# Config in snapshots: the git-ignored files of the repo under CONFIG_ROOT. A service's snapshot carries those under
# services/<service>/; the rest (root .env, kubernetes/.env, ...) goes in <BACKUP_ROOT>/_host/<ts>/. Unencrypted for
# now (decided 2026-12-09): archives are mode 600 in 700 folders. The host fixes' saved originals
# (/var/lib/homeserver-host/original) are left out on purpose: they're lost only with the OS, and a fresh OS has
# nothing to revert.
CONFIG_ROOT = BASE_DIR
HOST_SNAPSHOT = "_host"
CONFIG_MAX_BYTES = 5 * 1024 * 1024  # config is small; anything bigger is a stray log or dump, not a setting
CONFIG_SKIP_SUFFIXES = (".log",)
# 'subprocess' (default, zero extra deps) or 'python-on-whales' (optional —
# uv sync --extra docker-sdk) for typed exceptions/structured errors instead
# of parsed CLI text. Both call the same underlying docker/docker compose CLI
# — see DockerBackend below.
DOCKER_BACKEND_NAME = _ROOT_ENV.get("DOCKER_BACKEND", "subprocess")

# Only force DOCKER_HOST at the given socket path if it actually exists —
# true on native Linux and inside WSL with a Linux Docker/Podman daemon, but
# not on Windows: Docker Desktop for Windows has no /var/run/docker.sock
# outside a WSL distro, it uses its own named pipe. Skipping the override
# there lets docker/podman fall back to their default context.
os.environ["DOCKER_SOCKET"] = DOCKER_SOCKET
if os.path.exists(DOCKER_SOCKET):
    os.environ["DOCKER_HOST"] = f"unix://{DOCKER_SOCKET}"
    os.environ["CONTAINER_HOST"] = f"unix://{DOCKER_SOCKET}"

# ── Service tiers (additive: each tier builds on the previous) ─────
#
#   up min           = MIN
#   up core          = bootstrap any of MIN not already running, + CORE
#   up monitoring    = bootstrap any of MIN/CORE not already running, + MONITORING
#                      (opt-in — never implied by 'up core')
#   up daily         = bootstrap any of MIN/CORE/MONITORING not already running,
#                      + DAILY (opt-in — never implied by 'up monitoring')
#   up browser       = bootstrap any of MIN/CORE/MONITORING/DAILY not already
#                      running, + BROWSER (opt-in — never implied by 'up daily')
#   up office        = bootstrap any of MIN/CORE/MONITORING/DAILY/BROWSER not
#                      already running, + OFFICE (opt-in — never implied by 'up browser')
#   up automation-ai = bootstrap any of MIN/CORE/MONITORING/DAILY/BROWSER/OFFICE
#                      not already running, + AUTOMATION_AI (opt-in)
#   up extra         = bootstrap any of MIN/CORE/MONITORING/DAILY/BROWSER/OFFICE/
#                      AUTOMATION_AI not already running, + EXTRA (opt-in)
#   up all           = MIN + CORE + MONITORING + DAILY + BROWSER + OFFICE + AUTOMATION_AI + EXTRA,
#                      always (full cascade)
#
#   every down target  = selected services, reversed when tier/group/all;
#                        includes every Compose profile in each service
#
# 'up core'/'up daily' rely on do_up's own idempotency (plain `compose up -d`,
# no force_recreate) plus an explicit running-check (get_running_services())
# so an already-running lower tier is left untouched rather than re-listed —
# that running-check specifically avoids nginx-plain/landing's unconditional
# force-restart-on-every-up (see do_up) firing just because MIN was
# unconditionally bundled into the list.
#
# Derived from services.json (the single source of truth for tier membership
# AND landing-page grouping — see the homeserver-add-service skill) rather
# than hand-maintained here, so this file and the landing page can never
# drift out of sync with each other. Order is preserved from the JSON array,
# which is what actually matters (startup sequencing) — grouped by tier
# there for the same reason it was grouped here before.
#   - manual-only (SERVICES_MANUAL): never started by 'up min/core/all' (or
#     their down/restart/update/backup/restore equivalents) — start
#     individually with 'up <service>'. Currently gitlab/stirling-pdf,
#     each redundant with an always-on equivalent (forgejo,
#     stirling-pdf-lite) at meaningfully higher resource cost — see
#     each one's "tier" comment in services.json for specifics.

_SERVICES_DATA = load_services_json(BASE_DIR / "services.json")

# Landing-page entries can have a tier without being independently managed
# Compose stacks. For example, Firefly Importer is a card and container in
# Firefly's compose.yml, while Browser Hub is a virtual card for a bundle.
# Only entries with their own services/<slug>/ directory belong in lifecycle
# commands; the landing page still renders every entry from services.json.
def expose_needed(slug: str, access: Access, domain: str) -> bool:
    """Which of the "expose" services an access level needs: the tunnel, certificates, or .local names."""
    if slug == "cloudflared":
        return access is Access.INTERNET
    if slug == "local-names":
        return access is Access.HOME and domain == LOCAL_NAMES
    return not plain_http(access, domain)


def effective_tier(entry: dict) -> str | None:
    """The tier the lifecycle commands use: services.json's, except wg-easy is manual while WG_TUNNEL=off, and the
    "expose" services (tunnel, certificates, .local names) belong to min where ACCESS needs them, else manual."""
    if entry.get("tier") == "expose":
        return "min" if expose_needed(entry["slug"], ACCESS, DOMAIN) else "manual"
    if entry.get("slug") == "wg-easy" and not WG_TUNNEL:
        return "manual"
    return entry.get("tier")


def is_managed_service(entry: dict) -> bool:
    return bool(entry.get("tier")) and not entry.get("virtual") and (SERVICES_DIR / entry["slug"]).is_dir()


SERVICES_MIN = [s["slug"] for s in _SERVICES_DATA["services"] if effective_tier(s) == "min" and is_managed_service(s)]
SERVICES_CORE = [s["slug"] for s in _SERVICES_DATA["services"] if effective_tier(s) == "core" and is_managed_service(s)]
SERVICES_MONITORING = [s["slug"] for s in _SERVICES_DATA["services"] if effective_tier(s) == "monitoring" and is_managed_service(s)]
SERVICES_DAILY = [s["slug"] for s in _SERVICES_DATA["services"] if effective_tier(s) == "daily" and is_managed_service(s)]
SERVICES_BROWSER = [s["slug"] for s in _SERVICES_DATA["services"] if effective_tier(s) == "browser" and is_managed_service(s)]
SERVICES_OFFICE = [s["slug"] for s in _SERVICES_DATA["services"] if effective_tier(s) == "office" and is_managed_service(s)]
SERVICES_AUTOMATION_AI = [s["slug"] for s in _SERVICES_DATA["services"] if effective_tier(s) == "automation-ai" and is_managed_service(s)]
SERVICES_EXTRA = [s["slug"] for s in _SERVICES_DATA["services"] if effective_tier(s) == "extra" and is_managed_service(s)]
SERVICES_MANUAL = [s["slug"] for s in _SERVICES_DATA["services"] if effective_tier(s) == "manual" and is_managed_service(s)]

# category/subcategory -> ordered list of slugs, e.g. SERVICE_GROUPS["notes"]
# or SERVICE_GROUPS["productivity"] — powers 'up group:<name>' (and every
# other tier-aware action) the same way SERVICES_MIN/CORE/EXTRA do. Only
# entries with an independent tier are groupable — a group is something you
# can start/stop, and firefly-importer (no tier, rides along with firefly)
# isn't independently startable.
SERVICE_GROUPS: dict[str, list[str]] = {}
# category -> its subcategories (sorted), e.g. CATEGORY_SUBGROUPS["dev"] ==
# ["automation", "git", "identity", "tools"] — only dev/productivity split
# further; storage/system have no subcategory, so they're already the
# smallest group for those areas. Purely for 'status'/'ps' to render the
# category/subcategory nesting instead of one flat list.
CATEGORY_SUBGROUPS: dict[str, set[str]] = {}
for _s in _SERVICES_DATA["services"]:
    # Exclude landing-only cards too: group/status membership must contain
    # only independently startable services.
    if not is_managed_service(_s):
        continue
    for _key in ("category", "subcategory"):
        _val = _s.get(_key)
        if _val:
            SERVICE_GROUPS.setdefault(_val, []).append(_s["slug"])
    _cat, _sub = _s.get("category"), _s.get("subcategory")
    if _cat and _sub:
        CATEGORY_SUBGROUPS.setdefault(_cat, set()).add(_sub)
del _s, _key, _val, _cat, _sub

# "bundle" groups multiple independently-deployed service directories under
# one startable name — a hub-of-containers (Browser Hub's ten browser
# containers behind one shared login, see docs/services/browser-hub.md) that
# isn't a category/subcategory grouping. A member declares "bundle": "<hub
# slug>"; the hub's own (virtual) entry can declare "requires": [...] for
# extra infra it needs that isn't itself a member (nginx-plain, in that
# example). Fully data-driven — a future bundle needs zero changes here, just
# "bundle"/"requires" fields in services.json. BUNDLE_MEMBERS' keys double as
# the set of bare tokens ('up <bundle>', not 'up group:<bundle>') the CLI
# expands — see the bare-token handling below.
#
# "requires" is deliberately kept OUT of SERVICE_GROUPS/BUNDLE_MEMBERS and
# only spliced in for up-family actions (see the action check below) — never
# for down/restart/update/backup/restore/dump. nginx-plain is exactly why:
# it's shared infra for the WHOLE stack, not something 'browser' owns, so
# 'down browser' must never stop it just because 'up browser' needs it
# running. (Confirmed real incident: this bug shipped once and 'down
# browser' took nginx-plain down with it, before this split existed.)
BUNDLE_MEMBERS: dict[str, list[str]] = {}
BUNDLE_REQUIRES: dict[str, list[str]] = {}
for _s in _SERVICES_DATA["services"]:
    _bundle = _s.get("bundle")
    if _bundle:
        BUNDLE_MEMBERS.setdefault(_bundle, []).append(_s["slug"])
for _s in _SERVICES_DATA["services"]:
    if _s["slug"] in BUNDLE_MEMBERS:
        BUNDLE_REQUIRES[_s["slug"]] = _s.get("requires", [])
        SERVICE_GROUPS[_s["slug"]] = BUNDLE_MEMBERS[_s["slug"]]
del _s, _bundle

# nginx-plain and nginx (NPM) both bind to ports 80/443 — only one can run at
# a time. nginx-plain is the default (always in MIN). nginx (NPM) is
# manual-only — never auto-started by any tier. Starting either one
# automatically stops the other.
PROXY_STANDBY = "nginx"

# Timeout in seconds to wait for a service to become healthy
HEALTH_TIMEOUT = 180


def private_file_sh(path: str, folder: str) -> str:
    """Shell that makes a file a container just wrote mode 600, owned like `folder` (the host folder it sits in).
    Archives and dumps hold secrets; the container runs as root, and on rootless Podman root is the host user, so
    taking the folder's owner works for both."""
    # `path`/`folder` are code-made names (timestamps, Docker volume names), so plain '...' quoting is enough.
    # A refused chown (NFS root_squash, userns-remap) keeps root's 600 file rather than failing the backup.
    return f"{{ chown \"$(stat -c %u:%g '{folder}')\" '{path}' || true; }} && chmod 600 '{path}'"


def tar_to_backup_cmd(archive_name: str) -> str:
    """Shell for the throwaway alpine container that tars /from into /backup/<archive_name>. Written as
    <name>.part, read back with gzip -t, and only then renamed: a file under its final name is always a
    complete archive, and a failed run leaves nothing that looks like one (reset and restore trust names).
    The archive is mode 600 and owned by the snapshot folder's owner: it can hold database files and secrets."""
    part = f"/backup/{archive_name}.part"
    return (f"umask 077 && tar czf '{part}' -C /from . && gzip -t '{part}' && {private_file_sh(part, '/backup')}"
            f" && mv '{part}' '/backup/{archive_name}' || {{ rm -f '{part}'; exit 1; }}")


def write_private(path: Path, data: bytes) -> None:
    """Write a file only its owner can read (database dumps hold password hashes and app secrets)."""
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    if hasattr(os, "fchmod"):  # O_CREAT's mode only applies to a new file: tighten an existing one before writing
        os.fchmod(fd, 0o600)
    with os.fdopen(fd, "wb") as fh:
        fh.write(data)

# ── Output helpers ──────────────────────────────────────────────────

if sys.platform == "win32":
    # Enable ANSI/VT100 escape processing in legacy Windows consoles (no-op,
    # already on, in Windows Terminal/PowerShell 7/Git Bash). subprocess
    # (not os.system, which is soft-deprecated) triggering a console app is
    # the standard trick for this — there's no direct WinAPI call exposed
    # via stdlib, so this side effect is the accepted way to do it.
    subprocess.run("", shell=True)
    # Windows Python defaults console stdout/stderr to the system codepage
    # (cp1252 typically), not UTF-8 — the em-dashes and status glyphs used
    # throughout this script's output (— ▶ ✔ ✖ ⚠ ━) silently corrupt into
    # "�" otherwise, even though the terminal itself supports UTF-8 fine.
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")

GREEN = "\033[0;32m"
RED = "\033[0;31m"
YELLOW = "\033[1;33m"
CYAN = "\033[0;36m"
BOLD = "\033[1m"
RESET = "\033[0m"


def info(msg: str) -> None:
    print(f"{CYAN}▶ {msg}{RESET}")


def success(msg: str) -> None:
    print(f"{GREEN}✔ {msg}{RESET}")


def error(msg: str) -> None:
    print(f"{RED}✖ {msg}{RESET}")


def warn(msg: str) -> None:
    print(f"{YELLOW}⚠ {msg}{RESET}")


def header(msg: str) -> None:
    print(f"\n{BOLD}{msg}{RESET}\n")


# ── Docker backend abstraction ──────────────────────────────────────
#
# Two implementations of the same interface: SubprocessBackend (default, zero
# extra dependencies, calls `docker`/`docker compose` via subprocess and
# parses their text output) and PythonOnWhalesBackend (optional — pip package
# python-on-whales, itself still a wrapper around the same docker/docker
# compose CLI, but raises typed exceptions with structured .stderr/.return_code
# instead of leaving the caller to parse raw text). Select with DOCKER_BACKEND
# in the root .env. Everything above this line (do_up, do_down, etc.) talks
# only to the BACKEND instance, never to subprocess/docker directly.


def _healthcheck_seconds(hc: dict | None) -> dict:
    """Docker's .Config.Healthcheck (durations in ns, 0 = unset) -> seconds
    with Docker's documented defaults applied. {} when there's no check."""
    if not hc or not hc.get("Test") or hc["Test"][0] == "NONE":
        return {}
    ns = 1_000_000_000
    return {
        "interval": (hc.get("Interval") or 30 * ns) / ns,
        "timeout": (hc.get("Timeout") or 30 * ns) / ns,
        "start_period": (hc.get("StartPeriod") or 0) / ns,
        "retries": hc.get("Retries") or 3,
    }


class DockerBackend(ABC):
    @abstractmethod
    def compose_up(
        self, files: list[Path], env: dict[str, str], profile: str | None,
        force_recreate: bool = False, exclude: list[str] | None = None, only: list[str] | None = None,
    ) -> tuple[bool, str]:
        """Returns (success, combined stdout+stderr) — the caller inspects the
        text for port-conflict/Podman-quirk patterns regardless of backend.
        exclude: container names to scale to 0 (started normally otherwise) —
        e.g. immich-ml's --no-ml, see do_up. only: start just these container
        names instead of the whole project — e.g. do_migrate standing up a
        fresh <service>-db alone before the app container touches it."""

    @abstractmethod
    def db_pg_dump(self, container: str, user: str, db: str) -> tuple[bool, bytes, str]:
        """Runs pg_dump -F c (custom format) inside container, captured directly
        via subprocess rather than writing to a container-internal path — see
        do_dump for why (Windows/Git-Bash MSYS path-mangling on POSIX-looking
        container paths). Returns (success, dump_bytes, stderr_text)."""

    @abstractmethod
    def db_pg_restore(self, container: str, user: str, db: str, dump: bytes) -> tuple[bool, str]:
        """Streams dump_bytes into pg_restore inside container. Returns
        (success, stderr_text)."""

    @abstractmethod
    def db_pg_dumpall_roles(self, container: str, user: str) -> tuple[bool, bytes, str]:
        """Runs pg_dumpall --roles-only inside container — captures CREATE
        ROLE definitions (with passwords), which a per-database pg_dump never
        does since roles are cluster-wide, not database-scoped. Returns
        (success, sql_bytes, stderr_text)."""

    @abstractmethod
    def db_psql_apply(self, container: str, user: str, db: str, sql: bytes) -> tuple[bool, str]:
        """Streams plain SQL into psql inside container (no ON_ERROR_STOP —
        used for the roles dump above, where 'role already exists' for
        roles the fresh cluster's own initdb already created is expected
        and harmless). Returns (success, stderr_text)."""

    @abstractmethod
    def db_exec(
        self, container: str, cmd: list[str], input: bytes | None = None, env: dict[str, str] | None = None,
    ) -> tuple[bool, bytes, str]:
        """docker exec [-i] [-e K=V ...] container cmd..., stdin from input,
        stdout captured as bytes. The shared-db helpers (provision_shared_db,
        shared-db dump/restore) build psql/mariadb/mariadb-dump commands on
        top of this; env carries credentials (e.g. MYSQL_PWD) so they never
        appear in the process list. Returns (success, stdout_bytes,
        stderr_text)."""

    @abstractmethod
    def compose_create(
        self, files: list[Path], env: dict[str, str], profile: str | None, force_recreate: bool = False,
    ) -> tuple[bool, str]:
        """docker compose create — makes containers (pulls images, wires
        networks/volumes) without starting them. Used by 'precreate' so a
        service becomes visible/startable from Portainer's own UI without
        actually running it yet. force_recreate: used by 'precreate --update'
        to rebuild containers that already exist (e.g. after an .env change)
        instead of leaving their stale config in place. Returns (success,
        combined output)."""

    @abstractmethod
    def compose_down(self, files: list[Path], env: dict[str, str], profile: str | None) -> bool: ...

    @abstractmethod
    def compose_pull(self, files: list[Path], env: dict[str, str]) -> bool: ...

    @abstractmethod
    def compose_logs_follow(self, files: list[Path], env: dict[str, str]) -> None: ...

    @abstractmethod
    def compose_config(self, files: list[Path], env: dict[str, str]) -> dict: ...

    @abstractmethod
    def running_container_names(self) -> list[str]: ...

    @abstractmethod
    def all_container_names(self) -> list[str]: ...

    @abstractmethod
    def container_status(self, name: str) -> str | None:
        """'running', 'exited', 'dead', 'created', etc. — None if not found."""

    @abstractmethod
    def container_health(self, name: str) -> str:
        """'healthy', 'unhealthy', 'starting', or 'none' (no HEALTHCHECK defined)."""

    @abstractmethod
    def container_healthcheck(self, name: str) -> dict:
        """The container's effective healthcheck settings in seconds:
        {"interval", "timeout", "start_period", "retries"} — from compose or
        the image's own HEALTHCHECK, with Docker's defaults (30s/30s/0s/3)
        where unset. {} if the container has no healthcheck or doesn't exist.
        wait_healthy uses it to wait as long as Docker itself would before
        calling a container unhealthy."""

    @abstractmethod
    def container_info(self, name: str) -> dict:
        """network_mode (HostConfig.NetworkMode), networks (list of network
        names currently in NetworkSettings.Networks — empty means the
        container has no live network endpoint, the detached/stale-network
        symptom this stack hit twice: a container created before the
        'homeserver' network was recreated during the 2026-09-04 IPv6-lockdown
        work kept running but could no longer be reached by anything else on
        it, see find_stale_network_containers), plus the compose labels
        needed to recreate it the same way it was originally started
        (compose_project, compose_service, config_files — a list of the
        compose file paths recorded on com.docker.compose.project.config_files).
        Returns {} if the container doesn't exist."""

    @abstractmethod
    def volumes_for_project(self, project: str) -> list[str]: ...

    @abstractmethod
    def volume_exists(self, name: str) -> bool: ...

    @abstractmethod
    def volume_create(self, name: str) -> None: ...

    @abstractmethod
    def volume_remove(self, name: str) -> bool: ...

    @abstractmethod
    def network_exists(self, name: str) -> bool: ...

    @abstractmethod
    def network_create(self, name: str, subnet: str | None = None) -> None: ...

    @abstractmethod
    def network_subnets(self, name: str) -> list[str]:
        """The subnets of an existing network ([] if it has none or doesn't exist)."""

    @abstractmethod
    def tar_volume_to(self, volume: str, dest_dir: Path, archive_name: str) -> bool:
        """Tar a named volume's contents into dest_dir/archive_name via a throwaway container."""

    @abstractmethod
    def tar_dir_to(self, host_dir: Path, dest_dir: Path, archive_name: str) -> bool: ...

    @abstractmethod
    def untar_into_volume(self, volume: str, archive_path: Path) -> bool:
        """Clear the volume (if it has contents) and extract archive_path into it."""

    @abstractmethod
    def untar_into_dir(self, archive_path: Path, dest_dir: Path) -> bool:
        """Clear dest_dir (if it has contents) and extract archive_path into
        it -- same contract as untar_into_volume. Restoring an older snapshot
        must always leave dest_dir as an exact copy of the snapshot, never a
        merge with whatever was already there: for a WAL-based store
        (Prometheus, Loki) a merge produces a directory holding segments from
        two different points in the WAL's history, which the engine reads as
        corruption ("segments are not sequential") rather than just stale
        data. Confirmed as the root cause of a real incident against this
        stack's own observability service data."""

    @abstractmethod
    def archive_paths(self, mounts: dict[Path, str], members: list[str], excludes: list[str], dest_file: Path) -> tuple[bool, str]:
        """tar+gzip `members` (paths relative to /src inside a throwaway root
        container, where each mounts[host_path] is bind-mounted read-only at
        /src/<name>) into dest_file. Root so container-owned files (root, or
        an app's own uid) are readable — a host-user tar would silently skip
        them. excludes are tar --exclude patterns. Used by `archive`.
        Returns (success, stderr_text)."""

    @abstractmethod
    def restic(self, args: list[str], mounts: list[storelib.Mount], password: str, on_line: Callable[[str], None] | None = None) -> tuple[int, bytes, str]:
        """Run restic in a throwaway root container on the repository mounted at storelib.REPO_MOUNT. Root, so
        files owned by an app's own uid are readable and get their owner back. on_line gets each output line as it
        comes (progress of a long backup). Returns (exit code, stdout, stderr)."""

    @abstractmethod
    def remove_dir(self, host_dir: Path) -> bool:
        """Delete host_dir entirely through a throwaway container running as
        root. Containers create files under service_data/data/<service> as
        root or their own uid, so a plain shutil.rmtree from homeserver.py
        (running as the host user) fails with Permission denied — the bug
        that broke the first 'reset' run on 2026-10-02. Mounts the parent and
        removes the child, so the directory itself goes too."""

    @abstractmethod
    def system_prune(self) -> tuple[bool, str]:
        """docker system prune -a --volumes -f — removes every unused image,
        stopped container, and unnamed/anonymous volume on the whole Docker
        host, not just this stack. Returns (success, combined output)."""

    @abstractmethod
    def builder_prune(self) -> tuple[bool, str]:
        """docker builder prune -a -f — clears the build cache. Returns
        (success, combined output)."""


class SubprocessBackend(DockerBackend):
    # run_restic is shared with the other backend: python-on-whales' run() can't separate the exit code, stdout as
    # bytes and live lines.
    def _run(self, args: list[str], env: dict[str, str] | None = None, capture: bool = True) -> subprocess.CompletedProcess:
        return subprocess.run(
            [RUNTIME] + args, env=env,
            capture_output=capture, text=True if capture else None,
        )

    def _compose_args(self, files: list[Path], profile: str | None) -> list[str]:
        args = ["compose"]
        for f in files:
            args += ["-f", str(f)]
        if profile:
            args += ["--profile", profile]
        return args

    def compose_up(self, files, env, profile, force_recreate=False, exclude=None, only=None):
        args = self._compose_args(files, profile) + ["up", "-d"]
        if force_recreate:
            args.append("--force-recreate")
        for name in exclude or []:
            args += ["--scale", f"{name}=0"]
        if only:
            args += list(only)
        proc = self._run(args, env=env)
        return proc.returncode == 0, (proc.stdout or "") + (proc.stderr or "")

    def db_pg_dump(self, container, user, db):
        # Bytes mode (not _run's text=True) — custom-format dumps are binary.
        proc = subprocess.run(
            [RUNTIME, "exec", container, "pg_dump", "-U", user, "-d", db, "-F", "c"],
            capture_output=True,
        )
        return proc.returncode == 0, proc.stdout, (proc.stderr or b"").decode(errors="replace")

    def db_pg_restore(self, container, user, db, dump):
        # --clean --if-exists: the target is always a container we just
        # created for this migration, so drop-then-recreate is safe even
        # when the image's own docker-entrypoint-initdb.d/ already bootstrapped
        # a schema (e.g. guacamole's 01-schema.sql) before the restore runs.
        # --no-owner only (deliberately NOT --no-privileges): the dump's
        # captured GRANT statements are exactly what a secondary role (e.g.
        # Nextcloud's own ad-hoc 'oc_admin', not the connecting POSTGRES_USER)
        # needs on these objects — stripping them left oc_admin able to log
        # in (roles dump/apply handles that) but with zero table privileges.
        # This only works because roles are applied *before* this restore
        # runs (see do_migrate) — do that first or these GRANTs fail on a
        # role that doesn't exist yet.
        proc = subprocess.run(
            [
                RUNTIME, "exec", "-i", container, "pg_restore", "-U", user, "-d", db,
                "--no-owner", "--clean", "--if-exists",
            ],
            input=dump, capture_output=True,
        )
        return proc.returncode == 0, (proc.stderr or b"").decode(errors="replace")

    def db_pg_dumpall_roles(self, container, user):
        proc = subprocess.run(
            [RUNTIME, "exec", container, "pg_dumpall", "-U", user, "--roles-only"],
            capture_output=True,
        )
        return proc.returncode == 0, proc.stdout, (proc.stderr or b"").decode(errors="replace")

    def db_psql_apply(self, container, user, db, sql):
        # No ON_ERROR_STOP: 'role already exists' for roles the fresh
        # cluster's own initdb/POSTGRES_USER already created is expected —
        # psql skips the failing statement and keeps applying the rest.
        proc = subprocess.run(
            [RUNTIME, "exec", "-i", container, "psql", "-U", user, "-d", db],
            input=sql, capture_output=True,
        )
        return proc.returncode == 0, (proc.stderr or b"").decode(errors="replace")

    def db_exec(self, container, cmd, input=None, env=None):
        args = [RUNTIME, "exec"]
        if input is not None:
            args.append("-i")
        # '-e NAME' (no '=value') makes docker copy the value from this
        # process's environment, so secrets never appear in the docker exec
        # argv on the host (visible to anyone running ps).
        run_env = None
        if env:
            run_env = {**os.environ, **env}
            for k in env:
                args += ["-e", k]
        proc = subprocess.run(args + [container] + list(cmd), input=input, capture_output=True, env=run_env)
        return proc.returncode == 0, proc.stdout, (proc.stderr or b"").decode(errors="replace")

    def compose_create(self, files, env, profile, force_recreate=False):
        args = self._compose_args(files, profile) + ["create"]
        if force_recreate:
            args.append("--force-recreate")
        proc = self._run(args, env=env)
        return proc.returncode == 0, (proc.stdout or "") + (proc.stderr or "")

    def compose_down(self, files, env, profile):
        proc = self._run(self._compose_args(files, profile) + ["down"], env=env)
        return proc.returncode == 0

    def compose_pull(self, files, env):
        proc = self._run(self._compose_args(files, None) + ["pull"], env=env)
        return proc.returncode == 0

    def compose_config(self, files, env):
        proc = self._run(self._compose_args(files, None) + ["config", "--format", "json"], env=env)
        try:
            return json.loads(proc.stdout) if proc.returncode == 0 else {}
        except ValueError:
            return {}

    def compose_logs_follow(self, files, env):
        subprocess.run([RUNTIME] + self._compose_args(files, None) + ["logs", "-f"], env=env)

    def running_container_names(self) -> list[str]:
        proc = self._run(["ps", "--format", "{{.Names}}"])
        return [n for n in proc.stdout.splitlines() if n]

    def all_container_names(self) -> list[str]:
        proc = self._run(["ps", "-a", "--format", "{{.Names}}"])
        return [n for n in proc.stdout.splitlines() if n]

    def container_status(self, name: str) -> str | None:
        proc = self._run(["inspect", "--format={{.State.Status}}", name])
        out = proc.stdout.strip()
        return out or None

    def container_health(self, name: str) -> str:
        proc = self._run(
            ["inspect", "--format={{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}", name]
        )
        return proc.stdout.strip() or "none"

    def container_healthcheck(self, name: str) -> dict:
        proc = self._run(["inspect", "--format={{json .Config.Healthcheck}}", name])
        try:
            hc = json.loads(proc.stdout.strip() or "null")
        except json.JSONDecodeError:
            return {}
        return _healthcheck_seconds(hc)

    def container_info(self, name: str) -> dict:
        fmt = (
            '{"network_mode":{{json .HostConfig.NetworkMode}},'
            '"networks":{{json .NetworkSettings.Networks}},'
            '"compose_project":{{json (index .Config.Labels "com.docker.compose.project")}},'
            '"compose_service":{{json (index .Config.Labels "com.docker.compose.service")}},'
            '"config_files":{{json (index .Config.Labels "com.docker.compose.project.config_files")}}}'
        )
        proc = self._run(["inspect", f"--format={fmt}", name])
        if proc.returncode != 0 or not proc.stdout.strip():
            return {}
        try:
            raw = json.loads(proc.stdout.strip())
        except json.JSONDecodeError:
            return {}
        config_files = raw.get("config_files") or ""
        return {
            "network_mode": raw.get("network_mode") or "",
            "networks": list((raw.get("networks") or {}).keys()),
            "compose_project": raw.get("compose_project") or "",
            "compose_service": raw.get("compose_service") or "",
            "config_files": config_files.split(",") if config_files else [],
        }

    def volumes_for_project(self, project: str) -> list[str]:
        # Match by Compose's own naming convention (<project>_<volume-name>)
        # rather than the com.docker.compose.project label — volumes created
        # manually (e.g. during a bind-mount-to-named-volume migration) never
        # get that label even after a real `compose up`, which silently
        # dropped them from backups. The naming convention is guaranteed
        # regardless of how the volume was created.
        proc = self._run(["volume", "ls", "-q"])
        prefix = f"{project}_"
        return [v for v in proc.stdout.splitlines() if v.startswith(prefix)]

    def volume_exists(self, name: str) -> bool:
        return self._run(["volume", "inspect", name]).returncode == 0

    def volume_create(self, name: str) -> None:
        self._run(["volume", "create", name])

    def volume_remove(self, name: str) -> bool:
        return self._run(["volume", "rm", name]).returncode == 0

    def network_exists(self, name: str) -> bool:
        return self._run(["network", "inspect", name]).returncode == 0

    def network_create(self, name: str, subnet: str | None = None) -> None:
        self._run(["network", "create"] + (["--subnet", subnet] if subnet else []) + [name])

    def network_subnets(self, name: str) -> list[str]:
        r = self._run(["network", "inspect", name, "--format", "{{range .IPAM.Config}}{{.Subnet}} {{end}}"])
        return r.stdout.split() if r.returncode == 0 else []

    def tar_volume_to(self, volume: str, dest_dir: Path, archive_name: str) -> bool:
        args = [
            "run", "--rm", "-v", f"{volume}:/from:ro", "-v", f"{dest_dir}:/backup", HELPER_IMAGE,
            "sh", "-c", tar_to_backup_cmd(archive_name),
        ]
        return self._run(args).returncode == 0

    def tar_dir_to(self, host_dir: Path, dest_dir: Path, archive_name: str) -> bool:
        args = [
            "run", "--rm", "-v", f"{host_dir}:/from:ro", "-v", f"{dest_dir}:/backup", HELPER_IMAGE,
            "sh", "-c", tar_to_backup_cmd(archive_name),
        ]
        return self._run(args).returncode == 0

    def untar_into_volume(self, volume: str, archive_path: Path) -> bool:
        args = [
            "run", "--rm", "-v", f"{volume}:/to", "-v", f"{archive_path.parent}:/backup", HELPER_IMAGE,
            "sh", "-c", f"find /to -mindepth 1 -delete; tar xzf /backup/{archive_path.name} -C /to",
        ]
        return self._run(args).returncode == 0

    def untar_into_dir(self, archive_path: Path, dest_dir: Path) -> bool:
        dest_dir.mkdir(parents=True, exist_ok=True)
        args = [
            "run", "--rm", "-v", f"{dest_dir}:/to", "-v", f"{archive_path.parent}:/backup", HELPER_IMAGE,
            "sh", "-c", f"find /to -mindepth 1 -delete; tar xzf /backup/{archive_path.name} -C /to",
        ]
        return self._run(args).returncode == 0

    def archive_paths(self, mounts, members, excludes, dest_file):
        # Raw subprocess in both backends: the member list goes in on stdin,
        # which python-on-whales' run() doesn't expose.
        args = [RUNTIME, "run", "--rm", "-i"]
        for host, name in mounts.items():
            args += ["-v", f"{Path(host).resolve()}:/src/{name}:ro"]
        args += ["-v", f"{dest_file.parent.resolve()}:/out", HELPER_IMAGE, "sh", "-c",
                 "umask 077 && cd /src && tar " + " ".join(f"--exclude='{e}'" for e in excludes)
                 + f" -cf - -T - | gzip -1 > '/out/{dest_file.name}'"
                 + f" && {private_file_sh(f'/out/{dest_file.name}', '/out')}"]
        proc = subprocess.run(args, input="\n".join(members).encode(), capture_output=True)
        return proc.returncode == 0, (proc.stderr or b"").decode(errors="replace")

    def restic(self, args, mounts, password, on_line=None):
        return run_restic(args, mounts, password, on_line)

    def remove_dir(self, host_dir: Path) -> bool:
        host_dir = host_dir.resolve()
        if not host_dir.exists():
            return True
        args = ["run", "--rm", "-v", f"{host_dir.parent}:/parent", HELPER_IMAGE, "rm", "-rf", f"/parent/{host_dir.name}"]
        return self._run(args).returncode == 0 and not host_dir.exists()

    def system_prune(self) -> tuple[bool, str]:
        proc = self._run(["system", "prune", "-a", "--volumes", "-f"])
        return proc.returncode == 0, (proc.stdout or "") + (proc.stderr or "")

    def builder_prune(self) -> tuple[bool, str]:
        proc = self._run(["builder", "prune", "-a", "-f"])
        return proc.returncode == 0, (proc.stdout or "") + (proc.stderr or "")


def run_restic(args: list[str], mounts: list[storelib.Mount], password: str,
               on_line: Callable[[str], None] | None = None) -> tuple[int, bytes, str]:
    cmd = [RUNTIME, "run", "--rm", "--network", "none", "--hostname", storelib.HOSTNAME,
           "-e", "RESTIC_PASSWORD", "-e", f"RESTIC_REPOSITORY={storelib.REPO_MOUNT}", "-e", "RESTIC_PROGRESS_FPS=0.2",
           "-v", f"{storelib.CACHE_VOLUME}:/root/.cache/restic"]
    if RUNTIME == "podman":
        cmd += ["--security-opt", "label=disable"]  # SELinux: the same reason as _without_selinux_labels
    for m in mounts:
        cmd += ["-v", m.arg()]
    # '-e RESTIC_PASSWORD' without a value: taken from this process's environment, never visible in `ps`.
    env = {**os.environ, "RESTIC_PASSWORD": password}
    if on_line is None:
        proc = subprocess.run([*cmd, storelib.IMAGE, *args], capture_output=True, env=env)
        return proc.returncode, proc.stdout, (proc.stderr or b"").decode(errors="replace")
    kept: list[bytes] = []
    with tempfile.TemporaryFile() as err:  # not a pipe: a full one would block restic while we read its output
        with subprocess.Popen([*cmd, storelib.IMAGE, *args], stdout=subprocess.PIPE, stderr=err, env=env) as live:
            for raw in live.stdout:
                kept = [*kept[-20:], raw]
                on_line(raw.decode(errors="replace"))
        err.seek(0)
        return live.returncode, b"".join(kept), err.read().decode(errors="replace")


class PythonOnWhalesBackend(DockerBackend):
    """Same operations as SubprocessBackend, routed through python-on-whales
    for typed exceptions (DockerException: .stderr, .return_code,
    .docker_command) instead of parsed CLI text — still calls the same
    underlying docker/docker compose CLI under the hood."""

    def __init__(self):
        from python_on_whales import DockerClient  # noqa: PLC0415 (optional dep, imported lazily)
        self._DockerClient = DockerClient
        self._docker = DockerClient(client_type=RUNTIME if RUNTIME in ("docker", "podman") else "docker")

    def _client(self, files: list[Path] | None = None, profile: str | None = None):
        return self._DockerClient(
            client_type=RUNTIME if RUNTIME in ("docker", "podman") else "docker",
            compose_files=files or [],
            compose_profiles=[profile] if profile else [],
        )

    @staticmethod
    @contextlib.contextmanager
    def _env(env: dict[str, str] | None):
        if not env:
            yield
            return
        old = dict(os.environ)
        os.environ.clear()
        os.environ.update(env)
        try:
            yield
        finally:
            os.environ.clear()
            os.environ.update(old)

    def compose_up(self, files, env, profile, force_recreate=False, exclude=None, only=None):
        from python_on_whales.exceptions import DockerException  # noqa: PLC0415
        client = self._client(files, profile)
        scales = {name: 0 for name in exclude} if exclude else None
        try:
            with self._env(env):
                client.compose.up(detach=True, force_recreate=force_recreate, wait=False, scales=scales, services=only)
            return True, ""
        except DockerException as e:
            out = f"{e.stderr or ''}\n{e.stdout or ''}"
            return False, out

    def db_pg_dump(self, container, user, db):
        # Raw subprocess rather than python-on-whales here — this backend's
        # main value (typed compose exceptions) doesn't apply to a plain
        # binary-stdio docker exec, and both backends ending up identical
        # for this one primitive is fine (see DockerBackend docstring).
        proc = subprocess.run(
            [RUNTIME, "exec", container, "pg_dump", "-U", user, "-d", db, "-F", "c"],
            capture_output=True,
        )
        return proc.returncode == 0, proc.stdout, (proc.stderr or b"").decode(errors="replace")

    def db_pg_restore(self, container, user, db, dump):
        # --clean --if-exists: the target is always a container we just
        # created for this migration, so drop-then-recreate is safe even
        # when the image's own docker-entrypoint-initdb.d/ already bootstrapped
        # a schema (e.g. guacamole's 01-schema.sql) before the restore runs.
        # --no-owner only (deliberately NOT --no-privileges): the dump's
        # captured GRANT statements are exactly what a secondary role (e.g.
        # Nextcloud's own ad-hoc 'oc_admin', not the connecting POSTGRES_USER)
        # needs on these objects — stripping them left oc_admin able to log
        # in (roles dump/apply handles that) but with zero table privileges.
        # This only works because roles are applied *before* this restore
        # runs (see do_migrate) — do that first or these GRANTs fail on a
        # role that doesn't exist yet.
        proc = subprocess.run(
            [
                RUNTIME, "exec", "-i", container, "pg_restore", "-U", user, "-d", db,
                "--no-owner", "--clean", "--if-exists",
            ],
            input=dump, capture_output=True,
        )
        return proc.returncode == 0, (proc.stderr or b"").decode(errors="replace")

    def db_pg_dumpall_roles(self, container, user):
        proc = subprocess.run(
            [RUNTIME, "exec", container, "pg_dumpall", "-U", user, "--roles-only"],
            capture_output=True,
        )
        return proc.returncode == 0, proc.stdout, (proc.stderr or b"").decode(errors="replace")

    def db_psql_apply(self, container, user, db, sql):
        # No ON_ERROR_STOP: 'role already exists' for roles the fresh
        # cluster's own initdb/POSTGRES_USER already created is expected —
        # psql skips the failing statement and keeps applying the rest.
        proc = subprocess.run(
            [RUNTIME, "exec", "-i", container, "psql", "-U", user, "-d", db],
            input=sql, capture_output=True,
        )
        return proc.returncode == 0, (proc.stderr or b"").decode(errors="replace")

    def db_exec(self, container, cmd, input=None, env=None):
        args = [RUNTIME, "exec"]
        if input is not None:
            args.append("-i")
        # '-e NAME' (no '=value') makes docker copy the value from this
        # process's environment, so secrets never appear in the docker exec
        # argv on the host (visible to anyone running ps).
        run_env = None
        if env:
            run_env = {**os.environ, **env}
            for k in env:
                args += ["-e", k]
        proc = subprocess.run(args + [container] + list(cmd), input=input, capture_output=True, env=run_env)
        return proc.returncode == 0, proc.stdout, (proc.stderr or b"").decode(errors="replace")

    def compose_create(self, files, env, profile, force_recreate=False):
        from python_on_whales.exceptions import DockerException  # noqa: PLC0415
        client = self._client(files, profile)
        try:
            with self._env(env):
                client.compose.create(force_recreate=force_recreate)
            return True, ""
        except DockerException as e:
            out = f"{e.stderr or ''}\n{e.stdout or ''}"
            return False, out

    def compose_down(self, files, env, profile):
        from python_on_whales.exceptions import DockerException  # noqa: PLC0415
        client = self._client(files, profile)
        try:
            with self._env(env):
                client.compose.down()
            return True
        except DockerException as e:
            error(f"  compose down failed: {e.stderr or e}")
            return False

    def compose_pull(self, files, env):
        from python_on_whales.exceptions import DockerException  # noqa: PLC0415
        client = self._client(files, None)
        try:
            with self._env(env):
                client.compose.pull()
            return True
        except DockerException as e:
            error(f"  pull failed: {e.stderr or e}")
            return False

    def compose_config(self, files, env):
        from python_on_whales.exceptions import DockerException  # noqa: PLC0415
        client = self._client(files, None)
        try:
            with self._env(env):
                return client.compose.config(return_json=True)
        except DockerException:
            return {}

    def compose_logs_follow(self, files, env):
        client = self._client(files, None)
        with self._env(env):
            for _, line in client.compose.logs(follow=True, stream=True):
                print(line)

    def running_container_names(self) -> list[str]:
        return [c.name for c in self._docker.ps()]

    def all_container_names(self) -> list[str]:
        return [c.name for c in self._docker.ps(all=True)]

    def container_status(self, name: str) -> str | None:
        try:
            c = self._docker.container.inspect(name)
            return c.state.status
        except Exception:
            return None

    def container_health(self, name: str) -> str:
        try:
            c = self._docker.container.inspect(name)
            if c.state.health is None:
                return "none"
            return c.state.health.status or "none"
        except Exception:
            return "none"

    def container_healthcheck(self, name: str) -> dict:
        # Raw inspect JSON rather than python-on-whales' model, which renames
        # and type-converts these fields differently across versions.
        proc = subprocess.run([RUNTIME, "inspect", "--format={{json .Config.Healthcheck}}", name], capture_output=True, text=True)
        try:
            hc = json.loads(proc.stdout.strip() or "null")
        except json.JSONDecodeError:
            return {}
        return _healthcheck_seconds(hc)

    def container_info(self, name: str) -> dict:
        try:
            c = self._docker.container.inspect(name)
            labels = c.config.labels or {}
            config_files = labels.get("com.docker.compose.project.config_files") or ""
            return {
                "network_mode": c.host_config.network_mode or "",
                "networks": list((c.network_settings.networks or {}).keys()),
                "compose_project": labels.get("com.docker.compose.project") or "",
                "compose_service": labels.get("com.docker.compose.service") or "",
                "config_files": config_files.split(",") if config_files else [],
            }
        except Exception:
            return {}

    def volumes_for_project(self, project: str) -> list[str]:
        # Match by Compose's own naming convention (<project>_<volume-name>)
        # rather than the com.docker.compose.project label — see the
        # matching comment in SubprocessBackend for why.
        prefix = f"{project}_"
        return [v.name for v in self._docker.volume.list() if v.name.startswith(prefix)]

    def volume_exists(self, name: str) -> bool:
        return self._docker.volume.exists(name)

    def volume_create(self, name: str) -> None:
        self._docker.volume.create(name)

    def volume_remove(self, name: str) -> bool:
        try:
            self._docker.volume.remove(name)
            return True
        except Exception:
            return False

    def network_exists(self, name: str) -> bool:
        return self._docker.network.exists(name)

    def network_create(self, name: str, subnet: str | None = None) -> None:
        self._docker.network.create(name, **({"subnet": [subnet]} if subnet else {}))

    def network_subnets(self, name: str) -> list[str]:
        try:
            return [c["Subnet"] for c in (self._docker.network.inspect(name).ipam.config or []) if c.get("Subnet")]
        except Exception:
            return []

    def tar_volume_to(self, volume: str, dest_dir: Path, archive_name: str) -> bool:
        try:
            self._docker.run(
                HELPER_IMAGE, ["sh", "-c", tar_to_backup_cmd(archive_name)],
                volumes=[(volume, "/from", "ro"), (dest_dir, "/backup")],
                remove=True,
            )
            return True
        except Exception as e:
            error(f"  {e}")
            return False

    def tar_dir_to(self, host_dir: Path, dest_dir: Path, archive_name: str) -> bool:
        try:
            self._docker.run(
                HELPER_IMAGE, ["sh", "-c", tar_to_backup_cmd(archive_name)],
                volumes=[(host_dir, "/from", "ro"), (dest_dir, "/backup")],
                remove=True,
            )
            return True
        except Exception as e:
            error(f"  {e}")
            return False

    def untar_into_volume(self, volume: str, archive_path: Path) -> bool:
        try:
            self._docker.run(
                HELPER_IMAGE,
                ["sh", "-c", f"find /to -mindepth 1 -delete; tar xzf /backup/{archive_path.name} -C /to"],
                volumes=[(volume, "/to"), (archive_path.parent, "/backup")],
                remove=True,
            )
            return True
        except Exception as e:
            error(f"  {e}")
            return False

    def untar_into_dir(self, archive_path: Path, dest_dir: Path) -> bool:
        dest_dir.mkdir(parents=True, exist_ok=True)
        try:
            self._docker.run(
                HELPER_IMAGE,
                ["sh", "-c", f"find /to -mindepth 1 -delete; tar xzf /backup/{archive_path.name} -C /to"],
                volumes=[(dest_dir, "/to"), (archive_path.parent, "/backup")],
                remove=True,
            )
            return True
        except Exception as e:
            error(f"  {e}")
            return False

    def archive_paths(self, mounts, members, excludes, dest_file):
        # Raw subprocess in both backends: the member list goes in on stdin,
        # which python-on-whales' run() doesn't expose.
        args = [RUNTIME, "run", "--rm", "-i"]
        for host, name in mounts.items():
            args += ["-v", f"{Path(host).resolve()}:/src/{name}:ro"]
        args += ["-v", f"{dest_file.parent.resolve()}:/out", HELPER_IMAGE, "sh", "-c",
                 "umask 077 && cd /src && tar " + " ".join(f"--exclude='{e}'" for e in excludes)
                 + f" -cf - -T - | gzip -1 > '/out/{dest_file.name}'"
                 + f" && {private_file_sh(f'/out/{dest_file.name}', '/out')}"]
        proc = subprocess.run(args, input="\n".join(members).encode(), capture_output=True)
        return proc.returncode == 0, (proc.stderr or b"").decode(errors="replace")

    def restic(self, args, mounts, password, on_line=None):
        return run_restic(args, mounts, password, on_line)

    def remove_dir(self, host_dir: Path) -> bool:
        host_dir = host_dir.resolve()
        if not host_dir.exists():
            return True
        try:
            self._docker.run(
                HELPER_IMAGE,
                ["rm", "-rf", f"/parent/{host_dir.name}"],
                volumes=[(host_dir.parent, "/parent")],
                remove=True,
            )
        except Exception as e:
            error(f"  {e}")
            return False
        return not host_dir.exists()

    def system_prune(self) -> tuple[bool, str]:
        # Raw subprocess rather than python-on-whales here — same reasoning
        # as db_pg_dump above: this backend's main value (typed compose
        # exceptions) doesn't apply to a one-shot prune command.
        proc = subprocess.run([RUNTIME, "system", "prune", "-a", "--volumes", "-f"], capture_output=True, text=True)
        return proc.returncode == 0, (proc.stdout or "") + (proc.stderr or "")

    def builder_prune(self) -> tuple[bool, str]:
        proc = subprocess.run([RUNTIME, "builder", "prune", "-a", "-f"], capture_output=True, text=True)
        return proc.returncode == 0, (proc.stdout or "") + (proc.stderr or "")


def create_backend() -> DockerBackend:
    if DOCKER_BACKEND_NAME == "python-on-whales":
        try:
            return PythonOnWhalesBackend()
        except ImportError:
            warn(
                "DOCKER_BACKEND=python-on-whales but the package isn't installed "
                "(uv sync --extra docker-sdk) — falling back to subprocess."
            )
            return SubprocessBackend()
    return SubprocessBackend()


BACKEND: DockerBackend = create_backend()


# ── Helpers ──────────────────────────────────────────────────────────


def base_file(service: str) -> str:
    return "docker-compose.yml" if service == "landing" else "compose.yml"


def is_valid_service(service: str) -> bool:
    return service in (
        SERVICES_MIN
        + SERVICES_CORE
        + SERVICES_MONITORING
        + SERVICES_DAILY
        + SERVICES_BROWSER
        + SERVICES_OFFICE
        + SERVICES_AUTOMATION_AI
        + SERVICES_EXTRA
        + SERVICES_MANUAL
        + [PROXY_STANDBY]
        # Shared DB servers: valid for logs/snapshots/backup/restore by name;
        # normally started/stopped automatically (see Shared databases).
        + list(SHARED_DB_SERVICES.values())
    )


def declared_volumes(service: str) -> set[str]:
    """Top-level named volumes declared in services/<service>/compose.yml's
    own `volumes:` block (the base file only — env overrides never add
    volumes in this repo's convention). Regex-based rather than a real YAML
    parser, matching this project's pure-stdlib rule (see pyproject.toml) — good
    enough for this repo's consistently 2-space-indented compose files."""
    path = SERVICES_DIR / service / base_file(service)
    if not path.is_file():
        return set()
    text = path.read_text(encoding="utf-8", errors="replace")
    m = re.search(r"^volumes:[ \t]*$(.*?)(?=^\S|\Z)", text, re.M | re.S)
    if not m:
        return set()
    return {
        dm.group(1)
        for line in m.group(1).splitlines()
        if (dm := re.match(r"^ {2}([a-zA-Z0-9_-]+):", line))
    }


def find_orphaned_volumes(service: str) -> list[str]:
    """Docker volumes matching <service>_* that exist on this host but
    aren't declared in the service's current compose.yml — leftover from a
    prior image/volume-name change (see docs/08-maintenance.md's firefly
    example: postgres:18.4 -> postgres:18.4-alpine renamed the volume too,
    orphaning the old one, which then rode along silently in every backup)."""
    declared = declared_volumes(service)
    prefix = f"{service}_"
    orphans = []
    for v in BACKEND.volumes_for_project(service):
        short = v[len(prefix):] if v.startswith(prefix) else v
        if short not in declared:
            orphans.append(v)
    return orphans


def compose_files(service: str, env: str) -> list[Path]:
    d = SERVICES_DIR / service
    if ACCESS is not Access.INTERNET:
        env = "prod"  # dev publishes every app's port on every interface; here only the proxy may answer others
    files = [d / base_file(service)]
    env_file = d / f"compose.{env}.yml"
    if env_file.is_file():
        files.append(env_file)
    if RUNTIME == "podman":
        podman_file = d / "compose.podman.yml"  # only what really differs (nginx-plain's DNS address)
        if podman_file.is_file():
            files.append(podman_file)
        if labels := _without_selinux_labels(service, files):
            files.append(labels)
    sizing = _sizing_override(service, files)
    if sizing:
        files.append(sizing)
    if service == "nginx-plain" and (ports := proxy_ports()):
        path = Path(tempfile.gettempdir()) / "homeserver-proxy-ports.yml"
        path.write_text("services:\n  nginx-plain:\n    ports: !override\n" + "".join(f'      - "{p}"\n' for p in ports))
        files.append(path)
    if env == "prod" and (not WG_TUNNEL or (NO_WG_START and not wg_tunnel_up() and not nonlocal_bind_enabled())):
        no_wg = _without_tunnel_ports(service, files)
        if no_wg:
            files.append(no_wg)
    return files


def memory_mib(value) -> int | None:
    """A Compose memory value in MiB, rounded up: '512M', '2G', '1536m', '2gb', or plain bytes (the form
    'compose config --format json' prints). None when it isn't a literal size (e.g. an unresolved ${VAR})."""
    m = re.fullmatch(r"(\d+(?:\.\d+)?)\s*([kmg]?)i?b?", str(value).strip().lower())
    if not m:
        return None
    mib = float(m.group(1)) * {"": 1 / 2**20, "k": 1 / 1024, "m": 1, "g": 1024}[m.group(2)]
    return int(-(-mib // 1))


def scaled_memory(base, rate, users: int, baseline: int = SIZING_BASELINE_USERS) -> int | None:
    """Memory limit in MiB for `users` people: the compose limit (sized for `baseline`) plus `rate` per extra
    user, rounded up to a 64 MiB step. Never below the compose limit. None if either value isn't a size."""
    b, r = memory_mib(base), memory_mib(rate)
    if b is None or r is None:
        return None
    total = b + r * max(0, users - baseline)
    return -(-total // 64) * 64 if total > b else b


def _sizing_override(service: str, files: list[Path]) -> Path | None:
    """HOMESERVER_USERS is above the household baseline: write a throwaway override that raises the memory
    limit of each container listed in the service's services.json "per_user_memory" (see scaled_memory).
    Containers without a rate keep their compose limit — their load doesn't grow with users (caches,
    one-shot helpers, single-user apps). None when nothing changes."""
    rates = (_SERVICES_BY_SLUG.get(service) or {}).get("per_user_memory") or {}
    if HOMESERVER_USERS <= SIZING_BASELINE_USERS or not rates:
        return None
    services = BACKEND.compose_config(files, {**os.environ, **compose_env(service)}).get("services", {})
    lines, raised = ["services:"], []
    for name, rate in rates.items():
        svc = services.get(name) or {}
        base = ((svc.get("deploy") or {}).get("resources") or {}).get("limits", {}).get("memory") or svc.get("mem_limit")
        new = scaled_memory(base, rate, HOMESERVER_USERS) if base else None
        if new is None or new == memory_mib(base):
            continue
        lines += [f"  {name}:", "    deploy:", "      resources:", "        limits:", f"          memory: {new}M"]
        raised.append(f"{name} {new}M")
    if not raised:
        return None
    path = Path(tempfile.gettempdir()) / f"homeserver-sizing-{service}.yml"
    path.write_text("\n".join(lines) + "\n")
    info(f"HOMESERVER_USERS={HOMESERVER_USERS}: {service} memory limits raised: {', '.join(raised)}")
    return path


def _without_selinux_labels(service: str, files: list[Path]) -> Path | None:
    """Podman on a system with SELinux (Fedora) keeps containers out of the user's own folders, which every app here
    mounts. A throwaway override turns that off for every container of the service, so none can be forgotten."""
    services = BACKEND.compose_config(files, {**os.environ, **compose_env(service)}).get("services", {})
    if not services:
        return None
    path = Path(tempfile.gettempdir()) / f"homeserver-podman-{service}.yml"
    path.write_text("services:\n" + "".join(f"  {name}:\n    security_opt:\n      - label=disable\n" for name in services))
    return path


def proxy_ports() -> list[str]:
    """Where the proxy answers, when that isn't just what its compose files say: also the home network, and https on
    the VPN's address. 0.0.0.0 and not this machine's own address, which can change and would then stop the proxy
    from starting; it leaves IPv6 out, where home devices often have a public address."""
    if LOCAL_ACCESS or (ACCESS is Access.INTERNET and not HOME_NETWORK):
        return []
    if PLAIN_HTTP:
        return [f"0.0.0.0:{PROXY_PORT}:80"]
    ports = [f"127.0.0.1:{PROXY_PORT}:80", f"10.8.0.1:{PROXY_PORT}:80"]
    if HTTPS_PORT != "8443":
        ports += ["127.0.0.1:8443:443", "10.8.0.1:8443:443"]
    return [*ports, f"{'0.0.0.0' if HOME_NETWORK else '10.8.0.1'}:{HTTPS_PORT}:443"]


def _without_tunnel_ports(service: str, files: list[Path]) -> Path | None:
    """wg-easy is off and 10.8.0.1 can't be bound: write a throwaway override
    that drops every 10.8.0.1 port mapping (the 127.0.0.1 ones stay), so the
    service still starts. Compose appends port lists across files, hence the
    '!override' tag. None when there is nothing to drop or compose can't tell."""
    services = BACKEND.compose_config(files, {**os.environ, **compose_env(service)}).get("services", {})
    lines, dropped = ["services:"], 0
    for name, svc in services.items():
        ports = svc.get("ports") or []
        keep = [p for p in ports if p.get("host_ip") != "10.8.0.1"]
        if len(keep) == len(ports):
            continue
        dropped += len(ports) - len(keep)
        lines.append(f"  {name}:")
        lines.append("    ports: !override" + ("" if keep else " []"))
        for p in keep:
            lines.append(f'      - "{p["host_ip"]}:{p["published"]}:{p["target"]}/{p.get("protocol", "tcp")}"'
                         if p.get("host_ip") else f'      - "{p["published"]}:{p["target"]}/{p.get("protocol", "tcp")}"')
    if not dropped:
        return None
    path = Path(tempfile.gettempdir()) / f"homeserver-no-wg-{service}.yml"
    path.write_text("\n".join(lines) + "\n")
    if ACCESS is Access.INTERNET or WG_TUNNEL:  # otherwise nobody expects the tunnel: nothing to report
        info(f"{'WG_TUNNEL=off' if not WG_TUNNEL else 'wg-easy is off'}: {service} starts without its 10.8.0.1 port mapping(s)")
    return path


def compose_files_all(service: str) -> list[Path]:
    d = SERVICES_DIR / service
    files = [d / base_file(service)]
    for e in ("dev", "prod"):
        f = d / f"compose.{e}.yml"
        if f.is_file():
            files.append(f)
    if RUNTIME == "podman":
        podman_file = d / "compose.podman.yml"
        if podman_file.is_file():
            files.append(podman_file)
    return files


def compose_env(service: str) -> dict[str, str]:
    env = dict(os.environ)
    # Every path setting, resolved: the shell env wins over the service's .env in Compose's interpolation.
    for key in managed_path_keys(service):
        if (p := service_path(service, key)) is not None:
            env[key] = str(p)
    env["DATA_ROOT"] = str(data_root_for(service))
    env["DATA_DIR"] = str(DATA_DIR)
    env["MEDIA_DIR"] = str(MEDIA_DIR)
    env["DOMAIN"] = DOMAIN
    env["URL_SCHEME"] = URL_SCHEME
    env["URL_PORT"] = URL_PORT
    env["PROXY_PORT"] = PROXY_PORT
    env["HTTPS_PORT"] = HTTPS_PORT
    env["HOMESERVER_SUBNET"] = HOMESERVER_SUBNET
    env["BROWSER_NET"] = browser_net()
    env["HOMESERVER_GATEWAY"] = network_gateway()
    if service == STORE_WEB_SERVICE:  # no other app gets to see the key to every app's data
        env["BACKUP_STORE"] = str(BACKUP_STORE or "")
        env["BACKUP_STORE_PASSWORD"] = BACKUP_STORE_PASSWORD
    return env


# ── Shortcuts: <server>/immich opens Immich ─────────────────────────


def app_url(entry: dict) -> str:
    """Where a landing-page app opens, e.g. http://immich.localhost/ or https://browser.example.org/firefox/."""
    path = entry.get("path", "").strip("/")
    return f"{URL_SCHEME}://{entry.get('sub') or entry['slug']}.{DOMAIN}{URL_PORT}/{path + '/' if path else ''}"


def shortcut_urls() -> dict[str, str]:
    """Shortcut name -> the app's own address: every app on the landing page by its slug, plus its friendly
    "shortcuts" in services.json. A redirect, not a sub-path: Immich and others can't run under one."""
    apps = [s for s in _SERVICES_DATA["services"] if s.get("category")]
    return {name: app_url(s) for s in apps for name in (s["slug"], *s.get("shortcuts", ()))}


def write_shortcuts() -> None:
    """The map nginx-plain's bare-domain block reads ($shortcut_url). Not on the internet: any other path opens the landing page."""
    lines = ["# Written by homeserver.py from services.json at every nginx-plain start"]
    if ACCESS is not Access.INTERNET:
        lines.append(f'default "{URL_SCHEME}://status.{DOMAIN}{URL_PORT}/";')
    lines += [f'"~*^/{re.escape(name)}/?$" "{url}";' for name, url in shortcut_urls().items()]
    path = data_root_for("nginx-plain") / "shortcuts" / "shortcuts.map"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def local_port_taken(port: int) -> bool:
    """Whether something already answers on 127.0.0.1:<port>."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(1)
        return s.connect_ex(("127.0.0.1", port)) == 0


def stop_proxy_conflict(service: str, env: str) -> None:
    if service == "nginx-plain":
        conflict = "nginx"
    elif service == "nginx":
        conflict = "nginx-plain"
    else:
        return
    names = BACKEND.running_container_names()
    if any(re.match(rf"^{re.escape(conflict)}(-|$)", n) and not n.startswith(f"{service}-") and n != service for n in names):
        warn(f"Stopping {conflict} — only one proxy can run at a time...")
        do_down(conflict, env, None, no_backup=True)
        print()


def get_running_services() -> list[str]:
    names = BACKEND.running_container_names()
    result = []
    for svc in (
        SERVICES_MIN
        + SERVICES_CORE
        + SERVICES_MONITORING
        + SERVICES_DAILY
        + SERVICES_BROWSER
        + SERVICES_OFFICE
        + SERVICES_AUTOMATION_AI
        + SERVICES_EXTRA
        + SERVICES_MANUAL
    ):
        if any(re.match(rf"^{re.escape(svc)}(-|$)", n) for n in names):
            result.append(svc)
    return result


# ── Shared databases (above-CORE services only) ─────────────────────
#
# Services above CORE that declare "shared_db" in services.json keep their
# database inside one shared server per engine (services/shared-postgres,
# services/shared-mariadb) instead of their own <service>-db container. CORE
# and MIN keep per-service databases. See docs/services/shared-postgres.md.
#
# Lifecycle is reference-counted at the CLI layer (main()), never inside
# do_up/do_down: do_backup, do_restore, do_up and stop_proxy_conflict all call
# do_down internally, so counting there would bounce the shared server in the
# middle of an unrelated operation. Starting is safe from anywhere (it's
# idempotent), so do_up also ensures the server for the auto-restore path;
# only stopping is counted, in release_shared_dbs() after a 'down'.
#
# The shared servers' tier ("shared") is in none of the SERVICES_* lists, so
# 'up all'/'down all', tier keywords, groups and 'status' tiers never treat
# them as ordinary services.

SHARED_DB_SERVICES = {"postgres": "shared-postgres", "mariadb": "shared-mariadb"}
_SERVICES_BY_SLUG = {s["slug"]: s for s in _SERVICES_DATA["services"]}


def shared_db_external(service: str) -> str | None:
    """The outside database host a "shared_db" app is pointed at, or None.
    Every shared_db app reads its database host from DB_HOST in its own .env
    (default: the shared server's container name). Any other value, e.g. an
    RDS / Azure / Cloud SQL endpoint, means the database lives outside this
    stack. See docs/10-new-services.md "Managed-cloud parity"."""
    spec = _SERVICES_BY_SLUG.get(service, {}).get("shared_db")
    if not spec:
        return None
    host = load_env_file(SERVICES_DIR / service / ".env").get("DB_HOST", "").strip()
    return host if host and host != SHARED_DB_SERVICES[spec["engine"]] else None


def shared_db_creds(service: str) -> dict | None:
    """Resolve a service's "shared_db" spec into concrete values. Spec values
    are key names in services/<service>/.env, or '=literal' for values the
    app hard-codes (e.g. penpot's db/user). Returns None if the service
    doesn't use a shared database, and also when its DB_HOST points outside
    the stack (shared_db_external). Every caller already treats None as "no
    shared server": nothing is started, provisioned, counted, dumped,
    restored or dropped for it."""
    spec = _SERVICES_BY_SLUG.get(service, {}).get("shared_db")
    if not spec or shared_db_external(service):
        return None
    env_vals = load_env_file(SERVICES_DIR / service / ".env")

    def resolve(key: str) -> str:
        return key[1:] if key.startswith("=") else env_vals.get(key, "")

    return {
        "engine": spec["engine"],
        "container": SHARED_DB_SERVICES[spec["engine"]],
        "db": resolve(spec["db"]),
        "user": resolve(spec["user"]),
        "password": resolve(spec["password"]),
        "extra_dbs": list(spec.get("extra_dbs", [])),
    }


def shared_admin(engine: str) -> tuple[str, str]:
    """(admin user, admin password) for a shared server, from its own .env."""
    env_vals = load_env_file(SERVICES_DIR / SHARED_DB_SERVICES[engine] / ".env")
    if engine == "postgres":
        return env_vals.get("POSTGRES_USER", "postgres"), env_vals.get("POSTGRES_PASSWORD", "")
    return "root", env_vals.get("MARIADB_ROOT_PASSWORD", "")


def _pg_ident(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _sql_literal(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def _my_ident(name: str) -> str:
    return "`" + name.replace("`", "``") + "`"


def shared_sql(engine: str, sql: str, db: str | None = None) -> tuple[bool, str, str]:
    """Run SQL (sent on stdin, so passwords never hit argv) as the shared
    server's admin. Returns (success, stdout, stderr)."""
    container = SHARED_DB_SERVICES[engine]
    user, password = shared_admin(engine)
    if engine == "postgres":
        cmd = ["psql", "-v", "ON_ERROR_STOP=1", "-tA", "-U", user, "-d", db or "postgres"]
        ok, out, err = BACKEND.db_exec(container, cmd, input=sql.encode())
    else:
        cmd = ["mariadb", "-N", "-B", "-u", user] + ([db] if db else [])
        ok, out, err = BACKEND.db_exec(container, cmd, input=sql.encode(), env={"MYSQL_PWD": password})
    return ok, out.decode(errors="replace"), err


def shared_db_exists(service: str) -> bool:
    c = shared_db_creds(service)
    if not c or BACKEND.container_status(c["container"]) != "running":
        return False
    if c["engine"] == "postgres":
        ok, out, _ = shared_sql("postgres", f"SELECT 1 FROM pg_database WHERE datname = {_sql_literal(c['db'])};")
    else:
        ok, out, _ = shared_sql("mariadb", f"SHOW DATABASES LIKE {_sql_literal(c['db'])};")
    return ok and bool(out.strip())


def ensure_shared_db(engine: str, env: str) -> bool:
    """Start the shared server for engine if it isn't already running."""
    container = SHARED_DB_SERVICES[engine]
    if BACKEND.container_status(container) == "running" and BACKEND.container_health(container) == "healthy":
        return True
    info(f"Starting shared database {container} (needed by services above CORE)...")
    return do_up(container, env, None)


def provision_shared_db(service: str) -> bool:
    """Idempotently create the service's role/user and database(s) on its
    shared server, owned by that role — what each per-service
    postgres-init/init.sh used to do on its own container. Also resets the
    password to whatever the service's .env says, so editing .env is
    enough to rotate it."""
    c = shared_db_creds(service)
    if not c:
        return True
    if not (c["db"] and c["user"] and c["password"]):
        error(f"{service}: shared_db spec in services.json didn't resolve a db/user/password from services/{service}/.env")
        return False

    dbs = [c["db"]] + c["extra_dbs"]
    if c["engine"] == "postgres":
        role, pw = _pg_ident(c["user"]), _sql_literal(c["password"])
        ok, _, err = shared_sql("postgres", f"""
            DO $$ BEGIN
              IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = {_sql_literal(c['user'])}) THEN
                CREATE ROLE {role} LOGIN PASSWORD {pw};
              ELSE
                ALTER ROLE {role} WITH LOGIN PASSWORD {pw};
              END IF;
            END $$;""")
        if not ok:
            error(f"{service}: couldn't create role {c['user']}: {err.strip()}")
            return False
        for db in dbs:
            ok, out, err = shared_sql("postgres", f"SELECT 1 FROM pg_database WHERE datname = {_sql_literal(db)};")
            if ok and not out.strip():
                # CREATE DATABASE can't run inside a DO block/transaction.
                ok, _, err = shared_sql("postgres", f"CREATE DATABASE {_pg_ident(db)} OWNER {role};")
            if ok:
                # Postgres grants CONNECT/TEMP on every new database to
                # PUBLIC, so without this any app's role could open any other
                # app's database (its tables stay unreadable, but it could
                # still connect and see the schema). Lock it to its owner.
                ok, _, err = shared_sql("postgres", f"REVOKE ALL ON DATABASE {_pg_ident(db)} FROM PUBLIC;")
            if ok:
                # Postgres 15+ no longer lets non-owners create objects in
                # public, so hand the schema to the app's role.
                ok, _, err = shared_sql("postgres", f"ALTER SCHEMA public OWNER TO {role}; GRANT ALL ON SCHEMA public TO {role};", db=db)
            if not ok:
                error(f"{service}: couldn't create database {db}: {err.strip()}")
                return False
    else:
        user, pw = _sql_literal(c["user"]), _sql_literal(c["password"])
        stmts = [f"CREATE USER IF NOT EXISTS {user}@'%' IDENTIFIED BY {pw};", f"ALTER USER {user}@'%' IDENTIFIED BY {pw};"]
        for db in dbs:
            stmts.append(f"CREATE DATABASE IF NOT EXISTS {_my_ident(db)} CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;")
            stmts.append(f"GRANT ALL PRIVILEGES ON {_my_ident(db)}.* TO {user}@'%';")
        stmts.append("FLUSH PRIVILEGES;")
        ok, _, err = shared_sql("mariadb", "\n".join(stmts))
        if not ok:
            error(f"{service}: couldn't create database/user on shared-mariadb: {err.strip()}")
            return False
    return True


def shared_db_ready(service: str, env: str, provision: bool = True) -> bool:
    """Called by every function that can start an app (do_up, do_update,
    do_restart, do_restore): start the app's shared server if needed, then
    provision its database. No-op for services without "shared_db". Safe to
    call from anywhere — starting is idempotent; only stopping is
    reference-counted (release_shared_dbs, from main())."""
    if not shared_cache_ready(service, env, provision):
        return False
    ext = shared_db_external(service)
    if ext:
        info(f"{service}: database on outside host {ext} (DB_HOST) — shared server not used")
        return True
    c = shared_db_creds(service)
    if not c:
        return True
    if not ensure_shared_db(c["engine"], env):
        error(f"{c['container']} failed to start — {service} can't come up without it")
        return False
    return provision_shared_db(service) if provision else True


def release_shared_dbs(env: str) -> None:
    """After a 'down': stop each shared server no running service still uses."""
    running = get_running_services()
    for engine, container in SHARED_DB_SERVICES.items():
        if BACKEND.container_status(container) != "running":
            continue
        users = [s for s in running if (c := shared_db_creds(s)) and c["engine"] == engine]
        if users:
            info(f"{container} stays up — still used by: {', '.join(users)}")
            continue
        info(f"No running service uses {container} any more — stopping it...")
        do_down(container, env, None)


def dump_shared_db(service: str, dest_dir: Path, ts: str) -> bool:
    """Logical dump of the service's own database(s) on its shared server into
    dest_dir — the per-app part of a snapshot (a volume tar of the shared
    server would hold every app's data at once). Postgres: one custom-format
    file per database; MariaDB: one SQL file per database. True only when
    every database was dumped."""
    c = shared_db_creds(service)
    if not c or BACKEND.container_status(c["container"]) != "running":
        if c:
            error(f"  {c['container']} isn't running: {service}'s database can't be dumped")
        return False
    admin_user, admin_pw = shared_admin(c["engine"])
    all_ok = True
    for db in [c["db"]] + c["extra_dbs"]:
        if c["engine"] == "postgres":
            ok, data, err = BACKEND.db_pg_dump(c["container"], admin_user, db)
            fname = f"{service}_shareddb_{db}_{ts}.dump"
        else:
            ok, data, err = BACKEND.db_exec(
                c["container"],
                ["mariadb-dump", "-u", admin_user, "--single-transaction", "--routines", "--triggers", db],
                env={"MYSQL_PWD": admin_pw},
            )
            fname = f"{service}_shareddb_{db}_{ts}.sql"
        if not ok:
            error(f"  failed to dump {db} from {c['container']}: {err.strip()}")
            all_ok = False
            continue
        part = dest_dir / f"{fname}.part"   # same rule as the tars: only a complete file gets the real name
        write_private(part, data)
        part.rename(dest_dir / fname)
        shown = dest_dir.relative_to(BASE_DIR) if dest_dir.is_relative_to(BASE_DIR) else dest_dir
        success(f"  {c['container']}/{db} -> {shown}/{fname}")
    return all_ok


def restore_shared_db(service: str, snap_dir: Path) -> bool:
    """Replace the service's database(s) on its shared server with the dumps
    in snap_dir: drop, re-provision (fresh empty db owned by the app's role),
    then load. The app must be stopped (do_restore guarantees this)."""
    c = shared_db_creds(service)
    files = sorted(snap_dir.glob(f"{service}_shareddb_*"))
    if not c or not files:
        return True
    admin_user, admin_pw = shared_admin(c["engine"])
    ok = True
    for db in [c["db"]] + c["extra_dbs"]:
        f = next((p for p in files if p.name.startswith(f"{service}_shareddb_{db}_")), None)
        if not f:
            continue
        if c["engine"] == "postgres":
            shared_sql("postgres", f"SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = {_sql_literal(db)};")
            dropped, _, err = shared_sql("postgres", f"DROP DATABASE IF EXISTS {_pg_ident(db)};")
        else:
            dropped, _, err = shared_sql("mariadb", f"DROP DATABASE IF EXISTS {_my_ident(db)};")
        if not dropped or not provision_shared_db(service):
            error(f"  couldn't reset {db} on {c['container']}: {err.strip()}")
            ok = False
            continue
        if c["engine"] == "postgres":
            # --role: objects are created as the app's role (the admin can
            # SET ROLE to it), so the app owns everything it owned before.
            loaded, _, err = BACKEND.db_exec(
                c["container"],
                ["pg_restore", "-U", admin_user, "-d", db, "--no-owner", "--role", c["user"]],
                input=f.read_bytes(),
            )
        else:
            loaded, _, err = BACKEND.db_exec(
                c["container"], ["mariadb", "-u", admin_user, db], input=f.read_bytes(), env={"MYSQL_PWD": admin_pw},
            )
        if loaded:
            success(f"  restored {db} on {c['container']}")
        else:
            error(f"  failed to restore {db} on {c['container']}: {err.strip()}")
            ok = False
    return ok


def drop_shared_db(service: str) -> bool:
    """Remove the service's database(s) and its login from its shared server
    (reset only — never called on the normal down/up path). Other apps'
    databases on the same server are untouched."""
    c = shared_db_creds(service)
    if not c or BACKEND.container_status(c["container"]) != "running":
        return True
    ok = True
    for db in [c["db"]] + c["extra_dbs"]:
        if c["engine"] == "postgres":
            shared_sql("postgres", f"SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = {_sql_literal(db)};")
            dropped, _, err = shared_sql("postgres", f"DROP DATABASE IF EXISTS {_pg_ident(db)};")
        else:
            dropped, _, err = shared_sql("mariadb", f"DROP DATABASE IF EXISTS {_my_ident(db)};")
        if not dropped:
            error(f"  couldn't drop {db} on {c['container']}: {err.strip()}")
            ok = False
    if c["engine"] == "postgres":
        dropped, _, err = shared_sql("postgres", f"DROP ROLE IF EXISTS {_pg_ident(c['user'])};")
    else:
        dropped, _, err = shared_sql("mariadb", f"DROP USER IF EXISTS {_sql_literal(c['user'])}@'%';")
    if not dropped:
        error(f"  couldn't drop login {c['user']} on {c['container']}: {err.strip()}")
        ok = False
    return ok


# ── Shared cache (Valkey) ───────────────────────────────────────────
#
# Services that declare "shared_cache" in services.json get their own Valkey
# ACL login on the one shared server (services/valkey), limited to keys under
# their own prefix, instead of running a <service>-redis container. Unlike
# shared_db this server is an ordinary 'extra' service you may also use by
# hand, so it is started on demand but never stopped automatically. Valkey
# has no per-app databases (ACLs can't restrict SELECT n), so the isolation
# is the key prefix (written literally, ending in a separator, e.g. "myapp:"):
# an app must be able to set one. See docs/services/valkey.md.

SHARED_CACHE_SERVICE = "valkey"
# Commands a shared-cache login may NOT run: everything dangerous/admin
# (FLUSHALL, KEYS, CONFIG, ACL, DEBUG, ...), except the few clients call on
# connect (INFO for version checks, CLIENT SETNAME/SETINFO/ID).
SHARED_CACHE_ACL_RULES = "+@all -@dangerous -@admin +info +client|setname +client|setinfo +client|id"
_CACHE_SAFE = re.compile(r"^[A-Za-z0-9._~-]+$")
# The app's key prefix, exactly as the app writes it, ending in a separator so
# "app:" can never also match another app's "application:" keys.
_CACHE_PREFIX = re.compile(r"^[A-Za-z0-9._~:-]*[:._-]$")


def shared_cache_external(service: str) -> str | None:
    """The outside cache host a "shared_cache" app is pointed at, or None
    (CACHE_HOST in its own .env; default: the shared server's name)."""
    if not _SERVICES_BY_SLUG.get(service, {}).get("shared_cache"):
        return None
    host = load_env_file(SERVICES_DIR / service / ".env").get("CACHE_HOST", "").strip()
    return host if host and host != SHARED_CACHE_SERVICE else None


def shared_cache_creds(service: str) -> dict | None:
    """Resolve a service's "shared_cache" spec (key names in its .env, or
    '=literal') into user/password/prefix. None if it doesn't use the shared
    cache or its CACHE_HOST points outside the stack."""
    spec = _SERVICES_BY_SLUG.get(service, {}).get("shared_cache")
    if not spec or shared_cache_external(service):
        return None
    env_vals = load_env_file(SERVICES_DIR / service / ".env")

    def resolve(key: str) -> str:
        return key[1:] if key.startswith("=") else env_vals.get(key, "")

    return {k: resolve(spec[k]) for k in ("user", "password", "prefix")}


def _cache_admin_password() -> str:
    return load_env_file(SERVICES_DIR / SHARED_CACHE_SERVICE / ".env").get("VALKEY_PASSWORD", "")


def shared_cache_cli(commands: list[str]) -> tuple[bool, str]:
    """Run valkey-cli commands as the admin. Commands go on stdin and the
    admin password in the environment, so no secret reaches the process list.
    valkey-cli exits 0 even for a refused command, so every output line must
    be OK for the batch to count as successful."""
    ok, out, err = BACKEND.db_exec(
        SHARED_CACHE_SERVICE, ["valkey-cli", "--no-auth-warning"],
        input=("\n".join(commands) + "\n").encode(), env={"REDISCLI_AUTH": _cache_admin_password()},
    )
    text = out.decode(errors="replace")
    lines = [l for l in text.splitlines() if l.strip()]
    return ok and all(l.strip() == "OK" for l in lines), (text + err).strip()


def provision_shared_cache(service: str) -> bool:
    """Idempotently create/refresh the service's ACL login on the shared
    Valkey (password reset to whatever its .env says) and persist it with
    ACL SAVE, so the login survives a Valkey restart."""
    c = shared_cache_creds(service)
    if not c:
        return True
    if not all(c.values()):
        error(f"{service}: shared_cache spec in services.json didn't resolve a user/password/prefix from services/{service}/.env")
        return False
    bad = [k for k in ("user", "password") if not _CACHE_SAFE.match(c[k])]
    if bad:
        error(f"{service}: shared cache {', '.join(bad)} may only contain letters, digits and . _ ~ - ")
        return False
    if not _CACHE_PREFIX.match(c["prefix"]):
        error(f"{service}: shared cache prefix must end in one of : . _ - (e.g. 'myapp:'), got {c['prefix']!r}")
        return False
    if c["user"] == "default":
        error(f"{service}: 'default' is the admin login of the shared cache — choose another CACHE_USER")
        return False
    pat = f"{c['prefix']}*"
    ok, msg = shared_cache_cli([
        f"ACL SETUSER {c['user']} reset on >{c['password']} ~{pat} &{pat} {SHARED_CACHE_ACL_RULES}",
        "ACL SAVE",
    ])
    if not ok:
        error(f"{service}: couldn't create its login on {SHARED_CACHE_SERVICE}: {msg}")
    return ok


def ensure_shared_cache(env: str) -> bool:
    if BACKEND.container_status(SHARED_CACHE_SERVICE) == "running" and BACKEND.container_health(SHARED_CACHE_SERVICE) == "healthy":
        return True
    info(f"Starting shared cache {SHARED_CACHE_SERVICE}...")
    return do_up(SHARED_CACHE_SERVICE, env, None)


def shared_cache_ready(service: str, env: str, provision: bool = True) -> bool:
    """Start the shared Valkey if needed and provision the service's login.
    No-op for services without "shared_cache". Never stops it afterwards."""
    ext = shared_cache_external(service)
    if ext:
        info(f"{service}: cache on outside host {ext} (CACHE_HOST) — shared cache not used")
        return True
    if not shared_cache_creds(service):
        return True
    if not ensure_shared_cache(env):
        error(f"{SHARED_CACHE_SERVICE} failed to start — {service} can't come up without it")
        return False
    return provision_shared_cache(service) if provision else True


def drop_shared_cache(service: str) -> bool:
    """Reset only: delete every key under the service's prefix, then its
    login. Other apps' keys and logins are untouched."""
    c = shared_cache_creds(service)
    if not c or BACKEND.container_status(SHARED_CACHE_SERVICE) != "running":
        return True
    if not (_CACHE_PREFIX.match(c["prefix"]) and _CACHE_SAFE.match(c["user"])):
        return True  # provisioning refused these names, so nothing was ever created
    auth = {"REDISCLI_AUTH": _cache_admin_password()}
    ok, keys, err = BACKEND.db_exec(
        SHARED_CACHE_SERVICE, ["valkey-cli", "--no-auth-warning", "--scan", "--pattern", f"{c['prefix']}*"], env=auth,
    )
    names = [k for k in keys.decode(errors="replace").splitlines() if k and not re.search(r"[\s\"]", k)]
    cmds = [f"UNLINK {' '.join(names[i:i + 500])}" for i in range(0, len(names), 500)]
    # ACL DELUSER answers with a count rather than OK, so check for ERR.
    done, out, err2 = BACKEND.db_exec(
        SHARED_CACHE_SERVICE, ["valkey-cli", "--no-auth-warning"],
        input=("\n".join(cmds + [f"ACL DELUSER {c['user']}", "ACL SAVE"]) + "\n").encode(), env=auth,
    )
    if not (ok and done) or "ERR" in out.decode(errors="replace"):
        error(f"  couldn't remove {service}'s login/keys on {SHARED_CACHE_SERVICE}: {(err + err2).strip()}")
        return False
    return True

def do_list(which: str) -> int:
    """Flat name list of running ('up') or stopped ('down') services."""
    running = set(get_running_services())
    all_services = (
        SERVICES_MIN
        + SERVICES_CORE
        + SERVICES_MONITORING
        + SERVICES_DAILY
        + SERVICES_BROWSER
        + SERVICES_OFFICE
        + SERVICES_AUTOMATION_AI
        + SERVICES_EXTRA
        + SERVICES_MANUAL
    )
    up = [s for s in all_services if s in running]
    down = [s for s in all_services if s not in running]
    if which == "up":
        header(f"Running services ({len(up)}):")
        for s in up:
            print(f"  {GREEN}●{RESET} {s}")
    else:
        header(f"Stopped services ({len(down)}):")
        for s in down:
            print(f"  ○ {s}")
    return 0


def do_status() -> int:
    running = set(get_running_services())
    all_services = (
        SERVICES_MIN
        + SERVICES_CORE
        + SERVICES_MONITORING
        + SERVICES_DAILY
        + SERVICES_BROWSER
        + SERVICES_OFFICE
        + SERVICES_AUTOMATION_AI
        + SERVICES_EXTRA
        + SERVICES_MANUAL
    )

    def show_tier(label: str, services: list[str]) -> None:
        if not services:
            return
        print(f"  {BOLD}{label}:{RESET}")
        for s in services:
            marker = f"{GREEN}●{RESET}" if s in running else "○"
            print(f"    {marker} {s}")
        print()

    header("Service status (● running, ○ stopped):")
    show_stack_status(running)
    show_tier("MIN", SERVICES_MIN)
    show_tier("CORE", SERVICES_CORE)
    show_tier("MONITORING", SERVICES_MONITORING)
    show_tier("DAILY", SERVICES_DAILY)
    show_tier("BROWSER", SERVICES_BROWSER)
    show_tier("OFFICE", SERVICES_OFFICE)
    show_tier("AUTOMATION-AI", SERVICES_AUTOMATION_AI)
    show_tier("EXTRA", SERVICES_EXTRA)
    show_tier("MANUAL", SERVICES_MANUAL)

    print(f"  {BOLD}SHARED DATABASES (started/stopped automatically with the services that use them):{RESET}")
    for engine, container in SHARED_DB_SERVICES.items():
        up = BACKEND.container_status(container) == "running"
        users = [s for s in all_services if (c := shared_db_creds(s)) and c["engine"] == engine]
        live = [s for s in users if s in running]
        marker = f"{GREEN}●{RESET}" if up else "○"
        print(f"    {marker} {container} — used by {len(users)} service(s){', running: ' + ' '.join(live) if live else ''}")
    print()
    success(f"{len(running)}/{len(all_services)} service(s) running")

    def show_group(name: str, indent: int) -> None:
        members = SERVICE_GROUPS[name]
        up = sum(1 for s in members if s in running)
        print(f"{'  ' * indent}{BOLD}{name}{RESET} ({up}/{len(members)} running): {' '.join(members)}")

    print()
    print(f"  {BOLD}Groups ({len(SERVICE_GROUPS)} — 'up group:<name>' / 'precreate group:<name>' starts exactly these):{RESET}")
    categories = {s.get("category") for s in _SERVICES_DATA["services"] if s.get("tier") and s.get("category")}
    for cat in sorted(categories):
        show_group(cat, indent=2)
        for sub in sorted(CATEGORY_SUBGROUPS.get(cat, [])):
            show_group(sub, indent=3)

    return 0


# ── Wait for healthy ─────────────────────────────────────────────────


def health_deadline(container: str) -> int:
    """How long to wait for container to turn healthy: as long as Docker
    itself would before calling it unhealthy (start_period plus retries
    rounds of interval+timeout, from its compose or image healthcheck), but
    never less than HEALTH_TIMEOUT. A fixed 180s made first boots that run
    long migrations (Grafana, Coolify, GitLab) look like failures even
    though they came up fine (2026-10-02 fresh-install run)."""
    hc = BACKEND.container_healthcheck(container)
    if not hc:
        return HEALTH_TIMEOUT
    return int(max(HEALTH_TIMEOUT, hc["start_period"] + hc["retries"] * (hc["interval"] + hc["timeout"]) + 30))


def wait_healthy(service: str) -> bool:
    all_names = BACKEND.all_container_names()

    container = next((n for n in all_names if n == service), None)
    if not container:
        candidates = [
            n for n in all_names
            if re.match(rf"^{re.escape(service)}-", n) and not re.search(r"db|redis|worker", n)
        ]
        container = candidates[0] if candidates else None
    if not container:
        container = service

    deadline = health_deadline(container)
    print(f"  {CYAN}waiting for {service} to be ready...", end="", flush=True)

    elapsed = 0
    interval = 5
    while elapsed < deadline:
        status = BACKEND.container_status(container) or ""
        health = BACKEND.container_health(container)

        if health == "healthy":
            print(f" ready ({elapsed}s){RESET}")
            return True
        if health == "none" and status == "running":
            print(f" ready ({elapsed}s){RESET}")
            return True
        if status in ("exited", "dead"):
            print(f" exited{RESET}")
            return False
        if status == "created":
            print(f" dependency failed{RESET}")
            return False

        time.sleep(interval)
        elapsed += interval
        print(".", end="", flush=True)

    print(f" timeout after {deadline}s{RESET}")
    return False


def wait_container_healthy(container: str, timeout: int | None = None) -> bool:
    """Like wait_healthy but for one exact container name — no fuzzy matching,
    used by do_migrate to wait on a freshly-started <service>-db alone."""
    print(f"  {CYAN}waiting for {container} to be ready...", end="", flush=True)

    if timeout is None:
        timeout = health_deadline(container)
    elapsed = 0
    interval = 5
    while elapsed < timeout:
        status = BACKEND.container_status(container) or ""
        health = BACKEND.container_health(container)

        if health == "healthy":
            print(f" ready ({elapsed}s){RESET}")
            return True
        if health == "none" and status == "running":
            print(f" ready ({elapsed}s){RESET}")
            return True
        if status in ("exited", "dead"):
            print(f" exited{RESET}")
            return False

        time.sleep(interval)
        elapsed += interval
        print(".", end="", flush=True)

    print(f" timeout after {timeout}s{RESET}")
    return False


# ── Backup / snapshots ───────────────────────────────────────────────


SNAPSHOT_NAME = re.compile(r"^\d{8}-\d{6}$")


def list_snapshots(service: str) -> list[Path]:
    """Snapshot directories for a service, oldest first (names sort correctly
    since they're YYYYMMDD-HHMMSS). Only timestamp-named directories count:
    a hand-made folder next to them (e.g. nextcloud's
    'pre-upgrade-fix-20260817-232941') sorts after every timestamp ('p' > '2'),
    so it used to be taken as the *newest* snapshot — restore/auto-restore
    would have loaded August's data, and pruning would have deleted real
    recent snapshots first (found 2026-10-02). Such folders are left alone:
    never restored by default, never pruned; restore one explicitly with
    --snapshot <name>."""
    return snapshot_dirs(BACKUP_ROOT / service)


def snapshot_dirs(folder: Path) -> list[Path]:
    """The timestamp-named snapshot folders in one service's backup folder, oldest first."""
    if not folder.is_dir():
        return []
    return sorted(p for p in folder.iterdir() if p.is_dir() and SNAPSHOT_NAME.match(p.name))


RESET_BACKUP_NAME = re.compile(r"^reset-backup-\d{8}-\d{6}$")


def list_reset_backups(service: str) -> list[Path]:
    """reset-backup-<ts> folders for a service, oldest first. Kept apart
    from regular snapshots (list_snapshots ignores them), so neither
    'restore <service>' nor BACKUP_RETENTION ever touches them."""
    svc_dir = BACKUP_ROOT / service
    if not svc_dir.is_dir():
        return []
    return sorted(p for p in svc_dir.iterdir() if p.is_dir() and RESET_BACKUP_NAME.match(p.name))


def prune_reset_backups(service: str) -> None:
    if RESET_BACKUP_RETENTION == -1:
        return
    backups = list_reset_backups(service)
    for old in backups[: max(0, len(backups) - RESET_BACKUP_RETENTION)]:
        shutil.rmtree(old, ignore_errors=True)


def prune_snapshots(service: str) -> None:
    if BACKUP_RETENTION == -1:
        return
    snaps = list_snapshots(service)
    excess = max(0, len(snaps) - max(1, BACKUP_RETENTION))  # 0 would delete the snapshot just taken
    for old in snaps[:excess]:
        shutil.rmtree(old, ignore_errors=True)


def backup_service(service: str) -> bool:
    """Tar every named volume + the service's data dir into a new timestamped
    snapshot, then prune old snapshots beyond BACKUP_RETENTION. False when any
    part failed: the folder is renamed failed-<ts> (list_snapshots, restore and
    reset never pick it) and nothing is pruned, so repeated failures can't push
    the good snapshots out."""
    vols = BACKEND.volumes_for_project(service)
    service_data_dir = data_root_for(service)
    has_shared_db = bool(shared_db_creds(service)) and shared_db_exists(service)
    ext = shared_db_external(service)
    if ext:
        warn(f"{service}: database is on outside host {ext} (DB_HOST) — not in this snapshot; use that provider's backups")

    if not vols and not service_data_dir.is_dir() and not has_shared_db:
        return True  # nothing to back up

    declared = declared_volumes(service)
    prefix = f"{service}_"
    for v in vols:
        short = v[len(prefix):] if v.startswith(prefix) else v
        if short not in declared:
            warn(f"{v} is backed up but not declared in services/{service}/{base_file(service)}")
            warn(f"  likely orphaned from a prior image/volume-name change — once you're sure you don't need it: docker volume rm {v}")
            warn(f"  (or: python homeserver.py orphaned-volumes {service} --yes)")

    ts = time.strftime("%Y%m%d-%H%M%S")
    snap_dir = BACKUP_ROOT / service / ts
    snap_dir.mkdir(parents=True, exist_ok=True)
    snap_dir.chmod(0o700)  # archives hold secrets (.env, database dumps)
    info(f"Backing up {service} -> {snap_dir}/")

    # Timestamp in the filename too (not just the parent dir) so a file keeps
    # its identity if ever copied/moved out of its snapshot folder.
    failed: list[str] = []
    for v in vols:
        fname = f"{v}_{ts}.tar.gz"
        if BACKEND.tar_volume_to(v, snap_dir, fname):
            success(f"  {v} -> {snap_dir}/{fname}")
        else:
            error(f"  failed to back up volume {v}")
            failed.append(v)

    if service_data_dir.is_dir():
        fname = f"service_data_{ts}.tar.gz"
        if BACKEND.tar_dir_to(service_data_dir, snap_dir, fname):
            success(f"  service_data -> {snap_dir}/{fname}")
        else:
            error(f"  failed to back up {service_data_dir}")
            failed.append("service_data")

    # Its git-ignored config (.env, ...): without it the data may be unreadable (Firefly's APP_KEY).
    # A file gone since the last snapshot keeps that snapshot's copy (carried_config).
    config = service_config_files(service)
    carried = carried_config(service, config)
    if config or carried:
        fname = f"config_{ts}.tar.gz"
        if write_config_archive(config, snap_dir, fname, carried=carried):
            names = [str(p) for p in config] + [f"{n} (carried)" for n in sorted(carried)]
            success(f"  config ({', '.join(names)}) -> {snap_dir}/{fname}")
        else:
            failed.append("config")

    # The app's own database(s) on its shared server, as logical dumps.
    if has_shared_db and not dump_shared_db(service, snap_dir, ts):
        failed.append("shared database")

    if failed:
        aside = snap_dir.with_name(f"failed-{ts}")
        snap_dir.rename(aside)
        error(f"  snapshot of {service} incomplete ({', '.join(failed)}): kept as {aside}/ for a look,")
        error("  not used by restore/reset, and no older snapshot was pruned")
        return False
    prune_snapshots(service)
    return True


def list_dumps(service: str) -> list[Path]:
    """Dump directories for a service, oldest first — mirrors list_snapshots.
    Not subject to BACKUP_RETENTION pruning: these are one-off manual dumps
    for a migration, not part of the regular snapshot rotation."""
    svc_dir = DB_DUMP_ROOT / service
    if not svc_dir.is_dir():
        return []
    return sorted(p for p in svc_dir.iterdir() if p.is_dir())


def do_snapshots(service: str) -> None:
    snaps = list_snapshots(service)
    if not snaps:
        warn(f"No snapshots found for {service}")
        return
    info(f"Snapshots for {service} (newest last):")
    for snap in snaps:
        size_bytes = sum(f.stat().st_size for f in snap.rglob("*") if f.is_file())
        size_mb = size_bytes / (1024 * 1024)
        print(f"  {snap.name}  ({size_mb:.1f} MB)")


# ── Config in snapshots ──────────────────────────────────────────────

CONFIG_ARCHIVE_PREFIX = "config_"
ARCHIVE_TS_SUFFIX = re.compile(r"_\d{8}-\d{6}$")


def volume_archives(snap: Path) -> list[tuple[str, Path]]:
    """(volume name, archive) for each named-volume archive in a snapshot folder. The one place that tells a
    volume archive from the others: service_data_<ts> (the data folder) and config_<ts> (repo files) are not
    volumes. Two copies of this rule drifted once: up's restore_lost_state turned config_<ts>.tar.gz into a
    volume named "config" (2026-12-10). Names end in _<YYYYMMDD-HHMMSS>, stripped from the file name, never
    taken from the folder's name (a renamed reset-backup-<ts> folder would restore into "<vol>_<ts>"); older
    snapshots have no suffix, and both forms work."""
    out = []
    for f in sorted(snap.glob("*.tar.gz")):
        base = ARCHIVE_TS_SUFFIX.sub("", f.name[: -len(".tar.gz")])
        if base == "service_data" or f.name.startswith(CONFIG_ARCHIVE_PREFIX):
            continue
        out.append((base, f))
    return out


def config_files() -> list[Path]:
    """The repo's git-ignored files, relative to CONFIG_ROOT: .env secrets and the like. Folders git ignores
    whole (.venv, research/, caches) are not config and stay out, as do logs and anything over CONFIG_MAX_BYTES.
    Without git (or outside a clone) falls back to the root .env and every services/*/.env."""
    try:
        listed = archive_ignored_paths() if (CONFIG_ROOT / ".git").exists() else None
    except OSError as exc:
        warn(f"git failed ({exc}): config backup falls back to the .env files")
        listed = None
    if listed is None:
        listed = [str(p.relative_to(CONFIG_ROOT)) for p in [CONFIG_ROOT / ".env", *CONFIG_ROOT.glob("services/*/.env")]]
    out = []
    for rel in listed:
        path = CONFIG_ROOT / rel
        if not path.is_file() or path.is_symlink() or path.name.endswith(CONFIG_SKIP_SUFFIXES):
            continue
        if path.stat().st_size > CONFIG_MAX_BYTES:
            warn(f"{rel} is over {CONFIG_MAX_BYTES // (1024 * 1024)} MB: not config, left out of the snapshot")
            continue
        out.append(Path(rel))
    return sorted(out)


def service_config_files(service: str) -> list[Path]:
    return [p for p in config_files() if p.parts[:2] == ("services", service)]


def host_config_files() -> list[Path]:
    return [p for p in config_files() if p.parts[:1] != ("services",)]


def _write_tar(entries: list[tuple[str, bytes]], dest: Path) -> bool:
    """Tar (name in the archive, contents) pairs into dest, mode 600. Written as <dest>.part, read back and
    checked, then renamed, like the volume archives: a file under its real name is always complete."""
    part = dest.with_name(f"{dest.name}.part")
    try:
        fd = os.open(part, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "wb") as fh, tarfile.open(fileobj=fh, mode="w:gz") as tar:
            for name, data in entries:
                member = tarfile.TarInfo(name)
                member.size, member.mode, member.mtime = len(data), 0o600, int(time.time())
                tar.addfile(member, io.BytesIO(data))
        with tarfile.open(part) as tar:
            names = sorted(m.name for m in tar.getmembers())
        if names != sorted(name for name, _ in entries):
            raise tarfile.TarError(f"archive holds {names}")
        part.rename(dest)
        return True
    except (OSError, tarfile.TarError) as exc:
        part.unlink(missing_ok=True)
        error(f"  failed to write {dest.name}: {exc}")
        return False


def write_config_archive(files: list[Path], dest_dir: Path, archive_name: str,
                         carried: dict[str, bytes] | None = None) -> bool:
    """Tar config files (relative to CONFIG_ROOT, kept as their archive names) into dest_dir/archive_name, plus
    carried: copies of files that are gone now, taken from an earlier snapshot (carried_config)."""
    entries = [(str(p), (CONFIG_ROOT / p).read_bytes()) for p in files] + sorted((carried or {}).items())
    return _write_tar(entries, dest_dir / archive_name)


def archive_members(archive: Path) -> dict[str, bytes]:
    """Name -> contents of each plain file in a tar.gz."""
    with tarfile.open(archive) as tar:
        return {m.name: tar.extractfile(m).read() for m in tar.getmembers() if m.isfile()}


def carried_config(service: str, present: list[Path]) -> dict[str, bytes]:
    """Config files the newest snapshot that has config held and that are gone now, with that snapshot's
    contents. A snapshot taken while a .env was missing would otherwise hold no copy, become the newest, and make
    plain 'restore' skip the .env, and retention would prune every snapshot that still had it (Firefly, live,
    2026-12-10). So each snapshot carries the last copy forward, with a warning, until the file is back."""
    have = {str(p) for p in present}
    for snap in reversed(list_snapshots(service)):
        archive = next(snap.glob("config_*.tar.gz"), None)
        if archive is None:
            continue  # from before config archives: look further back
        try:
            gone = {n: d for n, d in archive_members(archive).items() if n not in have}
        except (OSError, tarfile.TarError) as exc:
            warn(f"  couldn't read {archive} to carry missing config forward: {exc}")
            return {}
        for name in sorted(gone):
            warn(f"  {name} is missing: keeping the copy from snapshot {snap.name} in this one")
        if gone:
            warn(f"  (put it back with: restore {service}; if you removed it on purpose, it is carried along until"
                 " no snapshot has it)")
        return gone
    return {}


def _contents_digest(pairs: list[tuple[str, bytes]]) -> str:
    h = hashlib.sha256()
    for name, data in sorted(pairs):
        h.update(f"{name}\0{hashlib.sha256(data).hexdigest()}\n".encode())
    return h.hexdigest()


def _snapshot_digest(snap: Path) -> str | None:
    pairs: list[tuple[str, bytes]] = []
    try:
        for archive in sorted(snap.glob("*.tar.gz")):
            pairs.extend(archive_members(archive).items())
    except (OSError, tarfile.TarError):
        return None  # unreadable: never "unchanged", so a fresh snapshot is written
    return _contents_digest(pairs)


def backup_host_config() -> bool:
    """Snapshot the config no service owns (root .env, ...) into <BACKUP_ROOT>/_host/<ts>/. Writes nothing when it
    matches the newest snapshot, so routine backups don't push older, different copies out of BACKUP_RETENTION.
    False when the archive failed."""
    files = host_config_files()
    if not files:
        return True

    pairs = [(str(p), (CONFIG_ROOT / p).read_bytes()) for p in files]
    snaps = list_snapshots(HOST_SNAPSHOT)
    if snaps and _snapshot_digest(snaps[-1]) == _contents_digest(pairs):
        info(f"Host config unchanged since {BACKUP_ROOT / HOST_SNAPSHOT / snaps[-1].name}/: no new snapshot")
        return True

    ts = time.strftime("%Y%m%d-%H%M%S")
    snap_dir = BACKUP_ROOT / HOST_SNAPSHOT / ts
    snap_dir.mkdir(parents=True, exist_ok=True)
    snap_dir.chmod(0o700)
    info(f"Backing up host config -> {snap_dir}/")
    if write_config_archive(files, snap_dir, f"config_{ts}.tar.gz"):
        success(f"  {', '.join(str(p) for p in files)}")
    else:
        aside = snap_dir.with_name(f"failed-{ts}")
        snap_dir.rename(aside)
        error(f"  host config snapshot incomplete: kept as {aside}/, no older one pruned")
        return False
    prune_snapshots(HOST_SNAPSHOT)
    return True


def restore_config_archive(archive: Path, overwrite: bool, *, hint: bool = True) -> bool:
    """Write a config archive's files back under CONFIG_ROOT. A missing file is written; one that matches is left
    alone; one that differs is kept (with a note) unless overwrite, which replaces it and keeps the old copy as
    <name>.pre-restore-<ts>. An archive with anything but plain files inside the repo is refused whole."""
    root = CONFIG_ROOT.resolve()
    _CONFIG_RESULTS.clear()  # the files it writes change what the config check would say
    try:
        with tarfile.open(archive) as tar:
            items: list[tuple[str, Path, bytes]] = []
            for m in tar.getmembers():
                target = (root / m.name).resolve()
                if not m.isfile() or Path(m.name).is_absolute() or root not in target.parents:
                    error(f"  {archive.name}: refusing {m.name!r} (not a plain file inside the repo): nothing restored from it")
                    return False
                items.append((m.name, target, tar.extractfile(m).read()))
    except (OSError, tarfile.TarError) as exc:
        error(f"  couldn't read {archive}: {exc}")
        return False

    stamp: str | None = None
    kept: list[str] = []
    for name, target, data in items:
        if target.is_file() and target.read_bytes() == data:
            continue
        if target.exists():
            if not overwrite:
                kept.append(name)
                continue
            stamp = stamp or time.strftime("%Y%m%d-%H%M%S")
            old = target.with_name(f"{target.name}.pre-restore-{stamp}")
            shutil.copy2(target, old)
            old.chmod(0o600)
            info(f"  {name}: current copy kept as {old.name}")
        target.parent.mkdir(parents=True, exist_ok=True)
        part = target.with_name(f"{target.name}.restore-part")
        fd = os.open(part, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        part.replace(target)
        success(f"  restored {name}")
    if kept:
        warn(f"  kept the current {', '.join(kept)}: differs from the saved copy")
    if kept and hint:  # `backups restore` has no --with-config
        warn("  (to take the snapshot's copy, run the restore again with --with-config; the current one is kept as <name>.pre-restore-<ts>)")
    return True


def do_restore_host_config(snapshot: str | None, overwrite: bool, from_dir: str | None = None) -> int:
    """`restore-host-config [--from <folder>] [--snapshot <ts>] [--with-config]`: put the root .env (and other
    non-service config) back from <BACKUP_ROOT>/_host/. The root .env is what says where BACKUP_ROOT is, so
    when it is the file that was lost, --from names the folder the snapshots are in (or its _host/ itself)."""
    if from_dir:
        base = Path(from_dir).expanduser()
        host_dir = base / HOST_SNAPSHOT if (base / HOST_SNAPSHOT).is_dir() else base
        if host_dir.name != HOST_SNAPSHOT or not host_dir.is_dir():
            error(f"No {HOST_SNAPSHOT}/ folder in {base} (give the folder that holds your snapshots, e.g. <BACKUP_ROOT>)")
            return 1
    elif BACKUP_ROOT is None:
        error("BACKUP_ROOT is not set (root .env missing?), so the host config snapshots can't be found")
        error("  name the folder your snapshots are in: uv run homeserver.py restore-host-config --from <folder>")
        return 1
    else:
        host_dir = BACKUP_ROOT / HOST_SNAPSHOT
    if snapshot:
        snap = host_dir / snapshot
        if not snap.is_dir():
            error(f"Host config snapshot '{snapshot}' not found in {host_dir}/")
            return 1
    else:
        snaps = snapshot_dirs(host_dir)
        if not snaps:
            error(f"No host config snapshot in {host_dir}/ (any 'backup' run writes one)")
            return 1
        snap = snaps[-1]
    info(f"Restoring host config from {snap}/...")
    config = next(snap.glob("config_*.tar.gz"), None)  # at most one per snapshot
    if config and not restore_config_archive(config, overwrite=overwrite):
        return 1
    return 0


# ── Actions ──────────────────────────────────────────────────────────


def wg_tunnel_up() -> bool:
    """True once wg-easy's wg0 interface actually holds 10.8.0.1 — the
    address every prod compose.prod.yml also binds each port to (see
    docs/09-firewall.md). Missing 'ip' (e.g. non-Linux) is treated as
    "can't tell" rather than "not up", so the caller doesn't loop pointlessly."""
    if not shutil.which("ip"):
        return True
    try:
        out = subprocess.run(["ip", "-o", "addr", "show", "wg0"], capture_output=True, text=True, timeout=5)
        return out.returncode == 0 and "10.8.0.1" in out.stdout
    except Exception:
        return True


# Set by --no-wg: this invocation never starts wg-easy as a side effect.
NO_WG_START = False
# Set by --yes/-y: skip the "start wg-easy?" question and just start it.
WG_ASSUME_YES = False


def nonlocal_bind_enabled() -> bool:
    """net.ipv4.ip_nonlocal_bind=1 (docker/host-boot-safety.sh): a service can
    bind 10.8.0.1 before wg0 exists. Unreadable (non-Linux) counts as fine."""
    try:
        return Path("/proc/sys/net/ipv4/ip_nonlocal_bind").read_text().strip() == "1"
    except OSError:
        return True


def ensure_wg_tunnel_ready(service: str, env: str) -> None:
    global NO_WG_START
    """Every other prod service binds a second port to wg-easy's 10.8.0.1
    tunnel address, which only exists once wg-easy has brought up wg0. On a
    cold start (or the Docker daemon auto-restarting 'unless-stopped'
    containers after a reboot) another service can win that race and fail
    to bind at all. services.json's list order only protects bulk 'up
    <tier>' calls, not a single-service 'up' — so check directly instead."""
    if env != "prod" or service == "wg-easy" or not WG_TUNNEL or wg_tunnel_up():
        return
    if NO_WG_START:
        # --no-wg: wg-easy stays as it is (e.g. stopped on purpose). Binding
        # 10.8.0.1 then only works with ip_nonlocal_bind=1.
        if nonlocal_bind_enabled():
            info("--no-wg: not starting wg-easy; 10.8.0.1 isn't up, binds to it rely on net.ipv4.ip_nonlocal_bind=1")
        else:
            warn("--no-wg: not starting wg-easy, but net.ipv4.ip_nonlocal_bind is 0, so the 10.8.0.1 port binds "
                 "will fail: run docker/host-boot-safety.sh (docs/08-maintenance.md 'Boot safety') or start wg-easy")
        return
    if not WG_ASSUME_YES and sys.stdin.isatty():
        # Interactive: let the user decide. Declining means only the requested
        # service starts; remembered for the rest of this invocation.
        try:
            reply = input(f"\n{BOLD}wg-easy's tunnel address (10.8.0.1) isn't up. Start wg-easy too? "
                          f"[Y/n]{RESET} ").strip().lower()
        except (KeyboardInterrupt, EOFError):
            print()
            reply = "n"
        if reply in ("n", "no"):
            NO_WG_START = True
            info("Not starting wg-easy; only the requested service(s) will start")
            return
    info("wg-easy's tunnel address (10.8.0.1) isn't up yet — starting wg-easy first...")
    do_up("wg-easy", env, None)
    for _ in range(30):
        if wg_tunnel_up():
            return
        time.sleep(1)
    warn("wg-easy's tunnel address (10.8.0.1) still isn't up after 30s — continuing anyway")


def fstab_mountpoints() -> list[str]:
    """Non-root mountpoints declared in /etc/fstab, longest first. Empty on
    hosts without an fstab (Windows/macOS) — the mount check below then
    becomes a no-op rather than a false alarm."""
    fstab = Path("/etc/fstab")
    if not fstab.is_file():
        return []
    mps = []
    for line in fstab.read_text().splitlines():
        fields = line.split()
        if len(fields) >= 2 and not fields[0].startswith("#") and fields[1].startswith("/") and fields[1] != "/":
            mps.append(fields[1])
    return sorted(set(mps), key=len, reverse=True)


def fstab_mount_of(path: Path, mountpoints: list[str]) -> str | None:
    """The /etc/fstab mount point (not /) that holds path, from the fstab alone, so it works while unmounted."""
    real = os.path.realpath(path)
    return next((m for m in mountpoints if real == m or real.startswith(m + "/")), None)


def host_mounts() -> tuple[list[str], list[str]]:
    """(data, media): the fstab mount points the stack's folders live on, for docker/host-boot-safety.sh
    (Docker waits for them at boot, a timer alerts when one drops). data = the repo, DATA_DIR and BACKUP_ROOT;
    media = MEDIA_DIR and every configured service's path settings (a custom UPLOAD_LOCATION, ...) not already in data.
    Both empty on a single-disk machine."""
    mps = fstab_mountpoints()
    data = {m for p in (BASE_DIR, DATA_DIR, BACKUP_ROOT) if (m := fstab_mount_of(p, mps))}
    configured = sorted(d.name for d in SERVICES_DIR.iterdir() if (d / ".env").is_file())  # set up on this machine
    paths = [MEDIA_DIR] + [p for svc in configured for k in managed_path_keys(svc) if (p := service_path(svc, k))]
    media = {m for p in paths if (m := fstab_mount_of(p, mps))} - data
    return sorted(data), sorted(media)


def do_paths(argv: list[str]) -> int:
    """'paths': where the data goes. 'paths --mounts data|media': the fstab mount points, space-separated.
    Exits 1 while any of DATA_DIR/MEDIA_DIR/BACKUP_ROOT is unset (make host-setup must not skip the drives)."""
    if missing_paths():
        for key in PATH_KEYS:
            print(f"{key:<12} {globals()[key] or 'not set'}")
        return 0 if paths_ready() else 1
    if "--mounts" in argv:
        which = argv[argv.index("--mounts") + 1] if argv.index("--mounts") + 1 < len(argv) else ""
        if which not in ("data", "media"):
            error("usage: homeserver.py paths [--mounts data|media]")
            return 1
        data, media = host_mounts()
        print(" ".join(data if which == "data" else media))
        return 0
    data, media = host_mounts()
    print(f"DATA_DIR     {DATA_DIR}")
    print(f"MEDIA_DIR    {MEDIA_DIR}")
    print(f"BACKUP_ROOT  {BACKUP_ROOT}")
    print(f"data drives  {' '.join(data) or '- (same disk as the system)'}")
    print(f"media drives {' '.join(media) or '-'}")
    return 0


# ── Config check: every .env against its .env.example, before anything starts ──
#
# .env.example is the schema (chosen over pydantic-settings: homeserver.py stays stdlib so a bare machine can run
# it, and a second copy of 136 services' keys would drift from the examples). Checks that need no rule: the .env
# exists, it has every key its example has, no value is still placeholder text, every ${VAR} a compose file needs
# is set, and the shared database/cache the service logs in to is ready too. A "# @check ..." comment line in the
# comments directly above a key adds rules for that key, e.g. "# @check required len=32". Values are never printed.


class Check(StrEnum):
    REQUIRED = "required"  # must not be empty
    OPTIONAL = "optional"  # may be missing from the .env: the code has a default that keeps older installs as they are
    LEN = "len"  # len=N: exactly N characters
    MIN_LEN = "min-len"  # min-len=N: at least N characters
    INT = "int"  # a whole number
    PORT = "port"  # 1-65535
    BOOL = "bool"  # true/false, yes/no, on/off, 1/0 (any case)
    URL = "url"  # scheme://host...
    EMAIL = "email"  # name@host.tld
    HEX = "hex"  # 0-9 a-f only
    IP = "ip"  # an IPv4 or IPv6 address
    ONE_OF = "one-of"  # one-of=a,b,c
    PATTERN = "pattern"  # pattern=REGEX the whole value must match (no spaces: write \s)
    PATH_EXISTS = "path-exists"  # a file or folder on the host (relative paths: from the service folder)


CHECKS_WITH_ARG = frozenset({Check.LEN, Check.MIN_LEN, Check.ONE_OF, Check.PATTERN})
_CHECK_LINE = re.compile(r"^\s*#\s*@check\b(.*)$")
_ASK_LINE = re.compile(r"^\s*#\s*@ask\b\s*(.*)$")
_ENV_KEY_LINE = re.compile(r"^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=(.*)$")
# Text the examples use in place of a secret: a service started with it runs with a guessable password.
PLACEHOLDER_TEXT = re.compile(r"your[_@-]|change[_-]?me|please[_-]change|replace[_-]?me", re.IGNORECASE)
# The examples' domains and addresses: a setup needs the user's real ones (DOMAIN=localhost on a local machine).
EXAMPLE_TEXT = re.compile(r"yourdomain|example\.(?:com|org|net)\b", re.IGNORECASE)
# Set by compose_env for every service; the shell value wins over the service's .env in Compose's interpolation.
INJECTED_KEYS = frozenset({"DOMAIN", "DATA_DIR", "MEDIA_DIR", "HOMESERVER_SUBNET", "BROWSER_NET", "BACKUP_STORE",
                           "BACKUP_STORE_PASSWORD"})
_BOOL_WORDS = frozenset({"true", "false", "yes", "no", "on", "off", "1", "0"})
_CONFIG_RESULTS: dict[str, bool] = {}  # service -> ready, so one run reports each service once
_ROOT_CONFIG = "(root .env)"  # its key in _CONFIG_RESULTS


@dataclass(frozen=True)
class EnvKey:
    """One key of a .env.example: its example value and its @check rules."""

    example: str
    rules: tuple[tuple[Check, str], ...]
    # "# @ask <question>": only the user can give this value (a tunnel token, a LAN address); setup asks for it.
    # "# @ask later <how>": it exists only once the app runs (a token made in its UI); never asked, listed after.
    ask: str | None = None

    @property
    def required(self) -> bool:
        return any(check is Check.REQUIRED for check, _ in self.rules)

    @property
    def ask_later(self) -> bool:
        return self.ask is not None and self.ask.split(" ", 1)[0] == "later"


def parse_check_rules(text: str) -> list[tuple[Check, str]]:
    """'required len=32' -> [(REQUIRED, ''), (LEN, '32')]. ValueError on an unknown rule or a bad argument."""
    rules: list[tuple[Check, str]] = []
    for word in text.split():
        name, sep, arg = word.partition("=")
        if name not in Check:
            raise ValueError(f"unknown rule {name!r} (known: {', '.join(Check)})")
        check = Check(name)
        if check in CHECKS_WITH_ARG and not (sep and arg):
            raise ValueError(f"{check} needs a value: {check}=...")
        if check not in CHECKS_WITH_ARG and sep:
            raise ValueError(f"{check} takes no value")
        if check in (Check.LEN, Check.MIN_LEN) and not arg.isdigit():
            raise ValueError(f"{check}= needs a number")
        if check is Check.PATTERN:
            try:
                re.compile(arg)
            except re.error as exc:
                raise ValueError(f"pattern= is not a valid regular expression: {exc}") from None
        rules.append((check, arg))
    return rules


def env_schema(example: Path) -> dict[str, EnvKey]:
    """The keys of a .env.example, each with its example value and the @check rules in the comment lines directly
    above it (a blank line ends a comment block). ValueError naming the file and line on a bad @check line."""
    schema: dict[str, EnvKey] = {}
    pending: list[tuple[Check, str]] = []
    ask: str | None = None
    for n, line in enumerate(example.read_text(encoding="utf-8", errors="replace").splitlines(), start=1):
        if m := _ASK_LINE.match(line):
            ask = m.group(1).strip()
            continue
        if m := _CHECK_LINE.match(line):
            try:
                pending.extend(parse_check_rules(m.group(1)))
            except ValueError as exc:
                raise ValueError(f"{example}:{n}: {exc}") from None
            continue
        if line.lstrip().startswith("#"):
            continue
        if m := _ENV_KEY_LINE.match(line):
            schema[m.group(1)] = EnvKey(example=env_value(m.group(2)), rules=tuple(pending), ask=ask)
        pending = []
        ask = None
    return schema


def rule_problem(check: Check, arg: str, value: str, service: str | None) -> str | None:
    """What is wrong with a non-empty value under one rule, without showing the value; None when it passes."""
    match check:
        case Check.REQUIRED:
            return None
        case Check.LEN if len(value) != int(arg):
            return f"is {len(value)} characters, needs exactly {arg}"
        case Check.MIN_LEN if len(value) < int(arg):
            return f"is {len(value)} characters, needs at least {arg}"
        case Check.INT if not re.fullmatch(r"-?\d+", value):
            return "is not a whole number"
        case Check.PORT if not (value.isdigit() and 1 <= int(value) <= 65535):
            return "is not a port number (1-65535)"
        case Check.BOOL if value.lower() not in _BOOL_WORDS:
            return "is not true or false"
        case Check.URL if not re.fullmatch(r"[A-Za-z][A-Za-z0-9+.-]*://[^\s/?#]+\S*", value):
            return "is not a URL (scheme://host...)"
        case Check.EMAIL if not re.fullmatch(r"[^@\s<>]+@[^@\s<>]+\.[^@\s<>]+", value):
            return "is not an email address"
        case Check.HEX if not re.fullmatch(r"[0-9A-Fa-f]+", value):
            return "is not hexadecimal (0-9, a-f)"
        case Check.IP:
            try:
                ipaddress.ip_address(value)
            except ValueError:
                return "is not an IP address"
        case Check.ONE_OF if value not in arg.split(","):
            return f"is not one of: {', '.join(arg.split(','))}"
        case Check.PATTERN if not re.fullmatch(arg, value):
            return f"does not have the expected form ({arg})"
        case Check.PATH_EXISTS:
            p = _env_path(service, value) if service else Path(os.path.expanduser(value))
            if not p.exists():
                return "names a path that does not exist"
    return None


def env_file_problems(env_path: Path, example: Path, service: str | None,
                      required: frozenset[str] = frozenset()) -> tuple[list[str], list[str]]:
    """(errors, warnings) for a .env against its .env.example. `required` adds keys that must not be empty (the
    shared database/cache login). Messages name keys, never values."""
    try:
        schema = env_schema(example)
    except ValueError as exc:
        return [f"bad @check line in {exc}"], []
    values = load_env_file(env_path)
    errors: list[str] = []
    warnings: list[str] = []
    # DATA_ROOT and the other path settings that follow DATA_DIR/MEDIA_DIR: unset or empty means the automatic
    # <DATA_DIR>/... place (service_path), so only a value that is set is checked.
    auto_paths = set(managed_path_keys(service)) if service else set()
    optional = {k for k, spec in schema.items() if any(check is Check.OPTIONAL for check, _ in spec.rules)}
    missing = [k for k in schema if k not in values and k not in optional and not (service and k in INJECTED_KEYS) and k not in auto_paths]
    if missing:
        errors.append(f"missing {', '.join(missing)}: in .env.example but not in .env (copy them over and set them)")
    for key, value in values.items():
        if service and key in INJECTED_KEYS:
            continue  # compose_env sets it from the root .env, which wins over this file (root .env is checked)
        spec = schema.get(key, EnvKey(example="", rules=()))
        if not value:
            if key in auto_paths:
                continue
            if spec.required or key in required:
                errors.append(f"{key} is empty: it must be set")
            elif spec.example:
                warnings.append(f"{key} is empty (the example has a value)")
            continue
        if PLACEHOLDER_TEXT.search(value):
            errors.append(f"{key} is still the example's placeholder text: set a real value")
            continue
        if EXAMPLE_TEXT.search(value):
            errors.append(f"{key} still has the example's domain or address (yourdomain / example.com): set your own")
            continue
        errors.extend(f"{key} {p}" for check, arg in spec.rules if (p := rule_problem(check, arg, value, service)))
    return errors, warnings


# ── Settings writer: a .env from its .env.example, secrets generated ──
#
# What each value becomes, read from the example (no second list to drift): a placeholder ("your_strong_password",
# "changeme") or an empty required value is generated to fit its @check rules; the example's domains and addresses
# (yourdomain.com, admin@example.com) take the root .env's DOMAIN; DOMAIN and the other injected keys come from the
# root .env; an @ask key gets the user's answer or stays empty; everything else keeps the example's value. An
# existing .env is never overwritten: only keys missing from it are added. Values are never printed.

_ALNUM = string.ascii_letters + string.digits
_EXAMPLE_DOMAIN = re.compile(r"yourdomain\.com|example\.(?:com|org|net)\b", re.IGNORECASE)


def _random_text(n: int, alphabet: str = _ALNUM) -> str:
    return "".join(secrets.choice(alphabet) for _ in range(n))


def _jwt(secret: str, role: str) -> str:
    """An HS256 token signed with `secret` (Supabase's anon and service_role keys), valid until 2030."""
    def b64(raw: bytes) -> str:
        return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()
    head = b64(json.dumps({"alg": "HS256", "typ": "JWT"}).encode())
    body = b64(json.dumps({"role": role, "iss": "supabase", "iat": 1765000000, "exp": 1893456000}).encode())
    sig = b64(hmac.new(secret.encode(), f"{head}.{body}".encode(), hashlib.sha256).digest())
    return f"{head}.{body}.{sig}"


def _docker_gid() -> str:
    """The group id of the Docker socket, for keys like DOCKER_SOCKET_GID; empty when there is no socket here."""
    try:
        return str(os.stat(DOCKER_SOCKET).st_gid)
    except OSError:
        return ""


def generated_value(key: str, spec: EnvKey, values: dict[str, str]) -> str:
    """A strong value that passes the key's @check rules. `values` holds the file's other values so far: a value
    built from another (a JWT from JWT_SECRET, a database URL from DB_PASSWORD) uses it, generating it if needed."""
    rules = dict(spec.rules)
    if pattern := rules.get(Check.PATTERN):
        if pattern.startswith("base64:"):
            return "base64:" + base64.b64encode(secrets.token_bytes(32)).decode()
        if pattern.startswith("[A-Za-z0-9_-]{43}="):
            return base64.urlsafe_b64encode(secrets.token_bytes(32)).decode()
        if pattern.startswith("[A-Za-z0-9+/]{43}="):
            return base64.b64encode(secrets.token_bytes(32)).decode()
        if pattern.startswith("eyJ"):
            return _jwt(values.setdefault("JWT_SECRET", _random_text(48)), "service_role" if "SERVICE" in key else "anon")
        if pattern.startswith("tk_"):
            return "tk_" + _random_text(29, string.ascii_lowercase + string.digits)
        if pattern.startswith("postgres"):
            user, db = values.get("DB_USERNAME", "immich"), values.get("DB_DATABASE_NAME", "immich")
            return f"postgresql://{user}:{values.setdefault('DB_PASSWORD', _random_text(48))}@immich-database:5432/{db}"
        if pattern.startswith("[^:]+:"):
            return "admin:" + _random_text(24)
        if pattern.startswith("[A-Za-z0-9_-]{8,}"):
            return secrets.token_hex(8)
    if Check.EMAIL in rules:
        return f"admin@{_mail_domain(values.get('DOMAIN', DOMAIN))}"
    if Check.INT in rules:
        return _docker_gid() if "GID" in key else "1"
    if Check.URL in rules:
        return "http://localhost"
    if Check.LEN in rules:
        n = int(rules[Check.LEN])
        return secrets.token_hex(n)[:n] if Check.HEX in rules else _random_text(n)
    if Check.HEX in rules:
        return secrets.token_hex(max(int(rules.get(Check.MIN_LEN, 32)), 32) // 2)
    return _random_text(max(int(rules.get(Check.MIN_LEN, 32)), 32))


def _mail_domain(domain: str) -> str:
    """A domain an email address check accepts: DOMAIN, or homeserver.lan for a dotless one (localhost)."""
    return domain if "." in domain else "homeserver.lan"


def _with_domain(text: str, domain: str) -> str:
    """The example's domains replaced: an address after '@' gets a mail-safe domain, a hostname gets DOMAIN."""
    def swap(m: re.Match[str]) -> str:
        return _mail_domain(domain) if m.start() and text[m.start() - 1] == "@" else domain
    return _EXAMPLE_DOMAIN.sub(swap, text)


def _derived_last(item: tuple[str, EnvKey]) -> bool:
    """Values built from other values (Supabase's JWTs, Immich's DB_URL) are made after those."""
    pattern = dict(item[1].rules).get(Check.PATTERN, "")
    return pattern.startswith(("eyJ", "postgres"))


@dataclass
class EnvReport:
    """What writing one .env did: keys, never values."""

    service: str
    created: bool = False
    added: list[str] = field(default_factory=list[str])  # keys written (all of them for a new file)
    generated: list[str] = field(default_factory=list[str])
    to_fill: list[tuple[str, str]] = field(default_factory=list[tuple[str, str]])  # (key, how) left empty


def draft_env(service: str, example: Path, existing: dict[str, str] | None, root_env: dict[str, str],
              answers: dict[str, str] | None = None, overrides: dict[str, str] | None = None) -> tuple[str, EnvReport]:
    """The text to write for a service's .env, and a report. existing None = a new file, laid out like the example
    (its comments kept). Otherwise only the missing keys, to append. `answers` holds @ask values, `overrides`
    values a setup choice sets (applied to keys being written only)."""
    answers, overrides = answers or {}, overrides or {}
    schema = env_schema(example)
    report = EnvReport(service=service, created=existing is None)
    have = dict(existing or {})
    if access_level(root_env) is Access.LOCAL:
        root_env = {**root_env, "DOMAIN": "localhost"}
    domain = root_env.get("DOMAIN", "").strip() or DOMAIN
    values: dict[str, str] = {**have, "DOMAIN": have.get("DOMAIN", domain)}
    todo = [k for k in schema if k not in have]
    raw_lines = {m.group(1): m.group(2) for line in example.read_text(encoding="utf-8").splitlines()
                 if (m := _ENV_KEY_LINE.match(line))}
    out: dict[str, str] = {}  # key -> raw text after '='
    for key, spec in sorted(((k, schema[k]) for k in todo), key=_derived_last):
        raw = raw_lines.get(key, "")
        if key in overrides:
            val = overrides[key]
        elif key in INJECTED_KEYS and root_env.get(key, "").strip():
            val = root_env[key].strip()
        elif spec.ask is not None:
            val = answers.get(key, "")
            if not val:
                report.to_fill.append((key, spec.ask))
        elif PLACEHOLDER_TEXT.search(spec.example) or (spec.required and not spec.example):
            val = generated_value(key, spec, values)
            if val:
                report.generated.append(key)
            else:
                report.to_fill.append((key, "could not be worked out here: set it by hand"))
        elif EXAMPLE_TEXT.search(raw):
            out[key] = _with_domain(raw.strip(), domain)
            values[key] = env_value(out[key])
            continue
        else:
            out[key] = raw.strip()
            values[key] = spec.example
            continue
        values[key] = val
        out[key] = f'"{val}"' if re.search(r"[\s#'\"]", val) else val
    report.added = [k for k in schema if k in out]
    if existing is None:
        lines = []
        for line in example.read_text(encoding="utf-8").splitlines():
            m = _ENV_KEY_LINE.match(line)
            lines.append(f"{m.group(1)}={out[m.group(1)]}" if m and m.group(1) in out else line)
        return "\n".join(lines) + "\n", report
    if not out:
        return "", report
    stamp = time.strftime("%Y-%m-%d")
    added = [f"\n# Added by 'homeserver.py env' on {stamp}: new in .env.example (see it for what each one does)"]
    added += [f"{k}={out[k]}" for k in report.added]
    return "\n".join(added) + "\n", report


def write_service_env(service: str, answers: dict[str, str] | None = None,
                      overrides: dict[str, str] | None = None) -> EnvReport | None:
    """Create services/<service>/.env from its example, or add the keys it is missing. Never changes a value that
    is there; the file is private to the user (600). None when the service has no .env.example."""
    d = SERVICES_DIR / service
    example, env_path = d / ".env.example", d / ".env"
    if not example.is_file():
        return None
    existing = load_env_file(env_path) if env_path.is_file() else None
    text, report = draft_env(service, example, existing, load_env_file(BASE_DIR / ".env"), answers, overrides)
    if existing is None:
        fd = os.open(env_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(text)
    elif text:
        with env_path.open("a", encoding="utf-8") as fh:
            fh.write(text)
    os.chmod(env_path, 0o600)
    return report


def report_env(report: EnvReport) -> None:
    rel = f"services/{report.service}/.env"
    if report.created:
        made = f", {len(report.generated)} password(s) and key(s) generated" if report.generated else ""
        success(f"{rel}: written{made}")
    elif report.added:
        success(f"{rel}: added {', '.join(report.added)} (new in .env.example), {len(report.generated)} generated")
    else:
        info(f"{rel}: already complete, nothing changed")
    for key, how in report.to_fill:
        later = how.split(" ", 1)[0] == "later"
        text = how.split(" ", 1)[1] if later and " " in how else how
        (info if later else warn)(f"    {key}: {'after the app is up: ' if later else 'set by you: '}{text}")


def do_env(targets: list[str]) -> int:
    """`env <service ...>`: write each service's .env (secrets generated) or add what it is missing, then check it.
    Exit 1 if any is still not ready (a value only you can give is missing)."""
    unknown = [t for t in targets if not (SERVICES_DIR / t).is_dir()]
    if unknown or not targets:
        error(f"no such service: {', '.join(unknown)}" if unknown else "usage: homeserver.py env <service ...>")
        return 1
    bad = False
    for service in targets:
        report = write_service_env(service)
        if report is None:
            info(f"{service}: no .env.example, nothing to set")
            continue
        report_env(report)
        errors, _ = service_config_problems(service, HOMESERVER_ENV_DEFAULT, repair=False)
        if errors:
            bad = True
            report_config(service, errors, [])
    return 1 if bad else 0


_COMPOSE_VAR = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)(?:(:?[-?+])([^}]*))?\}|\$([A-Za-z_][A-Za-z0-9_]*)")


def compose_unset_vars(service: str, env: str) -> list[str]:
    """${VAR}s the service's compose files need that nothing sets. Compose itself only warns and puts in an
    empty string, so the container starts with a blank password, port or path. ${VAR:-default} has a fallback;
    ${VAR:?message} must be non-empty. Full-line comments and $$ (a literal $) are skipped."""
    defined = {**load_env_file(SERVICES_DIR / service / ".env"), **compose_env(service)}
    problems: dict[str, str] = {}
    for f in compose_files(service, env):
        if not f.is_file():
            continue
        text = "\n".join(line for line in f.read_text(encoding="utf-8").splitlines() if not line.lstrip().startswith("#"))
        for m in _COMPOSE_VAR.finditer(text.replace("$$", "")):
            name, op, msg = m.group(1) or m.group(4), m.group(2) or "", m.group(3) or ""
            val = defined.get(name)
            if op in (":-", "-", ":+", "+"):
                continue
            if op == ":?" and not val:
                problems[name] = f"{f.name} needs {name}" + (f": {msg}" if msg else " to be set")
            elif op == "?" and val is None:
                problems[name] = f"{f.name} needs {name}" + (f": {msg}" if msg else " to be set")
            elif not op and val is None:
                problems[name] = f"{f.name} uses ${{{name}}}, but no .env sets it (Compose would put in an empty value)"
    return [problems[k] for k in sorted(problems)]


def shared_dependencies(service: str) -> tuple[list[str], frozenset[str]]:
    """The shared database/cache services this one logs in to, and the keys of its .env that hold that login."""
    entry = _SERVICES_BY_SLUG.get(service, {})
    deps: list[str] = []
    keys: set[str] = set()
    if (spec := entry.get("shared_db")) and not shared_db_external(service):
        deps.append(SHARED_DB_SERVICES[spec["engine"]])
        keys |= {spec[k] for k in ("db", "user", "password") if not spec[k].startswith("=")}
    if (spec := entry.get("shared_cache")) and not shared_cache_external(service):
        deps.append(SHARED_CACHE_SERVICE)
        keys |= {spec[k] for k in ("user", "password", "prefix") if not spec[k].startswith("=")}
    return deps, frozenset(keys)


def restore_missing_env(service: str) -> None:
    """A service's .env is gone but a snapshot holds it: put it back (missing files only, nothing replaced), the
    same way 'up' brings back lost data."""
    rel = f"services/{service}/.env"
    for snap in reversed(list_snapshots(service)):
        archive = next(snap.glob("config_*.tar.gz"), None)
        if archive is None:
            continue
        try:
            held = rel in archive_members(archive)
        except (OSError, tarfile.TarError):
            return
        if held:
            info(f"{service}: {rel} is missing, snapshot {snap.name} has it: putting it back...")
            restore_config_archive(archive, overwrite=False)
        return


def service_config_problems(service: str, env: str, repair: bool = True) -> tuple[list[str], list[str]]:
    """(errors, warnings) for one service's own config: its .env and its compose files' variables. repair puts a
    missing .env back from a snapshot first; check-config passes False, as it changes nothing."""
    d = SERVICES_DIR / service
    example, env_path = d / ".env.example", d / ".env"
    if repair and example.is_file() and not env_path.is_file() and BACKUP_ROOT:
        restore_missing_env(service)
    if example.is_file() and not env_path.is_file():
        return [f"services/{service}/.env is missing: create it with 'make env s={service}' and fill it in,"
                f" or bring it back from a snapshot with 'restore {service}'"], []
    _, login_keys = shared_dependencies(service)
    errors, warnings = env_file_problems(env_path, example, service, login_keys) if example.is_file() else ([], [])
    errors += compose_unset_vars(service, env)
    return errors, warnings


def root_config_problems() -> tuple[list[str], list[str]]:
    """(errors, warnings) for the root .env against the root .env.example."""
    example = BASE_DIR / ".env.example"
    if not example.is_file():
        return [], []
    errors, warnings = env_file_problems(BASE_DIR / ".env", example, None)
    if LOCAL_ACCESS:  # DOMAIN isn't used, so the example's value is fine
        errors = [e for e in errors if not e.startswith("DOMAIN ")]
    return errors, warnings


def config_ready(service: str, env: str, repair: bool = True) -> bool:
    """Whether a service's config lets it start: the root .env, its own .env and compose variables, and the
    shared database/cache it logs in to. Prints what is wrong (once per run per service); values never shown."""
    if service in _CONFIG_RESULTS:
        return _CONFIG_RESULTS[service]
    # First: putting a missing .env back from a snapshot clears _CONFIG_RESULTS (restore_config_archive).
    errors, warnings = service_config_problems(service, env, repair)
    _CONFIG_RESULTS[service] = True  # a dependency cycle can't recurse forever
    if _ROOT_CONFIG not in _CONFIG_RESULTS:
        root_errors, root_warnings = root_config_problems()
        report_config("root .env", root_errors, root_warnings)
        _CONFIG_RESULTS[_ROOT_CONFIG] = not root_errors
    deps, _ = shared_dependencies(service)
    errors += [f"uses {dep}, whose config is not ready (above)" for dep in deps if not config_ready(dep, env, repair)]
    if not _CONFIG_RESULTS[_ROOT_CONFIG]:
        errors.append("the root .env is not ready (above)")
    report_config(service, errors, warnings)
    _CONFIG_RESULTS[service] = not errors
    return not errors


def report_config(name: str, errors: list[str], warnings: list[str]) -> None:
    for w in warnings:
        warn(f"{name}: {w}")
    if errors:
        error(f"{name}: config not ready:")
        for e in errors:
            error(f"    {e}")


def do_check_config(targets: list[str], env: str) -> int:
    """`check-config [service ...]`: run the start-up config check without starting anything. With no service
    named, every service that has a .env (the ones set up on this machine). Exit 1 if any is not ready."""
    names = targets or sorted(p.parent.name for p in SERVICES_DIR.glob("*/.env"))
    unknown = [n for n in names if not (SERVICES_DIR / n).is_dir()]
    if unknown:
        error(f"no such service: {', '.join(unknown)}")
        return 1
    root_errors, root_warnings = root_config_problems()  # also on a fresh install with no service .env yet
    report_config("root .env", root_errors, root_warnings)
    _CONFIG_RESULTS[_ROOT_CONFIG] = not root_errors
    bad = [n for n in names if not config_ready(n, env, repair=False)]
    if root_errors:
        bad.append("root .env")
    for n in names:
        if n not in bad:
            success(f"{n}: config ready")
    if not root_errors:
        success("root .env: config ready")
    if not targets:
        info("checked the root .env and every service with a .env; name one to check a service that has none yet")
    return 1 if bad else 0


def check_data_mounts(service: str) -> bool:
    """Refuse to start a service whose host data paths sit on an fstab mount
    that isn't mounted, or is mounted read-only. Both data drives here are
    'nofail', so the host boots fine without them — and a container started
    then silently binds the empty directory *under* the mountpoint (writes
    land on the root disk), or gets EROFS on every upload (NTFS falls back to
    read-only after a Windows Fast Startup/hibernate). Checks DATA_ROOT plus
    every path-valued var in the service's own .env (UPLOAD_LOCATION,
    MEDIA_ROOT, ...), since those secondary roots aren't auto-injected."""
    mountpoints = fstab_mountpoints()
    if not mountpoints:
        return True
    svc_dir = SERVICES_DIR / service
    paths = [data_root_for(service)] + [p for k in managed_path_keys(service) if (p := service_path(service, k))]
    for key, val in load_env_file(svc_dir / ".env").items():
        if key != "DATA_ROOT" and val.startswith(("/", "./", "../", "~")):
            paths.append(service_path(service, key) or _env_path(service, val))

    problems = set()
    for p in paths:
        real = os.path.realpath(p)
        mp = fstab_mount_of(p, mountpoints)
        if mp is None:
            continue
        if not os.path.ismount(mp):
            problems.add(f"{mp} is not mounted (needed by {real})")
        elif os.statvfs(mp).f_flag & os.ST_RDONLY:
            problems.add(f"{mp} is mounted read-only (needed by {real})")
    for msg in sorted(problems):
        error(f"{service}: {msg}")
    if problems:
        error(f"Not starting {service} — fix the mount first (see docs/08-maintenance.md 'Boot safety')")
    return not problems


def restore_lost_state(service: str) -> None:
    """The partial-loss case do_up's auto-restore does not cover: service_data/data/<service>/ survived (it
    lives on the HDD) but the Docker volumes (on the SSD) are gone, e.g. after an SSD wipe. The auto-restore
    only fires when the data folder, the volumes AND the database are all missing, so such a service started
    against an empty database, and the next nightly snapshot then recorded that empty state and would
    have pruned the good ones (Uptime Kuma, 2026-10-06). So: restore each named volume the newest snapshot
    holds and Docker lacks, and a shared database that is gone. Present volumes are never touched."""
    snaps = list_snapshots(service)
    if not snaps:
        return
    latest = snaps[-1]
    for base, f in volume_archives(latest):
        if BACKEND.volume_exists(base):
            continue
        info(f"{service}: volume {base} is missing but snapshot {latest.name} holds it — restoring it before starting (pass --fresh to start blank instead)...")
        BACKEND.volume_create(base)
        if not BACKEND.untar_into_volume(base, f):
            error(f"  failed to restore volume {base}")
    c = shared_db_creds(service)
    if c and any(latest.glob(f"{service}_shareddb_*")) and not shared_db_exists(service):
        info(f"{service}: its database on {c['container']} is missing but snapshot {latest.name} holds it — restoring it before starting...")
        restore_shared_db(service, latest)


def do_up(service: str, env: str, profile: str | None, exclude: list[str] | None = None, fresh: bool = False,
          check_config: bool = True) -> bool:
    """Start a service. check_config=False only to restart a service that was running a moment ago with the same
    config (backup's restart), so a config problem never leaves it stopped."""
    d = SERVICES_DIR / service
    if not d.is_dir():
        error(f"Service '{service}' not found")
        return False
    if check_config and not config_ready(service, env):
        error(f"Not starting {service}: fix its config first (check again without starting: make check-config s={service})")
        return False

    if not check_data_mounts(service):
        return False
    if service == STORE_WEB_SERVICE and (problem := store_problem()):
        error(f"Not starting {service}: {problem}")
        return False
    ensure_wg_tunnel_ready(service, env)

    # Start the app's shared database server (if it uses one) before the
    # auto-restore check below, which needs to ask it whether the app's
    # database exists. Provisioning waits until after that check — creating
    # the database first would make a fresh app look like it has data.
    if not shared_db_ready(service, env, provision=False):
        return False

    if not fresh:
        service_data_dir = data_root_for(service)
        # Cheap dir check first — only pay for the docker-volume-ls call when
        # the dir is already missing ('and' short-circuits), so a routine up
        # on an already-live service skips the subprocess call entirely.
        # do_restore is defined later in the file but that's fine — resolved
        # at call time, not def time. Its own was_running branch may call
        # back into do_up once if a live container's volume was deleted out
        # from under it — safe, terminates because restored state is no
        # longer "fresh" on that second pass.
        if (
            not service_data_dir.is_dir()
            and not BACKEND.volumes_for_project(service)
            and not (shared_db_creds(service) and shared_db_exists(service))
        ):
            snaps = list_snapshots(service)
            if snaps:
                info(f"{service} has no live volumes or data on disk — restoring latest snapshot ({snaps[-1].name}) before starting (pass --fresh to start blank instead)...")
                do_restore(service, env, profile)
        else:
            restore_lost_state(service)

    if not provision_shared_db(service) or not provision_shared_cache(service):
        return False

    stop_proxy_conflict(service, env)
    # Landing bakes env vars into HTML at startup; nginx-plain runs envsubst
    # on templates. Both need a full container restart to pick up config
    # changes — this is an internal config-reload mechanic, not the user
    # asking to stop the service, so skip the auto-backup for it.
    if service in ("landing", "nginx-plain"):
        do_down(service, env, None, no_backup=True)
    # Checked before compose: its "port in use" retry below kills whatever holds the port, and on 80 that is
    # likely the user's own web server.
    if service == "nginx-plain" and not LOCAL_ACCESS and DOMAIN == "localhost":
        warn("DOMAIN is localhost but ACCESS is internet: set your domain, or ACCESS=local, in the root .env")
    key, port = ("PROXY_PORT", PROXY_PORT) if PLAIN_HTTP or not HOME_NETWORK else ("HTTPS_PORT", HTTPS_PORT)
    if service == "nginx-plain" and (LOCAL_ACCESS or HOME_NETWORK) and local_port_taken(int(port)):
        other = "8180" if key == "PROXY_PORT" else "8444"
        error(f"Port {port} is already used by another program on this machine: stop it, or set "
              f"{key}={other} in the root .env (apps then open at {URL_SCHEME}://<app>.{DOMAIN}:{other})")
        return False

    files = compose_files(service, env)
    cenv = compose_env(service)

    # Create DATA_ROOT as the host user before compose does. Docker creates a
    # missing bind-mount source as root — on a fresh clone that made
    # service_data/ and service_data/data/ root-owned, and the next down/reset
    # then died with PermissionError creating service_data/backup/. Only for
    # services that actually mount DATA_ROOT: an empty dir would otherwise
    # look like live data to the auto-restore check above on the next up.
    texts = [f.read_text() for f in files if f.is_file()]
    if any("DATA_ROOT" in t for t in texts):
        data_root_for(service).mkdir(parents=True, exist_ok=True)
    # The other path settings (MEDIA_ROOT, CACHE_ROOT, ...) the same way, for the same reason.
    for key in managed_path_keys(service):
        if key != "DATA_ROOT" and any("${" + key in t for t in texts) and (p := service_path(service, key)):
            p.mkdir(parents=True, exist_ok=True)
    for folder in mounted_subfolders(service, texts):
        folder.mkdir(parents=True, exist_ok=True)
    if service == "nginx-plain":
        write_shortcuts()

    if profile:
        info(f"Starting {service} ({env}) --profile {profile}...")
    elif exclude:
        info(f"Starting {service} ({env}), excluding {', '.join(exclude)}...")
    else:
        info(f"Starting {service} ({env})...")

    ok, out = BACKEND.compose_up(files, cenv, profile, exclude=exclude)
    if out:
        print(out)

    if not ok:
        m = re.search(r"listen tcp [^:]+:(\d+)", out)
        if m:
            port = m.group(1)
            warn(f"Port {port} in use — freeing process and retrying...")
            if shutil.which("fuser"):
                subprocess.run(["sudo", "fuser", "-k", f"{port}/tcp"], capture_output=True)
            time.sleep(1)
            ok, out = BACKEND.compose_up(files, cenv, profile, exclude=exclude)
        # Podman quirk: 'internal libpod error' is thrown during dependency-
        # chain tracking but containers still start. Fall through to
        # wait_healthy to verify actual container state rather than treating
        # it as a hard failure.
        if not ok:
            if "internal libpod error" not in out:
                return False
            warn("Podman dependency tracking error — checking container status...")

    return wait_healthy(service)


def do_precreate(service: str, env: str, profile: str | None, update: bool = False) -> bool:
    """Creates a service's containers without starting them — so it shows
    up as a stack in Portainer (which auto-detects any compose project by
    its container labels, running or not) and can be started from there
    later, without ever needing Portainer's own API/credentials. Skips
    services that already have containers (running or previously started)
    so this never touches/recreates anything already in use — unless
    update=True (--update), which force-recreates a not-currently-running
    service's containers so a later .env/compose edit actually takes
    effect. Still refuses to touch a service that's currently running —
    use 'up' (which force-recreates on config change) for that instead."""
    d = SERVICES_DIR / service
    if not d.is_dir():
        error(f"Service '{service}' not found")
        return False

    all_names = BACKEND.all_container_names()
    has_containers = any(re.match(rf"^{re.escape(service)}(-|$)", n) for n in all_names)
    if has_containers and not update:
        info(f"{service} already has containers — skipping (use 'up' to start it, or 'precreate --update' to rebuild)")
        return True
    if has_containers and service in get_running_services():
        warn(f"{service} is currently running — skipping (stop it first, or use 'up' to apply the new .env)")
        return True

    files = compose_files(service, env)
    cenv = compose_env(service)
    # Precreate everything a service defines, including profile-gated
    # containers (e.g. GitLab's runner profile) — the point is
    # making the whole thing visible/startable in Portainer, not
    # replicating 'up's normal profile-gating.
    cenv.setdefault("COMPOSE_PROFILES", "*")

    verb = "Rebuilding" if (has_containers and update) else "Pre-creating"
    if profile:
        info(f"{verb} {service} ({env}) --profile {profile}...")
    else:
        info(f"{verb} {service} ({env})...")

    ok, out = BACKEND.compose_create(files, cenv, profile, force_recreate=update)
    if out:
        print(out)
    return ok


def do_down(service: str, env: str, profile: str | None, no_backup: bool = False, force_snapshot: bool = False) -> bool:
    # env is unused here (compose_files_all tears down both dev/prod
    # regardless) — kept in the signature so do_up/do_down/do_update/
    # do_restart/do_backup/do_restore all share one uniform call shape.
    #
    # Snapshot only if the service was actually running: a stopped service's
    # last snapshot (taken when it stopped) is still current, and
    # re-snapshotting it just churns BACKUP_RETENTION (pushing out older,
    # different snapshots) and — for a shared-db app whose server is down —
    # writes an incomplete one with no database dump (both seen 2026-10-02
    # after a `down all`). do_backup/do_reset pass force_snapshot=True: an
    # explicit backup, or a reset about to delete data, always snapshots.
    d = SERVICES_DIR / service
    if not d.is_dir():
        error(f"Service '{service}' not found")
        return False

    was_running = any(re.match(rf"^{re.escape(service)}(-|$)", n) for n in BACKEND.running_container_names())
    files = compose_files_all(service)
    cenv = compose_env(service)

    if profile:
        info(f"Stopping {service} --profile {profile}...")
    else:
        info(f"Stopping {service}...")
    if not BACKEND.compose_down(files, cenv, profile):
        # It used to report "stopped" anyway, so restore went on to overwrite the volumes of a still-running
        # database.
        error(f"{service}: docker compose down failed — it may still be running; no snapshot taken")
        return False

    success(f"{service} stopped")

    if no_backup:
        pass
    elif was_running or force_snapshot:
        return backup_service(service)  # stopped either way; False = the snapshot failed
    else:
        info(f"  {service} was already stopped — its last snapshot is still current, not taking another")

    return True


def do_update(service: str, env: str, profile: str | None = None) -> bool:
    # profile is unused — update always pulls/recreates the base service, no
    # profile-scoped variant — kept for the same uniform call shape as above.
    d = SERVICES_DIR / service
    if not d.is_dir():
        error(f"Service '{service}' not found")
        return False
    if not check_data_mounts(service):
        return False

    if not shared_db_ready(service, env):
        return False

    files = compose_files(service, env)
    cenv = compose_env(service)
    if service == "nginx-plain":
        write_shortcuts()

    info(f"Pulling latest images for {service}...")
    if not BACKEND.compose_pull(files, cenv):
        warn(f"Pull had issues for {service} — continuing with recreate anyway")

    info(f"Recreating {service} ({env})...")
    ok, out = BACKEND.compose_up(files, cenv, None, force_recreate=True)
    if out:
        print(out)
    if not ok:
        return False

    return wait_healthy(service)


def do_restart(service: str, env: str, profile: str | None) -> bool:
    d = SERVICES_DIR / service
    if not d.is_dir():
        error(f"Service '{service}' not found")
        return False
    if not check_data_mounts(service):
        return False

    if not shared_db_ready(service, env):
        return False

    files = compose_files(service, env)
    cenv = compose_env(service)
    if service == "nginx-plain":
        write_shortcuts()

    if profile:
        info(f"Restarting {service} ({env}) --profile {profile}...")
    else:
        info(f"Restarting {service} ({env})...")

    ok, out = BACKEND.compose_up(files, cenv, profile, force_recreate=True)
    if out:
        print(out)
    if not ok:
        return False

    return wait_healthy(service)


def do_backup(service: str, env: str, profile: str | None) -> bool:
    """Explicit backup command — 'down' now backs up automatically as part of
    stopping, so this just reuses that: stop (which snapshots), then restart
    if it was running. Kept as its own command for backing up without wanting
    to think about whether the service happens to be running right now."""
    d = SERVICES_DIR / service
    if not d.is_dir():
        error(f"Service '{service}' not found")
        return False

    was_running = service in get_running_services()

    # A stopped app's shared server may be down too; the snapshot needs it
    # up to dump the app's database. main() releases it again afterwards.
    if not shared_db_ready(service, env, provision=False):
        return False

    ok = do_down(service, env, profile, no_backup=False, force_snapshot=True)
    # A service the backup stopped and couldn't start again is a failure too: the nightly timer alerts on it.
    if was_running and not do_up(service, env, profile, check_config=False):
        error(f"  {service} was snapshotted but did not start again")
        ok = False

    return ok


def do_restore(service: str, env: str, profile: str | None, snapshot: str | None = None, with_config: bool = False) -> bool:
    """Put a snapshot back. Config files (.env, ...) are written only where missing, unless with_config:
    then a file that differs is replaced and kept as <name>.pre-restore-<ts>."""
    d = SERVICES_DIR / service
    if not d.is_dir():
        error(f"Service '{service}' not found")
        return False

    if snapshot:
        backup_dir = BACKUP_ROOT / service / snapshot
        if not backup_dir.is_dir():
            error(f"Snapshot '{snapshot}' not found for {service} (run: snapshots {service} to list them)")
            return False
    else:
        snaps = list_snapshots(service)
        if not snaps:
            warn(f"No backup found for {service} — skipping")
            return True
        backup_dir = snaps[-1]

    # Back up whatever's there right now before overwriting it — do_down
    # does this automatically as part of stopping.
    was_running = service in get_running_services()
    # A running service is started again afterwards, and the restore keeps an existing .env as it is (unless
    # with_config), so its config is checked before anything is stopped. A stopped service is never started here:
    # getting its data back must not wait on its config.
    if was_running and (d / ".env").is_file() and not with_config and not config_ready(service, env):
        error(f"Not restoring {service}: it is running and couldn't start again afterwards. Fix its config first,"
              " stop it first, or take the snapshot's copy with --with-config")
        return False
    if was_running and not do_down(service, env, profile, no_backup=False):
        error(f"  the safety snapshot of {service} failed: nothing restored, starting it again as it was")
        error(f"  (to restore anyway: 'down {service} --no-backup', then 'restore {service}')")
        do_up(service, env, profile, check_config=False)
        return False

    info(f"Restoring {service} from snapshot {backup_dir.name}...")
    ok = True
    # The data folder: service_data_<ts>.tar.gz, or service_data.tar.gz in snapshots from before the suffix.
    data_archive = next((f for f in sorted(backup_dir.glob("service_data*.tar.gz"))
                         if ARCHIVE_TS_SUFFIX.sub("", f.name[: -len(".tar.gz")]) == "service_data"), None)
    if data_archive:
        if BACKEND.untar_into_dir(data_archive, data_root_for(service)):
            success(f"  restored service_data for {service}")
        else:
            error(f"  failed to restore service_data for {service}")
            ok = False
    for base, f in volume_archives(backup_dir):
        if not BACKEND.volume_exists(base):
            BACKEND.volume_create(base)
        if BACKEND.untar_into_volume(base, f):
            success(f"  restored volume {base}")
        else:
            error(f"  failed to restore volume {base}")
            ok = False

    # At most one per snapshot. Found by glob, not by the folder's name: a renamed folder (reset-backup-<ts>,
    # pre-upgrade-...) no longer matches the timestamp in the file name. Restored after the safety snapshot, so
    # with --with-config that snapshot holds the copies about to be replaced.
    config = next(backup_dir.glob("config_*.tar.gz"), None)
    if config and not restore_config_archive(config, overwrite=with_config):
        ok = False

    if any(backup_dir.glob(f"{service}_shareddb_*")):
        if shared_db_ready(service, env, provision=False):
            if not restore_shared_db(service, backup_dir):
                ok = False
        else:
            ok = False

    # Mirror do_backup: put the service back the way it was found, so
    # 'restore' never leaves something the caller didn't ask to stop. The config the snapshot brought back
    # (--with-config, or a .env that was missing) can't be checked before the stop, so a problem in it is
    # reported and the service starts anyway, as it was running.
    if was_running and not config_ready(service, env):
        warn(f"  {service} was running: starting it again despite the config problems above (fix them soon)")
    if was_running and not do_up(service, env, profile, check_config=False):
        error(f"  {service} was restored but did not start again")
        ok = False

    return ok


def do_reset(service: str, env: str, profile: str | None) -> bool:
    """Fresh start with a safety net: snapshot everything the service owns,
    verify the snapshot really holds it, then wipe exactly that service and
    start it blank. 'restore <service>' undoes it.

    Wipes: the service's named volumes, service_data/data/<service>/, and —
    for an app on a shared database server — its own database(s) and login
    there (other apps on that server are untouched). Does NOT touch secondary
    data roots outside service_data/data (immich UPLOAD_LOCATION, jellyfin
    MEDIA_ROOT, ...): those hold bulk media, not app state."""
    if service in SHARED_DB_SERVICES.values():
        error(f"{service} is a shared database server — reset the services that use it instead")
        return False
    d = SERVICES_DIR / service
    if not d.is_dir():
        error(f"Service '{service}' not found")
        return False

    c = shared_db_creds(service)
    ext = shared_db_external(service)
    if ext:
        warn(f"{service}: its database on outside host {ext} (DB_HOST) is NOT wiped or snapshotted by reset —")
        warn("  reset it on that provider if a truly fresh start is wanted.")
    # The snapshot below needs the shared server up to dump the app's database.
    if c and not shared_db_ready(service, env, provision=False):
        return False

    vols = BACKEND.volumes_for_project(service)
    data_dir = data_root_for(service)
    has_db = bool(c) and shared_db_exists(service)
    before = set(list_snapshots(service))

    # 1. Snapshot (do_down stops the service and snapshots it, whether or
    #    not it was running — stopped containers still hold volumes).
    info(f"Resetting {service}: snapshotting first...")
    if not do_down(service, env, profile or "*", no_backup=False, force_snapshot=True):
        error(f"  snapshot of {service} failed — nothing deleted")
        return False

    # 2. Verify the snapshot holds everything about to be deleted. Pruning
    #    can't remove it: it's the newest.
    if vols or data_dir.is_dir() or has_db:
        new = sorted(set(list_snapshots(service)) - before)
        if not new:
            error(f"  no snapshot was written for {service} — nothing deleted")
            return False
        names = {p.name for p in new[-1].iterdir()}
        missing = [v for v in vols if not any(n.startswith(f"{v}_") for n in names)]
        if data_dir.is_dir() and not any(n.startswith("service_data_") for n in names):
            missing.append("service_data")
        if has_db and not any(n.startswith(f"{service}_shareddb_") for n in names):
            missing.append(f"{c['container']}/{c['db']}")
        if missing:
            error(f"  snapshot {new[-1].name} is missing {', '.join(missing)} — nothing deleted")
            return False
        success(f"  snapshot verified: {new[-1]}/")
        # Keep it out of regular retention: it's the only copy of the data
        # about to be wiped, and later downs/backups would otherwise push it
        # out. Renamed, not copied — same data, no extra disk.
        kept = new[-1].with_name(f"reset-backup-{new[-1].name}")
        new[-1].rename(kept)
        prune_reset_backups(service)
        success(f"  kept as {kept}/ (never pruned by BACKUP_RETENTION; newest {RESET_BACKUP_RETENTION} reset backups kept)")
    else:
        kept = None

    # 3. Wipe exactly this service.
    ok = True
    for v in vols:
        if BACKEND.volume_remove(v):
            success(f"  removed volume {v}")
        else:
            error(f"  couldn't remove volume {v}")
            ok = False
    if data_dir.is_dir():
        if BACKEND.remove_dir(data_dir):
            success(f"  removed {data_dir}/")
        else:
            error(f"  couldn't remove {data_dir}/")
            ok = False
    if has_db and drop_shared_db(service):
        success(f"  dropped {service}'s database and login on {c['container']}")
    elif has_db:
        ok = False
    if not drop_shared_cache(service):
        ok = False
    if not ok:
        error(f"  {service} was only partly wiped — not starting it; 'restore {service}' brings the snapshot back")
        return False

    # 4. Start blank (provisioning creates a new empty database).
    info(f"Starting {service} fresh...")
    started = do_up(service, env, profile, fresh=True)
    if kept:
        info(f"  undo with: uv run homeserver.py {env} restore {service} --snapshot {kept.name}")
    return started


def do_dump(service: str, env: str, profile: str | None) -> bool:
    """Logical pg_dump of <service>-db into service_data/db_dump/<service>/<ts>/
    — the source dump 'migrate' restores from for a Debian->Alpine (or any
    other Postgres image) migration. Requires the DB container running."""
    ext = shared_db_external(service)
    if ext:
        error(f"{service}'s database is on outside host {ext} (DB_HOST) — dump it with that provider's tools (pg_dump/mariadb-dump against {ext})")
        return False
    c = shared_db_creds(service)
    if c:
        if BACKEND.container_status(c["container"]) != "running":
            error(f"{c['container']} is not running — start {service} first")
            return False
        ts = time.strftime("%Y%m%d-%H%M%S")
        dump_dir = DB_DUMP_ROOT / service / ts
        dump_dir.mkdir(parents=True, exist_ok=True)
        info(f"Dumping {service}'s database(s) from {c['container']} -> service_data/db_dump/{service}/{ts}/")
        # No roles file: the app's role is recreated from its .env by
        # provision_shared_db, and a --roles-only dump of a shared server
        # would carry every other app's role and password with it.
        return dump_shared_db(service, dump_dir, ts)

    db_container = f"{service}-db"
    if BACKEND.container_status(db_container) != "running":
        error(f"{db_container} is not running — start {service} first")
        return False

    service_env = load_env_file(SERVICES_DIR / service / ".env")
    # Immich names its database variables DB_USERNAME/DB_DATABASE_NAME (the
    # names its own server reads) instead of POSTGRES_USER/POSTGRES_DB.
    user = service_env.get("POSTGRES_USER") or service_env.get("DB_USERNAME")
    db = service_env.get("POSTGRES_DB") or service_env.get("DB_DATABASE_NAME")
    if not user or not db:
        error(f"services/{service}/.env has no POSTGRES_USER/POSTGRES_DB (or DB_USERNAME/DB_DATABASE_NAME) — not a standard Postgres service")
        return False

    ts = time.strftime("%Y%m%d-%H%M%S")
    dump_dir = DB_DUMP_ROOT / service / ts
    dump_dir.mkdir(parents=True, exist_ok=True)
    # Timestamp in the filename too (not just the parent dir) — same
    # reasoning as backup_service, so the file keeps its identity if ever
    # copied out of its dump folder.
    fname = f"{service}_{ts}.dump"
    dump_file = dump_dir / fname

    info(f"Dumping {db_container} ({user}/{db}) -> service_data/db_dump/{service}/{ts}/{fname}")
    ok, data, err = BACKEND.db_pg_dump(db_container, user, db)
    if not ok:
        error(f"  pg_dump failed: {err}")
        return False

    write_private(dump_file, data)
    success(f"  dumped {len(data):,} bytes")

    # Roles are cluster-wide, not captured by the per-database dump above —
    # an app can authenticate as a role that isn't POSTGRES_USER (e.g. one
    # created ad-hoc during its own first-run setup, like Nextcloud's
    # 'oc_admin'), and without this that role silently never gets recreated
    # in a migrated/restored cluster. Best-effort: don't fail the whole dump
    # if this one part doesn't work, since pg_dump above already succeeded.
    roles_ok, roles_data, roles_err = BACKEND.db_pg_dumpall_roles(db_container, user)
    if roles_ok:
        roles_file = dump_dir / f"{service}_roles_{ts}.sql"
        write_private(roles_file, roles_data)
        success(f"  dumped roles ({len(roles_data):,} bytes)")
    else:
        warn(f"  pg_dumpall --roles-only failed (continuing without it): {roles_err}")

    return True


def do_migrate(service: str, env: str, profile: str | None, image_override: str | None = None) -> bool:
    """Migrate <service>-db to a different Postgres image using the latest
    dump from 'dump' — never reuses the old volume's data files directly
    (glibc/musl collation mismatch risk), see homeserver-postgres skill.
    Stops the service, swaps compose.yml's image tag and renames the
    postgres volume, starts the DB alone on a fresh volume, restores the
    dump into it, then brings the rest of the service back up. Leaves the
    old volume in place — remove it manually once you've verified this
    worked (see the message printed at the end).

    image_override (--image): explicit target tag or full 'repo:tag'. Without
    it, the image line must be the plain official 'postgres:<tag>' (no
    registry/path prefix) and the default transform is appending '-alpine'.
    A prefixed image (a custom/extended build, e.g. immich's vectorchord/
    pgvector fork) is never auto-inferred — there's no way to know whether
    that specific fork even publishes an alpine (or any other) variant, so
    --image is required for those."""
    if shared_db_creds(service):
        error(f"{service} keeps its database on {shared_db_creds(service)['container']} — migrate only handles a per-service <service>-db container")
        return False
    dumps = list_dumps(service)
    if not dumps:
        error(f"No dump found for {service} — run 'dump {service}' first")
        return False
    dump_files = sorted(dumps[-1].glob("*.dump"))
    if not dump_files:
        error(f"Dump file missing in {dumps[-1]}")
        return False
    dump_file = dump_files[0]

    compose_path = SERVICES_DIR / service / "compose.yml"
    if not compose_path.is_file():
        error(f"{compose_path} not found")
        return False
    text = compose_path.read_text(encoding="utf-8")

    # Captures an optional registry/path prefix separately from the bare
    # "postgres" repo name, so the plain official image (no prefix) and a
    # custom/extended fork (any prefix) can be told apart and handled
    # differently — see image_override docs above.
    m = re.search(r"image:\s*((?:[\w./-]+/)?postgres):([\w.-]+)\n", text)
    if not m:
        error(f"No '.../postgres:<tag>' image line found in {service}/compose.yml — not a Postgres service")
        return False
    repo, tag = m.group(1), m.group(2)
    old_full = f"{repo}:{tag}"

    if image_override:
        new_full = image_override if ":" in image_override else f"{repo}:{image_override}"
        if new_full == old_full:
            error(f"{service}-db is already on {old_full}")
            return False
        new_tag = new_full.split(":", 1)[1]  # only used for the volume-name suffix below
    elif repo != "postgres":
        error(
            f"{service}-db uses a custom Postgres image ({old_full}) — auto '-alpine' inference only "
            "applies to the plain official image. Specify the target explicitly: --image <repo:tag>"
        )
        return False
    elif tag.endswith("-alpine"):
        error(f"{service}-db is already on an alpine tag ({old_full}) — pass --image for a different target")
        return False
    else:
        new_tag = f"{tag}-alpine"
        new_full = f"{repo}:{new_tag}"

    vol_m = re.search(r"-\s*([\w-]+):/var/lib/postgresql\b", text)
    if not vol_m:
        error(f"Could not find the Postgres volume mount (:/var/lib/postgresql) in {service}/compose.yml")
        return False
    old_vol = vol_m.group(1)
    # Keep the plain '-alpine' suffix for the default case (matches the
    # already-established naming on forgejo/guacamole/nextcloud); a custom
    # --image target gets its sanitized tag as the suffix instead, since
    # 'alpine' alone wouldn't mean anything for e.g. a version bump.
    vol_suffix = "alpine" if new_tag == f"{tag}-alpine" else re.sub(r"[^a-zA-Z0-9]+", "-", new_tag).strip("-")
    new_vol = f"{old_vol}-{vol_suffix}"

    service_env = load_env_file(SERVICES_DIR / service / ".env")
    user = service_env.get("POSTGRES_USER")
    db = service_env.get("POSTGRES_DB")
    if not user or not db:
        error(f"services/{service}/.env has no POSTGRES_USER/POSTGRES_DB")
        return False

    info(f"Migrating {service}-db: {old_full} -> {new_full} (volume {old_vol} -> {new_vol})")

    was_running = service in get_running_services()
    if not do_down(service, env, profile, no_backup=False):
        error(f"  the snapshot of {service} failed: not migrating")
        if was_running:
            do_up(service, env, profile, check_config=False)
        return False

    # Two targeted, anchored substitutions rather than a blanket rename of
    # every occurrence of old_vol — avoids accidentally touching another
    # volume name that happens to share old_vol as a prefix.
    new_text = text.replace(f"image: {old_full}", f"image: {new_full}", 1)
    new_text, n1 = re.subn(
        rf"^(\s*-\s*){re.escape(old_vol)}(:/var/lib/postgresql\b)", rf"\g<1>{new_vol}\g<2>",
        new_text, count=1, flags=re.MULTILINE,
    )
    new_text, n2 = re.subn(
        rf"^(\s*){re.escape(old_vol)}(:\s*)$", rf"\g<1>{new_vol}\g<2>",
        new_text, count=1, flags=re.MULTILINE,
    )
    if n1 == 0 or n2 == 0:
        error(f"Couldn't safely rename volume '{old_vol}' in compose.yml (mount line found: {bool(n1)}, declaration found: {bool(n2)}) — aborting before writing anything")
        return False
    compose_path.write_text(new_text, encoding="utf-8")

    files = compose_files(service, env)
    cenv = compose_env(service)
    db_container = f"{service}-db"

    info(f"Starting fresh {db_container} on the new volume...")
    ok, out = BACKEND.compose_up(files, cenv, None, only=[db_container])
    if not ok:
        error(f"  failed to start {db_container}: {out}")
        return False
    if not wait_container_healthy(db_container):
        error(f"  {db_container} did not become healthy on the fresh volume")
        return False

    # Apply the roles dump (if 'dump' captured one) before the main restore,
    # so any role the app authenticates as beyond POSTGRES_USER (e.g.
    # Nextcloud's ad-hoc 'oc_admin') exists before the app ever tries to
    # connect. Best-effort — older dumps predating this fix won't have one.
    roles_files = sorted(dumps[-1].glob("*_roles_*.sql"))
    if roles_files:
        info(f"Applying roles from {roles_files[0].name}...")
        ok, err = BACKEND.db_psql_apply(db_container, user, db, roles_files[0].read_bytes())
        if not ok:
            warn(f"  applying roles had issues (continuing — 'role already exists' for POSTGRES_USER/postgres is expected): {err}")
        else:
            success("  roles applied")

    info(f"Restoring {dump_file.parent.name} into {db_container}...")
    ok, err = BACKEND.db_pg_restore(db_container, user, db, dump_file.read_bytes())
    if not ok:
        error(f"  pg_restore failed: {err}")
        return False
    success("  restore complete")

    up_ok = True
    if was_running:
        up_ok = do_up(service, env, profile)
        if not up_ok:
            error(f"  restore succeeded but bringing {service} back up failed — the DB has your data, but check `dev logs {service}` and re-run `dev up {service}` yourself")

    old_full_vol = f"{service}_{old_vol}"
    warn(
        f"Old volume '{old_full_vol}' left in place — verify {service} actually works "
        f"(not just that it started), then remove it: docker volume rm {old_full_vol}"
    )
    return up_ok


def do_logs(service: str, env: str) -> None:
    d = SERVICES_DIR / service
    if not d.is_dir():
        error(f"Service '{service}' not found")
        return

    files = compose_files(service, env)
    cenv = compose_env(service)
    BACKEND.compose_logs_follow(files, cenv)


# ── Disk reclaim (gc) ───────────────────────────────────────────────
#
# Pruning alone (docker system/builder prune) only frees space *inside*
# Docker Desktop's WSL2 VHDX — the .vhdx file on disk never shrinks on its
# own no matter how much you delete inside it. Actually reclaiming that disk
# space needs fstrim (tell the WSL2 VM's filesystem which blocks are free)
# + wsl --shutdown + a diskpart compact pass. See
# docs/08-maintenance.md#reclaiming-disk-space-docker-desktop-on-windows--wsl2
# for the manual version of this procedure this automates.


def _is_windows_admin() -> bool:
    if sys.platform != "win32":
        return False
    try:
        import ctypes  # noqa: PLC0415
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def _find_docker_vhdx() -> Path | None:
    local = os.environ.get("LOCALAPPDATA")
    if not local:
        return None
    # Path/filename depends on Docker Desktop version — try newer first.
    candidates = [
        Path(local) / "Docker" / "wsl" / "disk" / "docker_data.vhdx",
        Path(local) / "Docker" / "wsl" / "data" / "ext4.vhdx",
    ]
    for c in candidates:
        if c.exists():
            return c
    return None


def _gb(n: int) -> float:
    return n / (1024 ** 3)


def _compact_docker_vhdx(vhdx: Path) -> None:
    if not _is_windows_admin():
        warn("Not running as Administrator — diskpart compaction needs elevation")
        warn(f"  (it silently no-ops otherwise). Re-run from an Administrator terminal to compact {vhdx}")
        return

    before = vhdx.stat().st_size
    info("Trimming filesystem inside the WSL2 VM...")
    subprocess.run(["wsl", "-d", "docker-desktop", "-u", "root", "--", "fstrim", "-av"])
    info("Shutting down WSL...")
    subprocess.run(["wsl", "--shutdown"])
    info("Compacting VHDX via diskpart (this can take a minute)...")
    script = f'select vdisk file="{vhdx}"\nattach vdisk readonly\ncompact vdisk\ndetach vdisk\nexit\n'
    with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False) as f:
        f.write(script)
        script_path = f.name
    try:
        subprocess.run(["diskpart", "/s", script_path])
    finally:
        os.unlink(script_path)

    after = vhdx.stat().st_size
    reclaimed = _gb(before - after)
    if reclaimed > 0.05:
        success(f"VHDX compacted: {_gb(before):.2f}GB -> {_gb(after):.2f}GB (reclaimed {reclaimed:.2f}GB)")
    else:
        warn(f"VHDX barely shrank ({_gb(before):.2f}GB -> {_gb(after):.2f}GB)")
        warn("  If this persists, try the export/reimport procedure in docs/08-maintenance.md")


# ── Archive: everything git doesn't hold, in one verified file ──────
#
# `archive <dest-dir>` packs what a fresh clone of this repo can't recreate:
# every git-ignored file in the repo (all .env secrets, local-only notes),
# service_data/ (snapshots — the only copy of the databases, which are named
# Docker volumes — plus live data and db dumps), and a git bundle of the repo
# itself so unpushed commits survive too. Regenerable things are left out.

ARCHIVE_SKIP_IGNORED = ("service_data", ".venv/", "__pycache__/", ".pytest_cache/", ".ruff_cache/", "node_modules/")
ARCHIVE_EXCLUDES = ["service_data/cache", "service_data/media", "*/__pycache__"]


def archive_ignored_paths() -> list[str]:
    """Git-ignored/untracked paths in the repo (directories collapsed), minus
    regenerable ones and service_data (archived separately, from its real
    location). Asks git, so new ignored files are covered automatically."""
    proc = subprocess.run(
        ["git", "-C", str(BASE_DIR), "ls-files", "--others", "--ignored", "--exclude-standard", "--directory"],
        capture_output=True, text=True,
    )
    paths = []
    for line in proc.stdout.splitlines():
        if not line or any(line == skip.rstrip("/") or line.startswith(skip) or f"/{skip}" in f"/{line}" for skip in ARCHIVE_SKIP_IGNORED):
            continue
        paths.append(line.rstrip("/"))
    # Drop entries already covered by a listed parent directory (git lists
    # e.g. both services/photoprism and services/photoprism/.env), so no file
    # lands in the archive twice.
    paths = sorted(set(paths))
    return [p for p in paths if not any(p.startswith(q + "/") for q in paths if q != p)]


def archive_meta(meta_dir: Path, running: list[str]) -> None:
    """README, MANIFEST and a git bundle, written into meta_dir."""
    git = lambda *a: subprocess.run(["git", "-C", str(BASE_DIR), *a], capture_output=True, text=True).stdout.strip()  # noqa: E731
    subprocess.run(["git", "-C", str(BASE_DIR), "bundle", "create", str(meta_dir / "homeserver.bundle"), "--all"], capture_output=True)
    lines = [
        f"created: {time.strftime('%Y-%m-%d %H:%M:%S')}",
        f"git: branch {git('rev-parse', '--abbrev-ref', 'HEAD')} at {git('rev-parse', 'HEAD')}",
        f"running when archived: {', '.join(running) or 'none'}",
        "",
        "latest snapshot per service:",
    ]
    for d in sorted(p for p in BACKUP_ROOT.iterdir() if p.is_dir()) if BACKUP_ROOT.is_dir() else []:
        snaps = list_snapshots(d.name)
        resets = list_reset_backups(d.name)
        lines.append(f"  {d.name}: {snaps[-1].name if snaps else '-'}" + (f"  (+{len(resets)} reset-backup)" if resets else ""))
    (meta_dir / "MANIFEST.txt").write_text("\n".join(lines) + "\n")
    (meta_dir / "README.txt").write_text(
        "homeserver archive\n\n"
        "homeserver/      every git-ignored file of the repo (.env secrets, local notes)\n"
        "service_data/    snapshots (incl. databases), live data, db dumps — not cache/\n"
        "meta/homeserver.bundle   the git repo, incl. unpushed commits\n\n"
        "Restore on a new machine (Docker, git and uv installed; see docs/08-maintenance.md):\n"
        "  sha256sum -c <archive>.tar.gz.sha256\n"
        "  sudo tar --numeric-owner -xpzf <archive>.tar.gz -C <staging dir>\n"
        "      (as root, numerically: files belong to app uids like 472 or 10001)\n"
        "  git clone <staging>/meta/homeserver.bundle homeserver\n"
        "  git -C homeserver checkout <branch from MANIFEST.txt>\n"
        "  cp -a <staging>/homeserver/. homeserver/   ('/.', not '/*': .env is a dotfile)\n"
        "  sudo mv <staging>/service_data <DATA_DIR>   (empty DATA_DIR = homeserver/service_data)\n"
        "  backup/ present? It is BACKUP_ROOT from .env: move it back there\n"
        "  edit homeserver/.env for this machine (RUNTIME, DOCKER_SOCKET), then:\n"
        "  uv run homeserver.py prod restore all -y   (volumes and databases from snapshots)\n"
        "  uv run homeserver.py prod up all\n"
        "Not included: media (MEDIA_DIR: Immich photos, Jellyfin library), service_data/cache, .venv — all regenerable or separate.\n"
    )


def archive_verify(archive: Path) -> tuple[bool, str]:
    """Read the whole archive back (which also validates gzip) and check the
    three top-level parts are inside. Returns (ok, top-level names found)."""
    proc = subprocess.run(["tar", "-tzf", str(archive)], capture_output=True, text=True)
    tops = sorted({line.split("/", 1)[0] for line in proc.stdout.splitlines() if line})
    ok = proc.returncode == 0 and {"homeserver", "service_data", "meta"} <= set(tops)
    return ok, ", ".join(tops)


def file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(8 * 1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def tree_size(path: Path) -> int:
    total = 0
    for root, _dirs, files in os.walk(path, onerror=lambda e: None):
        for name in files:
            try:
                total += os.lstat(os.path.join(root, name)).st_size
            except OSError:
                pass
    return total


def do_archive(dest: str) -> int:
    dest_dir = Path(dest).expanduser()
    if not dest_dir.is_dir():
        error(f"{dest_dir} doesn't exist — create it (or mount the drive) first")
        return 1

    running = get_running_services()
    if running:
        warn(f"Running now: {', '.join(running)}")
        warn("  their live service_data/data may be mid-write; snapshots are always consistent.")
        warn("  For a fully consistent archive: 'down all' (or 'backup <service>') first.")

    data_real = DATA_DIR.resolve()
    # A BACKUP_ROOT moved out of service_data/ (root .env) is packed as its
    # own top-level 'backup/' part, so the archive still holds the snapshots.
    backup_real = BACKUP_ROOT.resolve()
    backup_outside = backup_real.is_dir() and not backup_real.is_relative_to(data_real)
    needed = tree_size(data_real) - tree_size(data_real / "cache") - tree_size(data_real / "media") + (tree_size(backup_real) if backup_outside else 0)
    free = shutil.disk_usage(dest_dir).free
    if free < needed:
        error(f"Not enough space in {dest_dir}: need up to {needed / 1e9:.1f} GB, {free / 1e9:.1f} GB free")
        return 1

    ts = time.strftime("%Y%m%d-%H%M%S")
    out = dest_dir / f"homeserver-archive-{ts}.tar.gz"
    ignored = archive_ignored_paths()
    with tempfile.TemporaryDirectory() as tmp:
        meta = Path(tmp)
        archive_meta(meta, running)
        header(f"Archiving to {out}")
        info(f"{len(ignored)} git-ignored path(s) from the repo, service_data (minus cache), meta (README, MANIFEST, git bundle)...")
        mounts = {BASE_DIR: "homeserver", data_real: "service_data", meta: "meta"}
        members = [f"homeserver/{p}" for p in ignored] + ["service_data", "meta"]
        if backup_outside:
            mounts[backup_real] = "backup"
            members.append("backup")
            info(f"  + snapshots from BACKUP_ROOT {backup_real} (as backup/)")
        ok, err = BACKEND.archive_paths(
            mounts,
            members,
            ARCHIVE_EXCLUDES,
            out,
        )
    if not ok:
        error(f"Archive failed: {err.strip()[-400:]}")
        return 1

    info("Verifying (reading the whole archive back)...")
    ok, tops = archive_verify(out)
    if not ok:
        error(f"Verification failed — archive is incomplete or unreadable (found: {tops})")
        return 1
    digest = file_sha256(out)
    (dest_dir / f"{out.name}.sha256").write_text(f"{digest}  {out.name}\n")
    success(f"{out} ({out.stat().st_size / 1e9:.1f} GB) verified: {tops}")
    success(f"checksum: {out.name}.sha256 — check later with: sha256sum -c {out.name}.sha256")
    return 0


def do_gc(assume_yes: bool = False) -> int:
    header(f"Reclaiming Docker disk space (runtime: {RUNTIME})...")

    warn("This prunes ALL unused images/containers/volumes on this Docker host —")
    warn("not just this stack's. If other projects share this Docker install, their")
    warn("unused resources get pruned too.")
    if sys.platform == "win32":
        vhdx = _find_docker_vhdx()
        if vhdx:
            warn(f"It will also shut down WSL and compact {vhdx.name} via diskpart.")
    if not assume_yes:
        try:
            reply = input(f"\n{BOLD}Continue? [y/N]{RESET} ").strip().lower()
        except (KeyboardInterrupt, EOFError):
            print()
            info("Cancelled")
            return 1
        if reply not in ("y", "yes"):
            info("Cancelled")
            return 1
    print()

    info("Pruning unused images, containers, and volumes...")
    ok, out = BACKEND.system_prune()
    if out.strip():
        print(out.strip())
    success("System prune complete") if ok else error("System prune failed")

    info("Pruning build cache...")
    ok2, out2 = BACKEND.builder_prune()
    if out2.strip():
        print(out2.strip())
    success("Builder prune complete") if ok2 else error("Builder prune failed")

    if sys.platform == "win32":
        vhdx = _find_docker_vhdx()
        if vhdx:
            _compact_docker_vhdx(vhdx)
        else:
            info("No Docker Desktop WSL2 VHDX found — nothing more to reclaim")
    else:
        info("Native Docker frees space on the host filesystem immediately — prune above is the whole story here")

    print(f"\n{BOLD}{'━' * 40}{RESET}")
    success("Done")
    print(f"{BOLD}{'━' * 40}{RESET}\n")
    return 0


def do_orphaned_volumes(target: str, assume_yes: bool) -> int:
    """List (and optionally remove) Docker volumes matching <service>_* that
    exist but aren't declared in that service's current compose.yml —
    automates what backup_service()'s warning flags one service at a time.
    """
    header("Checking for orphaned Docker volumes...")

    if target == "all":
        services = (
            SERVICES_MIN
            + SERVICES_CORE
            + SERVICES_MONITORING
            + SERVICES_DAILY
            + SERVICES_BROWSER
            + SERVICES_OFFICE
            + SERVICES_AUTOMATION_AI
            + SERVICES_EXTRA
            + SERVICES_MANUAL
        )
    else:
        if not is_valid_service(target):
            error(f"Service '{target}' not found")
            return 1
        services = [target]

    found: list[str] = []
    for s in services:
        for v in find_orphaned_volumes(s):
            warn(f"{v}  (service: {s}, not declared in services/{s}/{base_file(s)})")
            found.append(v)

    if not found:
        success("No orphaned volumes found")
        return 0

    print()
    warn(f"{len(found)} orphaned volume(s) found above.")
    warn("Check you don't need old data in one before removing, e.g.:")
    warn("  docker run --rm -v <volume>:/data alpine ls -la /data")

    if not assume_yes:
        try:
            reply = input(f"\n{BOLD}Remove all {len(found)} listed above? [y/N]{RESET} ").strip().lower()
        except (KeyboardInterrupt, EOFError):
            print()
            info("Cancelled")
            return 1
        if reply not in ("y", "yes"):
            info("Cancelled — nothing removed")
            return 0

    print()
    ok = True
    for v in found:
        if BACKEND.volume_remove(v):
            success(f"Removed {v}")
        else:
            error(f"Failed to remove {v}")
            ok = False
    return 0 if ok else 1


def find_stale_network_containers() -> list[dict]:
    """Running containers whose HostConfig.NetworkMode names a real network
    (not host/none/container:<id>) but whose NetworkSettings.Networks is
    currently empty — a detached/orphaned network endpoint. The container's
    own process never notices (it keeps running, even reporting healthy on
    its own localhost-only healthcheck) but nothing else can reach it, and
    anything it depends on for its own outbound connections (e.g. atuin ->
    atuin-db) fails DNS resolution outright. Hit on this stack right after
    the 'homeserver' network was recreated during the 2026-09-04
    IPv6-lockdown work (docs/09-firewall.md) — atuin, then separately
    jellyfin/guacamole/it-tools/mailpit, were all left in this state. A
    plain `docker restart` does NOT fix it (confirmed against atuin): restart
    reuses the same stale endpoint. Only a full recreate rebuilds it, which
    is what do_fix_network does below."""
    stale = []
    for name in BACKEND.running_container_names():
        info = BACKEND.container_info(name)
        if not info:
            continue
        mode = info.get("network_mode", "")
        if not mode or mode in ("host", "none") or mode.startswith("container:"):
            continue
        if info.get("networks"):
            continue
        stale.append({"container": name, **info})
    return stale


def do_fix_network(assume_yes: bool) -> int:
    """Detect and repair containers stuck with a detached network endpoint
    (see find_stale_network_containers) by recreating just the affected
    container(s) — via the same compose project/service/files each was
    originally started with, read back off its own Docker labels, so this
    needs no <env> argument and never touches anything else in the
    project. Bind mounts and named volumes are untouched by a recreate."""
    header("Checking for containers detached from their Docker network...")
    stale = find_stale_network_containers()
    if not stale:
        success("No stale network attachments found")
        return 0

    for s in stale:
        warn(f"{s['container']}  (service: {s.get('compose_project') or '?'}, network mode: {s.get('network_mode')})")

    print()
    warn(f"{len(stale)} container(s) found above with no live network endpoint.")
    warn("A plain restart will NOT fix this — each will be force-recreated (bind mounts/volumes untouched).")

    if not assume_yes:
        try:
            reply = input(f"\n{BOLD}Recreate all {len(stale)} listed above? [y/N]{RESET} ").strip().lower()
        except (KeyboardInterrupt, EOFError):
            print()
            info("Cancelled")
            return 1
        if reply not in ("y", "yes"):
            info("Cancelled — nothing recreated")
            return 0

    print()
    ok = True
    for s in stale:
        container = s["container"]
        service = s.get("compose_project", "")
        compose_service = s.get("compose_service", "")
        config_files = s.get("config_files") or []
        if not service or not is_valid_service(service):
            error(f"  {container}: unknown/missing compose project label — recreate it manually")
            ok = False
            continue
        if any("compose.prod.yml" in f for f in config_files):
            env = "prod"
        elif any("compose.dev.yml" in f for f in config_files):
            env = "dev"
        else:
            error(f"  {container}: can't tell dev/prod from its recorded compose files — recreate it manually")
            ok = False
            continue
        recreated, output = BACKEND.compose_up(
            compose_files(service, env), compose_env(service), None,
            force_recreate=True, only=[compose_service] if compose_service else None,
        )
        if recreated:
            success(f"Recreated {container} ({service}, {env})")
        else:
            error(f"  Failed to recreate {container}: {output.strip()[-300:]}")
            ok = False
    return 0 if ok else 1


# ── Help ─────────────────────────────────────────────────────────────


def show_help() -> None:
    print()
    print(f"{BOLD}  homeserver.py — manage homeserver services (runtime: {RUNTIME}){RESET}")
    print()
    print(f"  {BOLD}Usage:{RESET}")
    print("    python homeserver.py <env> <up|down|restart|logs|update> <tier|service...> [--profile <name>]")
    print("    python homeserver.py <env> -u <service...>                     (up shorthand)")
    print("    python homeserver.py <env> -d <service...>                     (down shorthand)")
    print("    python homeserver.py <env> -r <service...>                     (restart shorthand)")
    print("    python homeserver.py <env> precreate <tier|service...> [--update]  create without starting (visible in Portainer);")
    print("                                                                     --update force-recreates existing (not running) containers")
    print("    python homeserver.py gc [--yes]                                 reclaim Docker disk space")
    print("    python homeserver.py orphaned-volumes [service|all] [--yes]     list/remove volumes not in current compose.yml")
    print("    python homeserver.py list up | list down                        list only running / only stopped services")
    print("    python homeserver.py status (or ps)                             list every service + every group (tier by tier, marking which are running)")
    print("    python homeserver.py fix-network [--yes]                        recreate any running container detached from the 'homeserver' network")
    print("    python homeserver.py backups [setup|save|restore|list|check|password]   the backup drive: everything, photos included")
    print("    python homeserver.py restore-host-config [--from <dir>] [--snapshot <ts>] [--with-config]   put the root .env back from <BACKUP_ROOT>/_host/")
    print()
    print(f"  {BOLD}Environments:{RESET}")
    print("    dev    ports on all interfaces (direct access)")
    print("    prod   ports on 127.0.0.1 only (nginx proxy handles external)")
    print()
    print(f"  {BOLD}Tiers:{RESET}")
    print("    min     bare minimum — nginx-plain, landing (plus cloudflared, acme with ACCESS=internet)")
    print("    core    full default stack — 'up core' bootstraps min if not already running;")
    print("            'down core' stops only core, min stays up")
    print("    daily   apps used regularly but not core infra — opt-in, NOT included by 'core';")
    print("            'up daily' bootstraps min/core if needed; 'down daily' stops only daily")
    print("    browser the Browser Hub's remote browsers — opt-in; 'up browser' bootstraps min/core/monitoring/daily if needed;")
    print("            'down browser' stops only the browsers")
    print("    office  firm/business apps — opt-in; 'up office' bootstraps min/core/monitoring/daily/browser if needed;")
    print("            'down office' stops only office")
    print("    automation-ai workflow/automation/AI apps — opt-in; 'up automation-ai' bootstraps")
    print("            min/core/monitoring/daily/browser/office if needed; 'down automation-ai' stops only automation-ai")
    print("    extra   everything else (observability, paperless, erpnext, ...) — opt-in; 'up extra' bootstraps")
    print("            min/core/monitoring/daily/browser/office/automation-ai if needed; 'down extra' stops only extra")
    print("    all     core + daily + browser + office + automation-ai + extra — starts/stops literally everything")
    print("    running update only — currently running services")
    print()
    print(f"  {BOLD}Groups:{RESET}")
    print("    group:<name>  every service in category/subcategory <name> — works with any action")
    print(f"    valid names: {', '.join(sorted(SERVICE_GROUPS))}")
    print()
    print(f"  {BOLD}Examples:{RESET}")
    print("    python homeserver.py dev up min                      start bare minimum")
    print("    python homeserver.py dev up core                     start full default stack")
    print("    python homeserver.py dev up daily                    start core + the daily-use opt-in tier")
    print("    python homeserver.py dev up browser                  start core + daily + the Browser Hub's browsers")
    print("    python homeserver.py dev up office                   start core + daily + browser + the firm/business opt-in tier")
    print("    python homeserver.py dev up automation-ai            start core + daily + browser + office + the automation/AI opt-in tier")
    print("    python homeserver.py dev up extra                    start everything below 'all' plus the extra opt-in tier (bootstraps lower tiers)")
    print("    python homeserver.py dev up all                      start everything (core + daily + browser + office + automation-ai + extra)")
    print("    python homeserver.py dev down min                    stop minimum (reverse order)")
    print("    python homeserver.py dev down core                   stop core only, reverse order (min stays up)")
    print("    python homeserver.py dev down daily                  stop daily only, reverse order (min/core stay up)")
    print("    python homeserver.py dev down all                    stop everything, including optional profiles (reverse order)")
    print("    python homeserver.py dev up all --yes                start everything, skip the confirmation prompt")
    print("    python homeserver.py dev up landing mealie           start specific services")
    print("    python homeserver.py dev down landing mealie         stop specific services")
    print("    python homeserver.py dev up forgejo                   start Forgejo and its CI runner")
    print("    python homeserver.py dev down forgejo                 stop Forgejo and every optional profile")
    print("    python homeserver.py dev restart nginx-plain         restart a service (re-runs entrypoint)")
    print("    python homeserver.py dev -r nginx-plain              same, shorthand")
    print("    python homeserver.py dev logs immich                 follow logs")
    print("    python homeserver.py dev update all                  pull latest and recreate all")
    print("    python homeserver.py dev update running              update only currently running")
    print("    python homeserver.py dev update jellyfin             update a single service")
    print("    python homeserver.py dev down mealie                 stop AND auto-snapshot (default)")
    print("    python homeserver.py dev down mealie --no-backup     stop without snapshotting")
    print("    python homeserver.py dev up mealie                   auto-restores the latest snapshot if data/volumes are missing")
    print("    python homeserver.py dev up mealie --fresh           start blank even if a snapshot exists")
    print("    python homeserver.py dev reset mealie                snapshot, wipe and start blank (restore undoes it)")
    print("    python homeserver.py archive /run/media/<you>/Drive   everything git doesn't hold, in one verified tar.gz")
    print("    python homeserver.py dev up immich --no-ml           start immich without the ML container")
    print("    python homeserver.py prod up adguard-home --no-wg    don't start wg-easy first (it stays as it is)")
    print("    python homeserver.py dev up group:notes              start every note-taking app (category/subcategory group)")
    print("    python homeserver.py dev down group:notes            stop the same group")
    print("    python homeserver.py dev precreate all gitlab stirling-pdf")
    print("                                                         create every never-started service (incl. manual-tier) so")
    print("                                                         they all show up as start-able stacks in Portainer")
    print("    python homeserver.py dev precreate daily --update    rebuild daily-tier containers with the current .env (skips any that are running)")
    print("    python homeserver.py dev backup all                  snapshot every service now, regardless of running state")
    print("    python homeserver.py dev snapshots mealie            list available snapshots for a service")
    print("    python homeserver.py dev restore mealie              restore the latest snapshot")
    print("    python homeserver.py dev restore mealie --snapshot 20260710-160628")
    print("    python homeserver.py dev restore firefly --with-config    also replace a changed .env (old one kept as .env.pre-restore-<ts>)")
    print("                                                         restore a specific snapshot")
    print("    python homeserver.py dev dump forgejo                logical pg_dump -> service_data/db_dump/forgejo/<ts>/")
    print("    python homeserver.py dev migrate forgejo             migrate forgejo-db to postgres-alpine using the latest dump")
    print("    python homeserver.py dev migrate immich --image ghcr.io/immich-app/postgres:18-vectorchord0.6.0-pgvector0.9.0")
    print("                                                         explicit target — required for non-official Postgres images")
    print("    python homeserver.py gc                              prune + (Windows) compact Docker Desktop's WSL2 VHDX")
    print("    python homeserver.py gc --yes                        same, skip the confirmation prompt")
    print("    python homeserver.py status                          list every service + every group, marking which are running")
    print("    python homeserver.py fix-network                     recreate any container detached from the 'homeserver' network")
    print("    python homeserver.py fix-network --yes                same, skip the confirmation prompt")
    print()
    print(f"  {BOLD}MIN (infrastructure):{RESET}")
    print(f"    {' '.join(SERVICES_MIN)}")
    print()
    print(f"  {BOLD}CORE (always-on apps, added on top of min):{RESET}")
    print(f"    {' '.join(SERVICES_CORE)}")
    print()
    print(f"  {BOLD}MONITORING (alerting, uptime, metrics and logs, opt-in — 'up monitoring' or 'up all', NOT 'up core'):{RESET}")
    print(f"    {' '.join(SERVICES_MONITORING)}")
    print()
    print(f"  {BOLD}DAILY (regular-use apps, opt-in — 'up daily' or 'up all', NOT 'up core'):{RESET}")
    print(f"    {' '.join(SERVICES_DAILY)}")
    print()
    print(f"  {BOLD}BROWSER (Browser Hub's remote browsers, opt-in — 'up browser' or 'up all', NOT 'up daily'):{RESET}")
    print(f"    {' '.join(SERVICES_BROWSER)}")
    print()
    print(f"  {BOLD}OFFICE (firm/business apps, opt-in — 'up office' or 'up all', NOT 'up browser'):{RESET}")
    print(f"    {' '.join(SERVICES_OFFICE)}")
    print()
    print(f"  {BOLD}AUTOMATION-AI (workflow/automation/AI apps, opt-in — 'up automation-ai' or 'up all', NOT 'up office'):{RESET}")
    print(f"    {' '.join(SERVICES_AUTOMATION_AI)}")
    print()
    print(f"  {BOLD}EXTRA (optional, opt-in — 'up extra' or 'up all', NOT 'up automation-ai'):{RESET}")
    print(f"    {' '.join(SERVICES_EXTRA)}")
    print()
    print(f"  {BOLD}MANUAL (never auto-started — start individually):{RESET}")
    print(f"    {' '.join(SERVICES_MANUAL)}")
    print()
    print(f"  {BOLD}PROXY (manual-only — never auto-started, mutex with nginx-plain):{RESET}")
    print(f"    {PROXY_STANDBY}")
    print()
    print(f"  {BOLD}Health timeout:{RESET} {HEALTH_TIMEOUT}s per service")
    print()


# ── Execute ──────────────────────────────────────────────────────────




# ── Docker or Podman ─────────────────────────────────────────────────


def podman_socket() -> str:
    """Where systemd puts Podman's socket: this user's own (rootless), or root's."""
    if os.getuid() == 0:
        return "/run/podman/podman.sock"
    return f"{os.environ.get('XDG_RUNTIME_DIR') or f'/run/user/{os.getuid()}'}/podman/podman.sock"


def runtime_problem(runtime: str) -> str | None:
    """Why `runtime` can't run apps on this machine now, or None. Used before it is chosen, so not through BACKEND."""
    def works(*args: str) -> bool:
        try:
            return subprocess.run([runtime, *args], capture_output=True, timeout=15).returncode == 0
        except (OSError, subprocess.TimeoutExpired):
            return False

    name = RUNTIMES.get(runtime, runtime)
    if shutil.which(runtime) is None:
        return f"{name} isn't installed"
    if not works("ps", "-q"):
        return f"{name} isn't running, or you aren't allowed to use it"
    if not works("compose", "version"):
        return f"{name} can't find Docker Compose: install docker-compose"
    return None


def low_ports_blocked() -> bool:
    """Whether this user may not answer on port 80 (rootless Podman is bound by this; Docker runs as root)."""
    try:
        return os.getuid() != 0 and int(Path("/proc/sys/net/ipv4/ip_unprivileged_port_start").read_text()) > 80
    except (OSError, ValueError):
        return os.getuid() != 0


def runtime_env(runtime: str, root: dict[str, str], reach: dict[str, str]) -> dict[str, str]:
    """The root .env values that follow from the choice. A socket set by hand for the same runtime is kept. `reach`:
    the ACCESS, HOME_NETWORK and DOMAIN being written, which decide the ports."""
    if runtime not in RUNTIMES:
        raise stacklib.StackError(f"RUNTIME must be one of {', '.join(RUNTIMES)}")
    values = {"RUNTIME": runtime}
    if root.get("RUNTIME", "docker") != runtime or not root.get("DOCKER_SOCKET"):
        values["DOCKER_SOCKET"] = podman_socket() if runtime == "podman" else "/var/run/docker.sock"
    if runtime == "podman" and low_ports_blocked():
        plain = plain_http(access_level(reach), reach.get("DOMAIN", ""))
        if plain and not root.get("PROXY_PORT"):
            values["PROXY_PORT"] = "8180"
        if not plain and reach.get("HOME_NETWORK") == "on" and not root.get("HTTPS_PORT"):
            values["HTTPS_PORT"] = "8444"
    return values


def machine_env(runtime: str, root: dict[str, str], reach: dict[str, str]) -> dict[str, str]:
    """What setup works out for this machine: the runtime's settings and a subnet nothing else uses."""
    return {**runtime_env(runtime, root, reach), **subnet_env(runtime, root)}


def default_runtime(root: dict[str, str]) -> str:
    """The one in the root .env, unless only the other one works here."""
    current = root.get("RUNTIME", "docker")
    others = [r for r in RUNTIMES if r != current]
    if current in RUNTIMES and (runtime_problem(current) is None or all(runtime_problem(r) for r in others)):
        return current
    return others[0]


def container_subnets(runtime: str) -> dict[str, list[str]]:
    """Every container network of `runtime` and its subnets. Asked before the choice is saved, so not through BACKEND."""
    def ask(*args: str) -> str:
        try:
            proc = subprocess.run([runtime, "network", *args], capture_output=True, text=True, timeout=15)
        except (OSError, subprocess.TimeoutExpired):
            return ""
        return proc.stdout if proc.returncode == 0 else ""

    names = ask("ls", "--format", "{{.Name}}").split()
    found = {}
    for net in json.loads((ask("inspect", *names) if names else "") or "[]"):
        rows = net.get("subnets") or (net.get("IPAM") or {}).get("Config") or []  # Podman's spelling, or Docker's
        found[net.get("name") or net.get("Name")] = [s for r in rows if (s := r.get("subnet") or r.get("Subnet"))]
    return found


def routed_subnets(table: str) -> list[str]:
    """The networks this machine is on or reaches (home network, VPN), from /proc/net/route. Not the default route."""
    import ipaddress
    found = []
    for line in table.splitlines()[1:]:
        parts = line.split()
        if len(parts) > 7 and int(parts[7], 16):  # both are hexadecimal, lowest byte first
            addr, mask = (ipaddress.ip_address(int(p, 16).to_bytes(4, "little")) for p in (parts[1], parts[7]))
            found.append(str(ipaddress.ip_network(f"{addr}/{mask}", strict=False)))
    return found


def free_subnet(wanted: str, used: list[str]) -> str:
    """`wanted`, or the first /16 from the private ranges that nothing in `used` overlaps."""
    import ipaddress
    taken = [n for s in used if (n := ipaddress.ip_network(s, strict=False)).version == 4]
    for cand in (wanted, *(f"172.{n}.0.0/16" for n in range(18, 32)), *(f"10.{n}.0.0/16" for n in range(200, 255))):
        if not any(ipaddress.ip_network(cand).overlaps(t) for t in taken):
            return cand
    return wanted


def subnet_env(runtime: str, root: dict[str, str]) -> dict[str, str]:
    """HOMESERVER_SUBNET for this machine, decided in setup only: the 'homeserver' network's own when it exists (its
    apps have addresses in it), otherwise the set one, unless another network here already uses it."""
    import ipaddress
    wanted = root.get("HOMESERVER_SUBNET") or HOMESERVER_SUBNET
    nets = container_subnets(runtime)
    if mine := [s for s in nets.get("homeserver", []) if ":" not in s]:
        return {"HOMESERVER_SUBNET": mine[0]} if ipaddress.ip_network(mine[0]).prefixlen <= 16 else {}
    try:
        routes = routed_subnets(Path("/proc/net/route").read_text())
    except OSError:
        routes = []
    return {"HOMESERVER_SUBNET": free_subnet(wanted, [*routes, *(s for subs in nets.values() for s in subs)])}


def prepare_podman(socket_path: str) -> bool:
    """Turn on what apps need from Podman: its socket (Compose and apps like Portainer talk to it), starting the
    apps again after a reboot, and, for a user's own Podman, keeping them running after logout. Docker's service does
    all of this by itself. A socket somewhere else is the user's own doing: only checked."""
    if socket_path == podman_socket():
        user = [] if os.getuid() == 0 else ["--user"]
        steps = [(["systemctl", *user, "enable", "--now", "podman.socket"], "Podman's socket"),
                 (["systemctl", *user, "enable", "podman-restart.service"], "starting apps again after a reboot")]
        if user:
            steps.append((["loginctl", "enable-linger"], "keeping apps running after you log out"))
        for cmd, what in steps:
            try:
                proc = subprocess.run(cmd, capture_output=True, text=True, stdin=subprocess.DEVNULL)
                problem = proc.stderr.strip()[:200] if proc.returncode else ""
            except OSError as exc:
                problem = str(exc)
            if problem:
                warn(f"{what}: couldn't be turned on ({problem}). Try it yourself: {' '.join(cmd)}")
            else:
                success(f"{what}: on")
    if not os.path.exists(socket_path):
        error(f"Podman's socket isn't there ({socket_path}): apps can't start without it")
        return False
    os.environ["DOCKER_HOST"] = os.environ["CONTAINER_HOST"] = f"unix://{socket_path}"
    return True


def ensure_network() -> None:
    if RUNTIME == "podman" and not os.path.exists(DOCKER_SOCKET):
        prepare_podman(DOCKER_SOCKET)
    if not BACKEND.network_exists("homeserver"):
        warn("Network 'homeserver' not found — creating...")
        BACKEND.network_create("homeserver", HOMESERVER_SUBNET)
        success(f"Network 'homeserver' created ({HOMESERVER_SUBNET})")
    else:
        have = BACKEND.network_subnets("homeserver")
        if have and HOMESERVER_SUBNET not in have:
            warn(f"Network 'homeserver' is on {', '.join(have)}, not {HOMESERVER_SUBNET}: containers with a fixed IP "
                 f"(the Browser Hub) will fail to create. Recreate the network on that subnet, or change HOMESERVER_SUBNET "
                 f"and the browsers' IPs together (docs/02-docker-network.md).")


def confirm_expansion(services: list[str], assume_yes: bool) -> bool:
    """Preview + confirm before acting on a tier keyword (min/core/monitoring/daily/all/
    running) or a group:<name>/bundle expansion — anything where one token
    resolved into more than what was literally typed. Never called for a
    literal list of explicitly-named services (see the call sites in main()):
    that case needs no prompt since the user already named exactly what they
    want. Skipped when --yes/-y was passed, or stdin isn't a TTY (scripted/
    cron usage must never hang on an unanswerable prompt) — same pattern as
    do_gc/do_orphaned_volumes' assume_yes."""
    if assume_yes or not sys.stdin.isatty():
        return True
    print(f"\n{BOLD}This will affect {len(services)} service(s):{RESET}")
    print(f"  {' '.join(services)}")
    try:
        reply = input(f"\n{BOLD}Continue? [y/N]{RESET} ").strip().lower()
    except (KeyboardInterrupt, EOFError):
        print()
        info("Cancelled")
        return False
    if reply not in ("y", "yes"):
        info("Cancelled")
        return False
    return True


# Services whose action failed in this run; main() exits 1 when there are any, so scripts and the
# nightly backup timer (which alerts on a non-zero exit) see it.
RUN_FAILED: list[str] = []


def run_list(action_fn, services: list[str], env: str, profile: str | None, label: str, **kwargs) -> None:
    # Everything that ends in a start checks every listed service's config first, and starts none if any fails.
    if action_fn in (do_up, do_restart, do_update, do_reset, do_migrate):
        not_ready = [s for s in services if not config_ready(s, env)]
        if not_ready:
            error(f"Config not ready for {', '.join(not_ready)}: nothing was started or changed")
            error(f"  fix those .env files (see each .env.example), then check with: make check-config s=\"{' '.join(not_ready)}\"")
            RUN_FAILED.extend(not_ready)
            return
    failed: list[str] = []
    for service in services:
        ok = action_fn(service, env, profile, **kwargs)
        if not ok:
            error(f"{service} FAILED")
            failed.append(service)
            RUN_FAILED.append(service)
        else:
            if action_fn is do_up:
                success(f"{service} started")
            elif action_fn is do_precreate:
                success(f"{service} pre-created")
            elif action_fn is do_update:
                success(f"{service} updated")
            elif action_fn is do_backup:
                success(f"{service} backed up")
            elif action_fn is do_restore:
                success(f"{service} restored")
            elif action_fn is do_dump:
                success(f"{service} dumped")
            elif action_fn is do_migrate:
                success(f"{service} migrated")
            elif action_fn is do_reset:
                success(f"{service} reset — fresh start")
        print()

    print(f"{BOLD}{'━' * 40}{RESET}")
    if not failed:
        success(f"{label} completed successfully")
    else:
        warn("Completed with failures:")
        for f in failed:
            error(f"  {f}")
        print(f"\n  Run {CYAN}python homeserver.py {env} logs <service>{RESET} to investigate")
    print(f"{BOLD}{'━' * 40}{RESET}\n")


# ── Your stack: setup, plan, why, start, stop, add, remove ──────────
#
# stack.toml (git-ignored, saved with the root .env in every host snapshot) holds the setup answers; the apps are
# worked out from them with setup.json's goals and services.json's needs / comes_with / uses (stack.py). up/down
# stay for trying one app without changing the stack. The base (the min tier, plus wg-easy while WG_TUNNEL is on,
# with cloudflared only when the server is reached through the domain) is under everything and never stopped here.

STACK_FILE = BASE_DIR / "stack.toml"
SETUP_FILE = BASE_DIR / "setup.json"
APP_FACTS = stacklib.facts_from_services(_SERVICES_DATA["services"])
HELD_MAP = "first-run.map"  # in nginx-plain's DATA_ROOT/held/, read by its template's $first_run_held map


def load_catalog() -> stacklib.Catalog:
    return stacklib.catalog_from_dict(json.loads(SETUP_FILE.read_text(encoding="utf-8")))


def saved_stack() -> stacklib.Stack | None:
    """stack.toml, or None when setup hasn't been run. StackError on a broken file."""
    return stacklib.load_stack(STACK_FILE) if STACK_FILE.is_file() else None


def save_stack(stk: stacklib.Stack) -> None:
    STACK_FILE.write_text(stacklib.dump_stack(stk), encoding="utf-8")


def stack_base(stk: stacklib.Stack | None) -> list[str]:
    base = list(SERVICES_MIN)
    if stk is not None and stacklib.Reach.DOMAIN not in stk.reach and "cloudflared" in base:
        base.remove("cloudflared")
    if WG_TUNNEL and not NO_WG_START and (SERVICES_DIR / "wg-easy").is_dir():  # --no-wg: leave it as it is
        base.append("wg-easy")
    return base


def stack_plan(stk: stacklib.Stack, catalog: stacklib.Catalog) -> stacklib.Plan:
    return stacklib.resolve(stacklib.stack_apps(stk, catalog), APP_FACTS, base=stack_base(stk), skip=stk.remove)


def _entry(slug: str) -> dict:
    return _SERVICES_BY_SLUG.get(slug) or {}


def _ram_mib() -> int | None:
    try:
        for line in Path("/proc/meminfo").read_text().splitlines():
            if line.startswith("MemTotal:"):
                return int(line.split()[1]) // 1024
    except OSError:
        pass
    return None


_LIMIT_MEMORY = re.compile(r"^\s+limits:\s*\n\s+memory:\s*[\"']?(?:\$\{\w+:-)?(\d+(?:\.\d+)?[kKmMgG]?)", re.MULTILINE)


def _limit_mib(service: str) -> int:
    """The sum of the memory limits in a service's compose.yml, every container (works before its .env exists)."""
    path = SERVICES_DIR / service / base_file(service)
    if not path.is_file():
        return 0
    return sum(memory_mib(m) or 0 for m in _LIMIT_MEMORY.findall(path.read_text(encoding="utf-8")))


def _gb(mib: float) -> str:
    return f"{mib / 1024:.1f} GB"


def _wrap(label: str, items: list[str], width: int = 100) -> None:
    line, pad = f"  {label:<11}", " " * 13
    for item in items:
        if len(line) + len(item) + 1 > width and line.strip() != label:
            print(line)
            line = pad
        line += item + " "
    print(line.rstrip())


def show_plan(apps: list[str], stk: stacklib.Stack | None, env: str, title: str,
              catalog: stacklib.Catalog | None = None) -> stacklib.Plan:
    """Print what starting `apps` means: what comes along and why, what won't work, settings, memory, first runs."""
    base = stack_base(stk)
    plan = stacklib.resolve(apps, APP_FACTS, base=base, skip=stk.remove if stk else ())
    running = set(get_running_services())
    header(title)
    _wrap("base", [f"{b}{'' if b in running else ' (stopped)'}" for b in base])
    _wrap("apps", [a for a in plan.order if plan.reason[a] == "chosen"])
    by_owner: dict[str, list[str]] = {}
    for a in plan.added():
        by_owner.setdefault(plan.reason[a], []).append(a)
    for why, extra in by_owner.items():
        _wrap("+ support" if why.startswith("comes") else "+ needed", [f"{' '.join(extra)} ({why})"])
    shared: dict[str, list[str]] = {}
    for a in plan.order:
        for dep in shared_dependencies(a)[0]:
            shared.setdefault(dep, []).append(a)
    if shared:
        _wrap("+ shared", [f"{dep} ({', '.join(users)})" for dep, users in shared.items()])
    for app, miss in plan.missing_uses.items():
        what = "email goes nowhere" if miss == ("mailpit",) else "alerts go nowhere" if miss == ("ntfy",) else "parts won't work"
        warn(f"  {app} uses {', '.join(miss)}, which is not in the plan: its {what} (add it, or set your own)")
    for app, pairs in plan.suggestions.items():
        for other, together in pairs:
            print(f"  {'goes well':<11}{app} + {other}: {together}")
    # Settings: files to write and values only the user can give.
    to_write, to_give, later = [], [], []
    for svc in [*base, *plan.order, *shared]:
        example = SERVICES_DIR / svc / ".env.example"
        if not example.is_file():
            continue
        have = load_env_file(SERVICES_DIR / svc / ".env")
        if not (SERVICES_DIR / svc / ".env").is_file():
            to_write.append(svc)
        for key, spec in env_schema(example).items():
            if spec.ask is not None and not have.get(key):
                (later if spec.ask_later else to_give).append(f"{svc} {key}")
    if to_write:
        _wrap("settings", [f"{len(to_write)} .env file(s) to write, passwords generated:", *to_write])
    if to_give:
        _wrap("from you", to_give)
    if later:
        _wrap("later", [f"{len(later)} value(s) made in the apps once they run:", *later])
    # Memory: measured idle use where the docs have it, the compose limits (worst case), this machine's RAM.
    counted = [a for a in [*plan.order, *shared] if a not in running]
    idle = sum(_entry(a).get("idle_mb", 0) for a in counted)
    unmeasured = [a for a in counted if "idle_mb" not in _entry(a)]
    limits = sum(_limit_mib(a) for a in counted)
    ram = _ram_mib()
    note = f" (not yet measured: {', '.join(unmeasured)})" if unmeasured else ""
    print(f"  {'memory':<11}to start: idle ~{_gb(idle)}{note} · limits {_gb(limits)}" + (f" · RAM {_gb(ram)}" if ram else ""))
    if ram and idle > ram * 0.8:
        warn("  measured idle use alone is over 80% of this machine's RAM: pick fewer apps or lighter choices")
    for a in plan.order:
        if _entry(a).get("first_run"):
            print(f"  {'first run':<11}{a}: its hostname stays private until you make its admin account")
    return plan


def _ask(question: str, default: str = "") -> str:
    try:
        reply = input(f"{BOLD}{question}{RESET}" + (f" [{default}]" if default else "") + ": ").strip()
    except EOFError:
        reply = ""
    return reply or default


def _yes(question: str, default: bool, assume_yes: bool) -> bool:
    if assume_yes:
        return True
    if not sys.stdin.isatty():
        return default
    reply = _ask(question + (" [Y/n]" if default else " [y/N]")).lower()
    return default if not reply else reply in ("y", "yes")


def ask_values(services: list[str]) -> dict[str, dict[str, str]]:
    """Ask for the @ask values (not the 'later' ones) these services' .env files don't have yet. Typed without
    echo, never printed. Enter skips one; the config check then says what is still missing."""
    import getpass
    answers: dict[str, dict[str, str]] = {}
    if not sys.stdin.isatty():
        return answers
    for svc in services:
        example = SERVICES_DIR / svc / ".env.example"
        if not example.is_file():
            continue
        have = load_env_file(SERVICES_DIR / svc / ".env")
        for key, spec in env_schema(example).items():
            if spec.ask is None or spec.ask_later or have.get(key):
                continue
            secret = any(w in key for w in ("TOKEN", "KEY", "SECRET", "PASSWORD"))
            prompt = f"{svc} {key}: {spec.ask}" + (" (typing is hidden)" if secret else "") + ": "
            try:
                val = (getpass.getpass(prompt) if secret else input(prompt)).strip()
            except EOFError:
                val = ""
            if val:
                answers.setdefault(svc, {})[key] = val
    return answers


def write_stack_envs(services: list[str], answers: dict[str, dict[str, str]],
                     overrides: dict[str, dict[str, str]]) -> None:
    for svc in services:
        report = write_service_env(svc, answers.get(svc), overrides.get(svc))
        if report is not None and (report.created or report.added or report.to_fill):
            report_env(report)


# ── First-run guard ──


def first_run_done(service: str) -> bool | None:
    """Whether the app's admin account exists, from its own signal (services.json "first_run"). None when the app
    can't be asked (not running, no local port in this env)."""
    import urllib.error
    import urllib.request
    spec = _entry(service).get("first_run")
    if not spec:
        return True
    url = f"http://127.0.0.1:{spec['port']}{spec['path']}"
    try:
        with urllib.request.urlopen(url, timeout=5) as resp:  # noqa: S310 - fixed local URL
            status, body = resp.status, resp.read()
    except urllib.error.HTTPError as exc:
        status, body = exc.code, b""
    except (urllib.error.URLError, OSError):
        return None
    if "done_status" in spec:
        return status == spec["done_status"]
    try:
        return json.loads(body).get(spec["done_false"]) is False
    except (ValueError, AttributeError):
        return None


def _held_file() -> Path:
    return data_root_for("nginx-plain") / "held" / HELD_MAP


def held_hosts() -> set[str]:
    path = _held_file()
    if not path.is_file():
        return set()
    return {line.split()[0] for line in path.read_text().splitlines() if line.strip() and not line.startswith("#")}


def set_held(service: str, hold: bool) -> None:
    """Hold or open one app's hostname in nginx-plain, then reload it (nothing else is touched)."""
    host = f"{service}.{DOMAIN}"
    hosts = held_hosts()
    if (host in hosts) == hold:
        return
    hosts = hosts | {host} if hold else hosts - {host}
    path = _held_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = ["# Written by homeserver.py: hostnames held until their admin account exists"]
    path.write_text("\n".join([*lines, *(f"{h} 1;" for h in sorted(hosts))]) + "\n")
    if BACKEND.container_status("nginx-plain") == "running":
        ok, _, err = BACKEND.db_exec("nginx-plain", ["nginx", "-s", "reload"])
        if not ok:
            warn(f"nginx-plain did not reload: {err.strip()[:200]}")
    (warn if hold else success)(f"{host}: {'held private until its admin account exists' if hold else 'open (admin account exists)'}")


def guard_first_runs(services: list[str], env: str) -> None:
    """After a start: open each held app whose admin exists, and say how to finish the others."""
    for svc in services:
        if not _entry(svc).get("first_run"):
            continue
        done = first_run_done(svc)
        if done:
            set_held(svc, hold=False)
            continue
        set_held(svc, hold=True)
        port = _entry(svc)["first_run"]["port"]
        info(f"  {svc}: make its admin account at http://127.0.0.1:{port} (from another computer:"
             f" ssh -L {port}:127.0.0.1:{port} <this server>), then run 'homeserver.py start' to open {svc}.{DOMAIN}")
        if done is None and env != "prod":
            info(f"  ({svc} has no local port in {env}: the check needs prod)")


def hold_new_first_runs(services: list[str]) -> None:
    """Before a start: hold every first-run app that isn't running yet, so it is never open without an admin."""
    running = set(get_running_services())
    for svc in services:
        if _entry(svc).get("first_run") and svc not in running and not first_run_done(svc):
            set_held(svc, hold=True)


def run_after_start(service: str) -> bool:
    """Run the app's own wiring script (services.json "after_start"), which connects it to its support (Nextcloud:
    its ONLYOFFICE, Whiteboard and antivirus apps). Without a terminal it changes nothing else (no prompts)."""
    script = BASE_DIR / _entry(service)["after_start"]
    info(f"{service}: connecting it to its support ({script.relative_to(BASE_DIR)})...")
    proc = subprocess.run([sys.executable, str(script)], stdin=subprocess.DEVNULL, capture_output=True, text=True)
    if proc.returncode == 0:
        success(f"{service}: connected to {', '.join(APP_FACTS[service].comes_with) or 'its support'}")
        return True
    last = ((proc.stdout + proc.stderr).strip().splitlines() or ["no output"])[-1]
    warn(f"{service}: could not connect it yet ({last}); run it by hand once {service} is set up:"
         f" uv run {script.relative_to(BASE_DIR)}")
    return False


def start_services(services: list[str], env: str, label: str, removed: list[str] | None = None) -> int:
    """Start what isn't running, connect apps to their support, open first-run hostnames whose admin exists.
    `removed`: support the user took out; its app's side stays switched off after the wiring script."""
    running = set(get_running_services())
    todo = [s for s in services if s not in running]
    if todo:
        hold_new_first_runs(todo)
        run_list(do_up, todo, env, None, label)
    else:
        success("everything is already running")
    up = set(get_running_services())
    for svc in services:  # an app whose own containers or support just started gets (re)connected to its support
        if _entry(svc).get("after_start") and svc in up and ({svc, *APP_FACTS[svc].comes_with} & set(todo)):
            run_after_start(svc)
            for gone in set(removed or ()) & set(APP_FACTS[svc].comes_with):
                if cmd := _entry(svc).get("unhook", {}).get(gone):
                    ok, _, err = BACKEND.db_exec(svc, cmd)
                    (info if ok else warn)(f"{svc}: kept {gone}'s side off (taken out of your stack)" if ok
                                           else f"{svc}: could not switch off {gone}'s side: {err.strip()[:200]}")
    guard_first_runs(services, env)
    return 1 if RUN_FAILED else 0


# ── The commands ──


def _parse_flags(argv: list[str]) -> tuple[list[str], str, bool, dict[str, bool]]:
    """(names, env, assume_yes, flags) from a command line; flags: --no-backup, --with-dependents, --no-wg (as for
    up: don't start wg-easy first)."""
    global NO_WG_START
    env, names, flags = HOMESERVER_ENV_DEFAULT, [], {"--no-backup": False, "--with-dependents": False, "--no-wg": False}
    assume_yes, i = False, 0
    while i < len(argv):
        a = argv[i]
        if a == "--env" and i + 1 < len(argv):
            env, i = argv[i + 1], i + 1
        elif a in ("--yes", "-y"):
            assume_yes = True
        elif a in flags:
            flags[a] = True
        elif a.startswith("-"):
            raise stacklib.StackError(f"unknown option {a}")
        else:
            names.append(a)
        i += 1
    if env not in ("dev", "prod"):
        raise stacklib.StackError("--env needs dev or prod")
    if flags["--no-wg"]:
        NO_WG_START = True
    return names, env, assume_yes, flags


def _need_stack() -> stacklib.Stack:
    stk = saved_stack()
    if stk is None:
        raise stacklib.StackError("no stack.toml yet: run 'uv run homeserver.py setup' first")
    return stk


def do_plan(argv: list[str]) -> int:
    """`plan [quick start | app ...]`: what would start and why, without starting anything. No name: your stack."""
    names, env, _, _ = _parse_flags(argv)
    catalog, stk = load_catalog(), saved_stack()
    if not names:
        stk = _need_stack()
        show_plan(stacklib.stack_apps(stk, catalog), stk, env, "Your stack (stack.toml)")
        return 0
    profiles = {p.id: p for p in catalog.profiles}
    if len(names) == 1 and names[0] in profiles:
        p = profiles[names[0]]
        reach = stk.reach if stk else [stacklib.Reach.DOMAIN if (SERVICES_DIR / "cloudflared" / ".env").is_file() else stacklib.Reach.HOME]
        trial = stacklib.Stack(users=p.users, goals=list(p.goals), choices={k: list(v) for k, v in p.choices.items()}, reach=reach)
        show_plan(stacklib.stack_apps(trial, catalog), trial, env, f"Quick start '{p.label}' · {p.users} user(s)")
        return 0
    show_plan(names, stk, env, f"Starting {' '.join(names)}")
    return 0


def do_why(argv: list[str]) -> int:
    """`why <app>`: why it runs (or would): in your stack, the base, needed by or support of another app."""
    names, _, _, _ = _parse_flags(argv)
    if len(names) != 1:
        raise stacklib.StackError("usage: homeserver.py why <app>")
    app = names[0]
    if app not in APP_FACTS:
        raise stacklib.StackError(f"no app called {app!r}")
    stk, running = saved_stack(), set(get_running_services())
    state = "running" if app in running else "stopped"
    if app in stack_base(stk):
        print(f"{app} ({state}): part of the base, under every app; start/stop/remove never stop it")
        return 0
    if stk is not None:
        plan = stack_plan(stk, load_catalog())
        if app in plan.order:
            why = plan.reason[app]
            if why == "chosen":
                goal = next((g.label for g in load_catalog().goals if g.id in stk.goals
                             and app in g.apps(stk.choices.get(g.id), strict=False)), None)
                why = f"in your stack ({'goal: ' + goal if goal else 'added by you'})"
            print(f"{app} ({state}): {why}")
        elif app in stk.remove:
            print(f"{app} ({state}): taken out of your stack by you ('add {app}' puts it back)")
        else:
            print(f"{app} ({state}): not in your stack")
    else:
        print(f"{app} ({state}): no stack.toml yet (run setup)")
    users = stacklib.needed_by(app, APP_FACTS, running)
    if users:
        print(f"  running apps that need it or have it as support: {', '.join(users)}")
    if replaces := _entry(app).get("replaces"):
        print(f"  instead of: {replaces}")
    f = APP_FACTS[app]
    for label, items in (("needs", f.needs), ("comes with", f.comes_with), ("uses", f.uses)):
        if items:
            print(f"  {label}: {', '.join(items)}")
    for other, together in f.pairs_with:
        print(f"  goes well with {other}: {together}")
    deps = shared_dependencies(app)[0]
    if deps:
        print(f"  shared server(s), started with it: {', '.join(deps)}")
    return 0


def do_start(argv: list[str]) -> int:
    """`start`: start the base and every app in your stack, in order; what is running is left alone."""
    _, env, _, _ = _parse_flags(argv)
    stk, catalog = _need_stack(), load_catalog()
    plan = stack_plan(stk, catalog)
    services = [*stack_base(stk), *plan.order]
    write_stack_envs(services, {}, stacklib.stack_env(stk, catalog))
    return start_services(services, env, "Stack start", stk.remove)


def _stop(targets: list[str], env: str, keep: list[str], flags: dict[str, bool], label: str) -> int:
    running = get_running_services()
    sp = stacklib.stop_plan(targets, APP_FACTS, running, keep, with_dependents=flags["--with-dependents"])
    if sp.blocked:
        for app, users in sp.blocked.items():
            error(f"{app} is needed by running {', '.join(users)}: stop those first, or add --with-dependents")
        return 1
    if not sp.order:
        success("nothing to stop: none of it is running")
        return 0
    run_list(do_down, list(sp.order), env, None, label, no_backup=flags["--no-backup"])
    release_shared_dbs(env)
    return 1 if RUN_FAILED else 0


def do_stop(argv: list[str]) -> int:
    """`stop`: stop every app in your stack, each with a snapshot (--no-backup skips them). The base stays up."""
    _, env, _, flags = _parse_flags(argv)
    stk = _need_stack()
    plan = stack_plan(stk, load_catalog())
    return _stop(list(plan.order), env, stack_base(stk), flags, "Stack stop")


def do_add(argv: list[str]) -> int:
    """`add <app ...>`: put apps in your stack: preview, write their settings, start them with what they need."""
    names, env, assume_yes, _ = _parse_flags(argv)
    if not names:
        raise stacklib.StackError("usage: homeserver.py add <app ...>")
    stk, catalog = _need_stack(), load_catalog()
    for n in names:
        if n not in APP_FACTS or not (SERVICES_DIR / n).is_dir():
            raise stacklib.StackError(f"no app called {n!r}")
    plan = show_plan(names, stk, env, f"Adding {' '.join(names)}")
    if not _yes("Add to your stack and start?", default=True, assume_yes=assume_yes):
        info("Cancelled: nothing changed")
        return 0
    current = stacklib.stack_apps(stk, catalog)
    for n in names:
        if n in stk.remove:
            stk.remove.remove(n)
        if n not in current and n not in stk.add:
            stk.add.append(n)
    save_stack(stk)
    services = [*stack_base(stk), *plan.order]
    write_stack_envs(services, ask_values(services), stacklib.stack_env(stk, catalog))
    return start_services(services, env, f"Add {' '.join(names)}", stk.remove)


def do_remove(argv: list[str]) -> int:
    """`remove <app ...>`: take apps out of your stack and stop them (a snapshot first). Data is kept."""
    names, env, assume_yes, flags = _parse_flags(argv)
    if not names:
        raise stacklib.StackError("usage: homeserver.py remove <app ...>")
    stk, catalog = _need_stack(), load_catalog()
    base = stack_base(stk)
    plan = stack_plan(stk, catalog)
    for n in names:
        if n in base:
            raise stacklib.StackError(f"{n} is part of the base and stays: every app stands on it")
        owners = [a for a in plan.order if n in APP_FACTS[a].comes_with and a not in names]
        if owners:
            hook = {o: _entry(o).get("unhook", {}).get(n) for o in owners}
            warn(f"{n} is support for {', '.join(owners)}: without it they lose what it gives them")
            if not _yes(f"Take {n} out anyway?", default=False, assume_yes=assume_yes):
                info("Cancelled: nothing changed")
                return 0
            for owner, cmd in hook.items():
                if not cmd:
                    continue
                if owner in get_running_services():
                    ok, _, err = BACKEND.db_exec(owner, cmd)
                    (success if ok else warn)(f"{owner}: {' '.join(cmd[4:]) if ok else 'could not switch off its side: ' + err.strip()[:200]}")
                else:
                    info(f"when {owner} runs, switch off its side of it: {RUNTIME} exec {owner} {' '.join(cmd)}")
    for n in names:
        if n in stk.add:
            stk.add.remove(n)
        elif n not in stk.remove:
            stk.remove.append(n)
    keep_plan = stack_plan(stk, catalog)
    still_needed = {n: needers for n in names if (needers := [a for a in keep_plan.order if n in APP_FACTS[a].needs])}
    if still_needed:
        for n, needers in still_needed.items():
            error(f"{n} is needed by {', '.join(needers)} in your stack: remove those too, or keep it")
        return 1
    save_stack(stk)
    success(f"taken out of your stack: {' '.join(names)} (data kept; 'add' brings it back)")
    return _stop(names, env, [*base, *keep_plan.order], flags, f"Remove {' '.join(names)}")


# ── setup ──


def set_root_env(values: dict[str, str]) -> None:
    """Set keys in the root .env (created from .env.example when missing), in place; other lines are kept."""
    path = BASE_DIR / ".env"
    if not path.is_file():
        shutil.copy(BASE_DIR / ".env.example", path)
    lines = path.read_text(encoding="utf-8").splitlines()
    left = dict(values)
    for i, line in enumerate(lines):
        m = _ENV_KEY_LINE.match(line)
        if m and m.group(1) in left:
            lines[i] = f"{m.group(1)}={left.pop(m.group(1))}"
    lines += [f"{k}={v}" for k, v in left.items()]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    os.chmod(path, 0o600)


def _pick_numbers(text: str, count: int) -> list[int]:
    picks = []
    for part in re.split(r"[,\s]+", text.strip()):
        if part.isdigit() and 1 <= int(part) <= count:
            picks.append(int(part))
    return picks


def _check_folder(key: str, value: str) -> str | None:
    """A problem with a data folder, or None. Creating a missing one is offered by the caller."""
    p = Path(os.path.expanduser(value))
    if not p.is_absolute():
        return "use a full path (starting with / or ~)"
    if p.exists() and not os.access(p, os.W_OK):
        return "is not writable by you"
    return None


def _ask_one_folder(question: str) -> dict[str, str]:
    """One folder for everything; the three path settings are made inside it."""
    while True:
        home = _ask(question, "~/homeserver-data").rstrip("/")
        problem = _check_folder("DATA_DIR", home)
        folders = {"DATA_DIR": home, "MEDIA_DIR": f"{home}/media", "BACKUP_ROOT": f"{home}/snapshots"}
        if problem is None:
            try:
                for folder in folders.values():
                    Path(os.path.expanduser(folder)).mkdir(parents=True, exist_ok=True)
                return folders
            except OSError as exc:
                problem = f"can't be created ({exc.strerror})"
        warn(f"{home} {problem}")


def reach_env(stk: stacklib.Stack) -> dict[str, str]:
    """The root .env values that follow from who uses the server and how it is reached."""
    reach = set(stk.reach)
    access = (Access.INTERNET if stacklib.Reach.DOMAIN in reach
              else Access.PRIVATE if reach & {stacklib.Reach.VPN, stacklib.Reach.TAILSCALE}
              else Access.HOME if stacklib.Reach.LAN in reach else Access.LOCAL)
    return {"HOMESERVER_USERS": str(stk.users), "ACCESS": str(access),
            "HOME_NETWORK": "on" if stacklib.Reach.LAN in reach else "off",
            "WG_TUNNEL": "on" if stacklib.Reach.VPN in stk.reach else "off", "HOMESERVER_ENV": "prod"}


def needs_domain(stk: stacklib.Stack) -> bool:
    """A VPN and the tunnel need a real domain. The home network alone can do with .local names."""
    return bool({stacklib.Reach.DOMAIN, stacklib.Reach.VPN, stacklib.Reach.TAILSCALE} & set(stk.reach))


def domain_problem(domain: str, stk: stacklib.Stack) -> str | None:
    if domain == LOCAL_NAMES and not needs_domain(stk):
        return None
    if EXAMPLE_TEXT.search(domain) or not re.fullmatch(r"(?=.{4,253}$)([a-z0-9]([a-z0-9-]*[a-z0-9])?\.)+[a-z][a-z0-9-]*[a-z0-9]", domain):
        return "use a domain name you own, like home.mydomain.net"
    if domain.endswith((".local", ".localhost")):
        return f"{domain} can't be a domain of your own"
    return None


def home_address() -> str | None:
    """This machine's IPv4 address on the network its default route uses. Sends nothing: connecting a UDP socket only
    makes the system choose an address."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(("192.0.2.1", 9))
            return s.getsockname()[0]
        except OSError:
            return None


def own_names_need_hosts(nsswitch: Path = Path("/etc/nsswitch.conf")) -> bool:
    """Whether this machine can't open its own .local names: systemd-resolved ignores answers that come from the same
    machine. Avahi's lookup (mdns in nsswitch.conf) and macOS take them."""
    try:
        line = next(ln for ln in nsswitch.read_text(encoding="utf-8").splitlines() if ln.startswith("hosts:"))
    except (OSError, StopIteration):
        return False
    return "mdns" not in line


def local_hosts_line() -> str:
    """The /etc/hosts line for this machine itself: every name services/local-names answers for the other devices."""
    apps = {e.get("sub") or e["slug"] for e in _SERVICES_DATA["services"] if e.get("category")}
    return "127.0.0.1 " + " ".join(f"{n}.local" for n in sorted(apps | {"status", "homeserver"}))


def home_network_problem() -> str | None:
    import ipaddress
    addr = home_address()
    if addr and not ipaddress.ip_address(addr).is_private:
        return (f"this machine has a public address ({addr}), so \"home network\" would open it to the internet: "
                "use the VPN or the domain")
    return None


def reach_notes(stk: stacklib.Stack, root: dict[str, str], apps: list[str]) -> list[str]:
    """What the user still has to do, or should know, for devices to reach the server. `root`: the .env being written."""
    import ipaddress
    reach, domain, rootless = set(stk.reach), root.get("DOMAIN", ""), root.get("RUNTIME") == "podman" and os.getuid() != 0
    addr = home_address() or "<this machine's address>"
    plain = plain_http(access_level(reach_env(stk)), domain)
    notes: list[str] = []
    if plain and (broken := [a for a in apps if _entry(a).get("needs_https")]) and stacklib.Reach.LAN in reach:
        notes.append(f"Without a domain there is no https, and {', '.join(_entry(a).get('name') or a for a in broken)} "
                     "won't work in the browser of another device.")
    if stacklib.Reach.LAN in reach:
        port = (root.get("PROXY_PORT") or "80") if plain else (root.get("HTTPS_PORT") or "443")
        try:
            net = str(ipaddress.ip_network(f"{addr}/24", strict=False))
        except ValueError:
            net = "<your network>/24"
        if plain:
            notes.append(f"On other devices, open http://homeserver.local{'' if port == '80' else ':' + port}")
        else:
            notes.append(f"Give this computer a fixed address in your router, then add a DNS record for your domain: "
                         f"*.{domain} → {addr} (at Cloudflare: type A, \"DNS only\").")
        if plain and own_names_need_hosts():
            notes.append("This computer can't look up its own .local names. To open the apps here too, run once: "
                         "uv run homeserver.py local-hosts | sudo tee -a /etc/hosts")
        if shutil.which("ufw"):
            notes.append(f"If its firewall is on, allow your home network: sudo ufw allow from {net} to any port {port} proto tcp")
    if stacklib.Reach.VPN in reach:
        if stacklib.Reach.LAN not in reach:
            notes.append(f"Add a DNS record for your domain: *.{domain} → 10.8.0.1 (at Cloudflare: type A, \"DNS only\").")
        else:
            notes.append(f"In each VPN device's allowed addresses, include {addr}/32: your domain points there.")
        if rootless:
            notes.append("WireGuard here needs root on this machine, which Podman under your own user doesn't have: "
                         "it probably won't start. Tailscale is the better choice with Podman.")
    if stacklib.Reach.TAILSCALE in reach:
        notes.append("Install Tailscale on this computer and your devices (docs/03b-tailscale.md), then run here once: "
                     "sudo tailscale serve --bg --tcp 443 tcp://127.0.0.1:8443")
        if stacklib.Reach.LAN not in reach:
            notes.append(f"Add a DNS record for your domain: *.{domain} → what 'tailscale ip -4' shows "
                         "(at Cloudflare: type A, \"DNS only\").")
        else:
            notes.append(f"Your domain points to {addr}, so devices away from home also need this, approved in Tailscale's "
                         f"admin page: sudo tailscale set --advertise-routes={addr}/32")
    return notes


def reach_overrides(stk: stacklib.Stack, catalog: stacklib.Catalog) -> dict[str, dict[str, str]]:
    """Settings a new app .env gets from the answers. Certificates come from the real issuer where nothing else gives
    https: acme's own default is the test issuer, which browsers don't trust."""
    env = stacklib.stack_env(stk, catalog)
    if reach_env(stk)["ACCESS"] in (Access.HOME, Access.PRIVATE):
        env.setdefault("acme", {})["ACME_SERVER"] = "letsencrypt"
    return env


def ask_runtime(root: dict[str, str], moving: bool) -> str:
    """Docker or Podman. `moving`: apps were set up here before, and their data stays with the one they ran on."""
    default = default_runtime(root)
    names = list(RUNTIMES)
    print(f"{BOLD}First: what should run your apps?{RESET}")
    hints = {"docker": "the usual choice", "podman": "runs under your own account, without a root service"}
    for i, r in enumerate(names, 1):
        problem = runtime_problem(r)
        print(f"  ({i}) {RUNTIMES[r]}: {hints[r]}" + (f"  {YELLOW}({problem}){RESET}" if problem else ""))
    while True:
        pick = _pick_numbers(_ask("Docker or Podman", str(names.index(default) + 1)), len(names))
        chosen = names[pick[0] - 1] if pick else default
        if moving and chosen != root.get("RUNTIME", "docker"):
            warn(RUNTIME_MOVE)
            if not _yes(f"Switch to {RUNTIMES[chosen]} anyway?", default=False, assume_yes=False):
                continue
        return chosen


RUNTIME_MOVE = ("Apps you have now, and their data, don't move along. Back them up to a backup drive and stop them first, "
                "then restore them after the switch")


def setup_base(stk: stacklib.Stack, domain: str) -> list[str]:
    """The base these answers need. Not SERVICES_MIN: the ACCESS being written may differ from the one loaded here."""
    access = access_level(reach_env(stk))
    base = [s["slug"] for s in _SERVICES_DATA["services"] if is_managed_service(s)
            and (s.get("tier") == "min" or (s.get("tier") == "expose" and expose_needed(s["slug"], access, domain)))]
    if stacklib.Reach.VPN in stk.reach and (SERVICES_DIR / "wg-easy").is_dir():
        base.append("wg-easy")
    return base


def setup_services(stk: stacklib.Stack, plan: stacklib.Plan, domain: str) -> list[str]:
    """Everything these answers run: the base, the apps, and the shared servers they use."""
    services = [*setup_base(stk, domain), *plan.order]
    for s in plan.order:
        services += [d for d in shared_dependencies(s)[0] if d not in services]
    return services


def ask_setup(stk: stacklib.Stack | None, catalog: stacklib.Catalog) -> tuple[stacklib.Stack, dict[str, str]]:
    """The five questions. Returns the answers and the root .env values to set. Defaults: your earlier answers."""
    root = load_env_file(BASE_DIR / ".env")
    print(f"\n{BOLD}Set up your server{RESET}: five questions. Enter keeps the value in [brackets].\n")
    runtime = ask_runtime(root, moving=stk is not None)
    print()
    # 1. Who
    print(f"{BOLD}1 of 5  Who will use it?{RESET} A quick start ticks goals for you; you can change them at question 4.")
    for i, p in enumerate(catalog.profiles, 1):
        print(f"  ({i}) {p.label}")
    print(f"  ({len(catalog.profiles) + 1}) Start empty" + ("" if stk is None else f"\n  ({len(catalog.profiles) + 2}) Keep my answers"))
    default = str(len(catalog.profiles) + 2) if stk else "1"
    pick = _pick_numbers(_ask("Pick one", default), len(catalog.profiles) + 2)
    choice = pick[0] if pick else int(default)
    if stk is not None and choice == len(catalog.profiles) + 2:
        new = stacklib.Stack(users=stk.users, reach=list(stk.reach), goals=list(stk.goals), choices={k: list(v) for k, v in stk.choices.items()},
                             email=stk.email, add=list(stk.add), remove=list(stk.remove))
    elif choice <= len(catalog.profiles):
        p = catalog.profiles[choice - 1]
        new = stacklib.Stack(users=p.users, goals=list(p.goals), choices={k: list(v) for k, v in p.choices.items()})
    else:
        new = stacklib.Stack()
    if stk is None:
        new.reach = [stacklib.Reach.HOME]  # start private: exposing the server is a choice, never the default
    while True:
        users = _ask("How many people will use it?", str(new.users))
        if users.isdigit() and int(users) >= 1:
            new.users = int(users)
            break
        warn("a whole number, 1 or more")
    # 2. Reach
    print(f"\n{BOLD}2 of 5  Who can open your apps?{RESET} This computer always can. Pick one or more, e.g. 2,3")
    reaches = list(stacklib.Reach)
    labels = {stacklib.Reach.HOME: "Only this computer (no domain or internet needed)",
              stacklib.Reach.LAN: "Home network: phones and laptops on your Wi-Fi",
              stacklib.Reach.VPN: "Private network: your own devices from anywhere (WireGuard; needs a domain)",
              stacklib.Reach.TAILSCALE: "Private network with Tailscale (you install it; needs a domain)",
              stacklib.Reach.DOMAIN: "Internet: anyone with the address (Cloudflare Tunnel; needs a domain)"}
    for i, r in enumerate(reaches, 1):
        print(f"  ({i}) {labels[r]}")
    default = ",".join(str(reaches.index(r) + 1) for r in new.reach)
    while True:
        picked = _pick_numbers(_ask("Pick", default), len(reaches)) or _pick_numbers(default, len(reaches))
        new.reach = [reaches[i - 1] for i in dict.fromkeys(picked)]
        if stacklib.Reach.LAN not in new.reach or not (problem := home_network_problem()):
            break
        warn(problem)
    root_set = reach_env(new)
    current_domain = root.get("DOMAIN", "")
    if EXAMPLE_TEXT.search(current_domain):
        current_domain = ""
    if current_domain and domain_problem(current_domain, new):
        current_domain = ""
    if root_set["ACCESS"] == Access.HOME:
        print("  With a domain at Cloudflare your apps get https. Without one they are at http://<app>.local.")
    while root_set["ACCESS"] != Access.LOCAL:
        domain = _ask("Your domain, e.g. home.example.org" + ("" if needs_domain(new) else " (or local: no domain)"),
                      current_domain or ("" if needs_domain(new) else LOCAL_NAMES)).lower()
        if problem := domain_problem(domain, new):
            warn(problem)
            continue
        root_set["DOMAIN"] = domain
        break
    root_set |= machine_env(runtime, root, root_set)
    if root_set.get("HOMESERVER_SUBNET", HOMESERVER_SUBNET) != (root.get("HOMESERVER_SUBNET") or HOMESERVER_SUBNET):
        info(f"The apps' own network will use {root_set['HOMESERVER_SUBNET']}: the usual one is taken here")
    # 3. Folders
    print(f"\n{BOLD}3 of 5  Where should your data live?{RESET} One folder is enough; everything goes into it.")
    hints = {"DATA_DIR": "App data (databases, settings), best on an SSD", "MEDIA_DIR": "Photos, films and other big files",
             "BACKUP_ROOT": "Snapshots, best on another disk"}
    given = {k: root.get(k, "") for k in PATH_KEYS}
    split = any(given.values()) or _yes("Use a separate folder or drive for photos or snapshots?", default=False, assume_yes=False)
    if not split:
        given = _ask_one_folder("Folder")
    for key in PATH_KEYS:
        while True:
            val = _ask(f"{hints[key]} ({key})", given[key]) if split else given[key]
            if not val:
                warn(f"{key} is needed")
                continue
            if problem := _check_folder(key, val):
                warn(f"{val} {problem}")
                continue
            p = Path(os.path.expanduser(val))
            if not p.exists():
                if not _yes(f"{p} does not exist. Create it?", default=True, assume_yes=False):
                    continue
                p.mkdir(parents=True)
            root_set[key] = val
            free = shutil.disk_usage(p).free
            if free < 20 * 2**30:
                warn(f"only {free / 2**30:.0f} GB free there")
            break
    try:
        if os.stat(os.path.expanduser(root_set["BACKUP_ROOT"])).st_dev == os.stat(os.path.expanduser(root_set["DATA_DIR"])).st_dev:
            warn("snapshots are on the same disk as the data: they undo a mistake, but a disk failure takes both")
            info("for that, connect a backup drive afterwards: make backups-setup")
    except OSError:
        pass
    # 4. Goals
    print(f"\n{BOLD}4 of 5  What do you want it to do?{RESET} Type numbers to tick or untick, Enter when done.")
    ticked = list(new.goals)
    goal_of = {a: i for i, g in enumerate(catalog.goals, 1) for c in g.choices for a in c.apps}  # app -> its goal's number
    while True:
        for i, g in enumerate(catalog.goals, 1):
            mark = "x" if g.id in ticked else " "
            apps = g.apps(new.choices.get(g.id), strict=False)
            instead = ", ".join(dict.fromkeys(r for a in apps if (r := _entry(a).get("replaces"))))
            extra = f"  · instead of {instead}" if instead and len(g.choices) == 1 else ""
            if g.id in ticked:
                picks = [c.label.split(" (")[0] for c in g.picked(new.choices.get(g.id), strict=False)] if len(g.choices) > 1 else []
                extra += f"  [{'; '.join(picks)}]" if picks else ""
                support = [c for a in apps for c in APP_FACTS[a].comes_with]
                extra += f"  (comes with {', '.join(support)})" if support else ""
                chosen = {a for gid in ticked for a in catalog.goal(gid).apps(new.choices.get(gid), strict=False)}
                pairs = [f"{other} (tick {goal_of[other]})" if other in goal_of else other
                         for a in apps for other, _ in APP_FACTS[a].pairs_with if other not in chosen]
                extra += f"  (goes well with {', '.join(dict.fromkeys(pairs))})" if pairs else ""
            print(f"  {i:>2} [{mark}] {g.label}{extra}")
        reply = _ask("Toggle (e.g. 3 7), or Enter")
        if not reply:
            break
        for n in _pick_numbers(reply, len(catalog.goals)):
            gid = catalog.goals[n - 1].id
            ticked.remove(gid) if gid in ticked else ticked.append(gid)
    new.goals = [g.id for g in catalog.goals if g.id in ticked]
    for gid in new.goals:
        g = catalog.goal(gid)
        if len(g.choices) < 2:
            continue
        print(f"\n  {BOLD}{g.label}: {g.question or 'which one?'}{RESET} Pick one or more: each app does it its own way.")
        for i, c in enumerate(g.choices, 1):
            instead = ", ".join(dict.fromkeys(r for a in c.apps if (r := _entry(a).get("replaces"))))
            print(f"    ({i}) {c.label}" + (f"  · instead of {instead}" if instead else ""))
        ids = [c.id for c in g.choices]
        default = " ".join(str(ids.index(c.id) + 1) for c in g.picked(new.choices.get(gid), strict=False))
        picks = _pick_numbers(_ask("  Pick (e.g. 1 2)", default), len(ids)) or _pick_numbers(default, len(ids))
        new.choices[gid] = [ids[n - 1] for n in dict.fromkeys(sorted(picks))]
    new.choices = {k: v for k, v in new.choices.items() if k in new.goals}
    # 5. Email
    print(f"\n{BOLD}5 of 5  Should apps send real email?{RESET} For password resets, invites and alerts.")
    print("  No: Mailpit keeps every message on the server, readable at mailpit.<your domain>.")
    print("  Yes: no Mailpit. Each app's SMTP settings are in its own .env (SMTP_HOST=mailpit as written):")
    print("       point them at your mail server yourself; until then their email goes nowhere.")
    new.email = stacklib.Email.SMTP if _yes("Real email?", default=new.email is stacklib.Email.SMTP, assume_yes=False) else stacklib.Email.CATCH
    return new, root_set


def setup_from_backup() -> int:
    """A new machine with a backup drive: one folder question, then the drive's own settings and every app."""
    have = load_env_file(BASE_DIR / ".env")
    if not all(have.get(k) for k in PATH_KEYS):
        folders = _ask_one_folder("Folder for your data on this computer")
        runtime = ask_runtime(have, moving=False)
        set_root_env({**{k: v for k, v in folders.items() if not have.get(k)}, **machine_env(runtime, have, have)})
    # Fresh processes: this one read the root .env before the folders, the drive and the old settings were in it.
    me = [sys.executable, str(Path(__file__).resolve()), "backups"]
    for step in (["setup"], ["restore-server"], ["restore", "all"]):
        if rc := subprocess.run([*me, *step]).returncode:
            error("stopped there; what is done stays done. Carry on with: make backups-restore s=all")
            return rc
    return 0


def do_setup(argv: list[str]) -> int:
    """`setup [--answers stack.toml] [--yes] [--no-start]`: the guided first run. Answers five questions (or reads
    them from a file), shows the plan, writes the root .env keys, stack.toml and every app's .env, then starts."""
    answers_file = argv[argv.index("--answers") + 1] if "--answers" in argv[:-1] else None
    assume_yes = "--yes" in argv or "-y" in argv
    no_start = "--no-start" in argv
    catalog = load_catalog()
    if answers_file:
        stk = stacklib.load_stack(Path(answers_file))
        root = load_env_file(BASE_DIR / ".env")
        if stacklib.Reach.LAN in stk.reach and (problem := home_network_problem()):
            error(problem)
            return 1
        needed = PATH_KEYS if reach_env(stk)["ACCESS"] == Access.LOCAL else ("DOMAIN", *PATH_KEYS)
        missing = [k for k in needed if not root.get(k) or EXAMPLE_TEXT.search(root.get(k, ""))]
        if missing:
            error(f"--answers needs {', '.join(missing)} in the root .env (restore it from a backup, or set them): never guessed")
            return 1
        root_set = reach_env(stk)
    elif not sys.stdin.isatty():
        error("setup asks questions: run it in a terminal, or pass --answers stack.toml")
        return 1
    else:
        if saved_stack() is None and _yes("Bring back apps from a backup drive?", default=False, assume_yes=False):
            return setup_from_backup()
        stk, root_set = ask_setup(saved_stack(), catalog)
    apps = stacklib.stack_apps(stk, catalog)
    print()
    plan = show_plan(apps, stk, "prod", f"Your server · {stk.users} user(s) · {', '.join(stk.reach)} · email: {stk.email}")
    after = {**load_env_file(BASE_DIR / ".env"), **root_set}
    services = setup_services(stk, plan, after.get("DOMAIN", ""))
    notes = reach_notes(stk, after, list(plan.order))
    for n in notes:
        info(n)
    if not _yes("\nWrite the settings?", default=True, assume_yes=assume_yes):
        info("Cancelled: nothing written")
        return 0
    given = ask_values(services) if not answers_file else {}
    set_root_env(root_set)
    success(f"root .env: set {', '.join(root_set)}")
    save_stack(stk)
    success(f"{STACK_FILE.name}: your answers, saved (in every backup with the root .env)")
    # write_service_env reads the root .env afresh, so the new DOMAIN is used; start runs in a fresh process for
    # the same reason (this one loaded the old folders and domain at import).
    write_stack_envs(services, given, reach_overrides(stk, catalog))
    now = load_env_file(BASE_DIR / ".env")
    if now.get("RUNTIME") == "podman" and not prepare_podman(now.get("DOCKER_SOCKET") or podman_socket()):
        return 1
    if no_start or not _yes("Start now?", default=True, assume_yes=assume_yes):
        info("Saved. Start any time with: uv run homeserver.py start")
        return 0
    return subprocess.run([sys.executable, str(Path(__file__).resolve()), "start", "--env", "prod"]).returncode


# ── Backup drive: every app's copies on another disk (restic) ────────
#
# Next to the quick local snapshots that `down` takes: one encrypted, incremental store with everything an app
# needs, photos included, that can bring it back on another machine. store.py knows restic; this part knows the apps.
# Words the user sees: "backup drive" and "copy", never repository or snapshot id alone.

LAST_STORE_RUN = ".last-backup-drive-run"  # in BACKUP_ROOT, touched by a complete `backups save all`


@dataclass(frozen=True)
class AppSources:
    """What of one app goes into a copy."""
    volumes: list[str]
    folders: dict[str, Path]  # path setting -> folder on this machine
    left_out: dict[str, str]  # path setting -> folder not copied (services.json "backup_skip")
    shared_db: bool

    @property
    def has_data(self) -> bool:
        return bool(self.volumes or self.folders or self.shared_db)


def app_sources(service: str) -> AppSources:
    """Volumes, data and media folders, and a database on a shared server. cache/ folders are regenerable and the
    shared servers themselves hold other apps' data (each app's own copy has its database), so neither is copied."""
    if service in SHARED_DB_SERVICES.values():
        return AppSources([], {}, {}, False)
    example = load_env_file(SERVICES_DIR / service / ".env.example")
    skip = set(_entry(service).get("backup_skip", []))
    folders: dict[str, Path] = {}
    left_out: dict[str, str] = {}
    for key in managed_path_keys(service):
        if key in example and _env_path(service, example[key]).is_relative_to(LEGACY_DATA_DIR / "cache"):
            continue
        p = data_root_for(service) if key == "DATA_ROOT" else service_path(service, key)
        if p is None or not p.is_dir():
            continue
        if key in skip:
            left_out[key] = str(p)
        elif not any(p == other or p.is_relative_to(other) for other in folders.values()):
            folders[key] = p
    creds = shared_db_creds(service)
    if creds and BACKEND.container_status(creds["container"]) != "running":
        # It can't be asked. Never "no database": an app whose server is off would look as if it had nothing to lose.
        database = BACKEND.volume_exists(f"{creds['container']}_{creds['container']}-data")
    else:
        database = bool(creds) and shared_db_exists(service)
    return AppSources(BACKEND.volumes_for_project(service), folders, left_out, database)


def saved_services() -> list[str]:
    """Every app set up on this machine (it has a .env or data), in start order."""
    return [s["slug"] for s in _SERVICES_DATA["services"] if (SERVICES_DIR / s["slug"]).is_dir()
            and ((SERVICES_DIR / s["slug"] / ".env").is_file() or app_sources(s["slug"]).has_data)]


def store_repo() -> Path:
    return BACKUP_STORE / "restic"


def store_problem() -> str | None:
    """Why the backup drive can't be used now, or None. Checked before every use: Docker would create a missing
    folder, and the copies of an unplugged drive would land on the system disk."""
    if BACKUP_STORE is None:
        return "no backup drive set up yet: run 'homeserver.py backups setup'"
    if not (store_repo() / "config").is_file():
        return f"the backup drive isn't there ({BACKUP_STORE}): plug it in and open it once in your file manager"
    if not BACKUP_STORE_PASSWORD:
        return "BACKUP_STORE_PASSWORD is empty in the root .env: run 'homeserver.py backups setup' to enter it"
    return None


def store_run(args: list[str], mounts: list[storelib.Mount] | None = None,
              on_line: Callable[[str], None] | None = None) -> tuple[int, bytes, str]:
    repo = storelib.Mount(source=str(store_repo()), target=storelib.REPO_MOUNT, writable=True)
    return BACKEND.restic([*args], [repo, *(mounts or [])], BACKUP_STORE_PASSWORD, on_line)


def store_error(what: str, rc: int, err: str) -> None:
    reason = {10: "nothing is set up in that folder", 11: "another backup is using the drive, try again when it is done",
              12: "the backup password is wrong"}.get(rc) or (err.strip().splitlines() or [f"restic exit {rc}"])[-1][:300]
    error(f"{what}: {reason}")


def store_snapshots() -> list[storelib.Snapshot] | None:
    rc, out, err = store_run(["snapshots", "--json", "--no-lock"])
    if rc != 0:
        store_error("couldn't read the backup drive", rc, err)
        return None
    return storelib.parse_snapshots(out)


def _progress(service: str) -> Callable[[str], None] | None:
    """A percentage on one line, in a terminal only."""
    if not sys.stdout.isatty():
        return None

    def show(line: str) -> None:
        try:
            raw = json.loads(line)
        except ValueError:
            return
        if raw.get("message_type") == "status":
            done = f"{raw.get('percent_done', 0) * 100:3.0f}%  {storelib.size_text(raw.get('bytes_done', 0))}"
            print(f"\r  {service}: {done} of {storelib.size_text(raw.get('total_bytes', 0))}   ", end="", flush=True)
        elif raw.get("message_type") == "summary":
            print("\r" + " " * 70 + "\r", end="", flush=True)
    return show


def _source_mounts(service: str, src: AppSources, writable: bool = False) -> list[storelib.Mount]:
    base = storelib.app_path(service)
    return [*(storelib.Mount(source=v, target=f"{base}/volumes/{v}", writable=writable) for v in src.volumes),
            *(storelib.Mount(source=str(p.resolve()), target=f"{base}/folders/{k}", writable=writable)
              for k, p in src.folders.items())]


def _write_meta(service: str, src: AppSources, meta: Path, running: bool) -> bool:
    """The part of a copy that isn't on disk as it is: the manifest, the settings files and a shared database."""
    files = host_config_files() if service == storelib.HOST_APP else service_config_files(service)
    for rel in files:
        dest = meta / "config" / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        write_private(dest, (CONFIG_ROOT / rel).read_bytes())
    if src.shared_db:
        (meta / "database").mkdir()
        if not dump_shared_db(service, meta / "database", "latest"):
            return False
    manifest = storelib.Manifest(service=service, running=running, volumes=tuple(src.volumes),
                                 folders={k: str(p) for k, p in src.folders.items()}, left_out=src.left_out,
                                 shared_db=src.shared_db)
    write_private(meta / "manifest.json", manifest.to_json().encode())
    return True


def _store_backup(service: str, mounts: list[storelib.Mount], tags: tuple[str, ...]) -> dict | None:
    """One restic backup. None unless it is complete: restic also keeps a copy with unreadable files (exit 3),
    which must never pass for a good one, so that one is removed again."""
    rc, out, err = store_run(storelib.backup_args(service, tags), mounts, _progress(service))
    done = storelib.summary(out.decode(errors="replace"))
    if rc == 0 and done.get("snapshot_id"):
        return done
    if storelib.TAG_EARLY in tags and rc == 3:
        return done  # files change under a running app; the copy after it stopped is the one that counts
    store_error(f"{service}: not saved", rc, err)
    if done.get("snapshot_id"):
        store_run(["forget", done["snapshot_id"]])
    return None


def save_app(service: str, env: str, tags: tuple[str, ...] = (), restart: bool = True) -> bool:
    """Save one app to the backup drive. A running app is copied once while it runs, then stopped for a second,
    short pass that only reads what changed meanwhile: files and database then match, and 150 GB of photos don't
    mean hours offline. An app with settings but no data gets just those saved, without stopping it."""
    src = AppSources([], {}, {}, False)
    if service != storelib.HOST_APP:
        if ext := shared_db_external(service):
            warn(f"{service}: its database is on {ext} (DB_HOST), not in this copy: use that provider's backups")
        # Started before looking: only a running server can say whether this app has a database on it.
        if app_sources(service).has_data and not shared_db_ready(service, env, provision=False):
            return False
        src = app_sources(service)
    was_running = src.has_data and service in get_running_services()
    data = _source_mounts(service, src)
    done = None
    stopped = False
    BACKUP_ROOT.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".backup-drive-", dir=BACKUP_ROOT) as tmp:  # mode 700: holds secrets
        try:
            if was_running:
                info(f"{service}: copying while it runs...")
                if data and _store_backup(service, data, (*tags, storelib.TAG_EARLY)) is None:
                    return False  # a full or broken drive: no reason to stop the app
                stopped = True
                if not do_down(service, env, None, no_backup=True):
                    return False
            info(f"{service}: saving...")
            meta = Path(tmp)
            if _write_meta(service, src, meta, running=was_running):
                mount = storelib.Mount(source=str(meta.resolve()), target=f"{storelib.app_path(service)}/meta")
                done = _store_backup(service, [*data, mount], tags)
        finally:
            if stopped and restart and not do_up(service, env, None, check_config=False):
                error(f"  {service} did not start again")
                done = None
    _tidy_store(service, thin=done is not None)
    if done is None:
        return False
    success(f"{service}: saved ({storelib.size_text(done.get('total_bytes_processed', 0))},"
            f" {storelib.size_text(done.get('data_added_packed', done.get('data_added', 0)))} new)")
    for key, where in src.left_out.items():
        warn(f"  not included: {where} ({key})")
    return True


def _tidy_store(service: str, thin: bool) -> None:
    """Drop the helper copies made while the app ran, and thin out old saves. Old saves only after a good one."""
    for snap in store_snapshots() or []:
        if snap.app == service and not snap.restorable:
            store_run(["forget", snap.id])
    if thin:
        rc, _, err = store_run(storelib.forget_args(service))
        if rc != 0:
            store_error(f"{service}: old copies not thinned out", rc, err)


def save_apps(services: list[str], env: str, everything: bool) -> int:
    failed = [s for s in services if not save_app(s, env)]
    if not save_app(storelib.HOST_APP, env):
        failed.append("the server's own settings")
    release_shared_dbs(env)
    if failed:
        error(f"not saved: {', '.join(failed)}")
        return 1
    if everything:
        store_run(["prune"])
        (BACKUP_ROOT / LAST_STORE_RUN).touch()
    success(f"Saved {len(services)} app(s) to the backup drive")
    return 0


# ── Bringing an app back ──

def _meta_files(snapshot: str, service: str) -> dict[str, bytes] | None:
    """A copy's meta folder, read into memory as a tar: no root-owned secrets left on this machine's disk."""
    base = f"{storelib.app_path(service)}/meta"
    rc, out, err = store_run(["dump", "--no-lock", "--archive", "tar", snapshot, base])
    if rc != 0:
        store_error(f"{service}: couldn't read its copy", rc, err)
        return None
    with tarfile.open(fileobj=io.BytesIO(out)) as tar:
        prefix = base.lstrip("/") + "/"
        return {m.name.lstrip("/").removeprefix(prefix): tar.extractfile(m).read() for m in tar.getmembers() if m.isfile()}


def _localised_env(service: str, saved: bytes) -> bytes:
    """The copy's .env with this machine's folders. Everything else must come from the copy: its passwords open its
    database, and its version numbers match its data."""
    text = saved.decode("utf-8")
    values = {ln.partition("=")[0].strip(): env_value(ln.partition("=")[2]) for ln in text.splitlines()
              if "=" in ln and not ln.lstrip().startswith("#")}
    here = load_env_file(SERVICES_DIR / service / ".env")
    example = load_env_file(SERVICES_DIR / service / ".env.example")
    change = {}
    for key in managed_path_keys(service):
        if key not in values:
            continue
        if here.get(key):
            change[key] = here[key]
        elif values[key].startswith(("/", "~")) and not Path(os.path.expanduser(values[key])).parent.is_dir():
            change[key] = example.get(key, "")  # the other machine's drive: back to the automatic folder
    return storelib.set_env_values(text, change).encode("utf-8")


def _restore_settings(service: str, meta: dict[str, bytes], overwrite: bool) -> bool:
    env_name = f"services/{service}/.env"
    entries = [(name.removeprefix("config/"), data) for name, data in sorted(meta.items()) if name.startswith("config/")]
    entries = [(n, _localised_env(service, d) if n == env_name else d) for n, d in entries]
    if not entries:
        return True
    with tempfile.TemporaryDirectory(prefix=".backup-drive-", dir=BACKUP_ROOT) as tmp:
        archive = Path(tmp) / "config.tar.gz"
        return _write_tar(entries, archive) and restore_config_archive(archive, overwrite=overwrite, hint=False)


def restore_app(service: str, env: str, snap: storelib.Snapshot, start: bool | None = None) -> bool:
    """Put one app back from a copy: settings, volumes, folders, database. What is there now is saved first (tagged
    before-restore). start: None = as it was, here or when it was saved."""
    meta = _meta_files(snap.id, service)
    if meta is None:
        return False
    try:
        manifest = storelib.manifest_from_json(meta.get("manifest.json", b""))
    except storelib.StoreError as exc:
        error(f"{service}: {exc}")
        return False
    if not (SERVICES_DIR / service).is_dir():
        error(f"{service}: this version of homeserver has no such app")
        return False
    was_running = service in get_running_services()
    if app_sources(service).has_data:
        info(f"{service}: saving what is there now first...")
        if not save_app(service, env, tags=(storelib.TAG_BEFORE_RESTORE,), restart=False):
            error(f"{service}: nothing restored, because what is there now couldn't be saved")
            if was_running:
                do_up(service, env, None, check_config=False)
            return False
    if was_running and service in get_running_services() and not do_down(service, env, None, no_backup=True):
        return False  # settings only: save_app had no reason to stop it

    info(f"{service}: restoring the copy from {snap.time.astimezone():%d %b %Y %H:%M}...")
    BACKUP_ROOT.mkdir(parents=True, exist_ok=True)
    # Without data in the copy, settings already here win: a shared server's .env must keep matching its own volume.
    has_data = bool(manifest.volumes or manifest.folders or manifest.shared_db)
    if not _restore_settings(service, meta, overwrite=has_data):
        return False
    folders: dict[str, Path] = {}
    for key in manifest.folders:
        p = data_root_for(service) if key == "DATA_ROOT" else service_path(service, key)
        if p is None:
            error(f"{service}: {key} is not set in its .env, so its files have nowhere to go")
            return False
        p.mkdir(parents=True, exist_ok=True)
        folders[key] = p
    if not check_data_mounts(service):
        return False
    for v in manifest.volumes:
        if not BACKEND.volume_exists(v):
            BACKEND.volume_create(v)
    target = AppSources(list(manifest.volumes), folders, {}, manifest.shared_db)
    if mounts := _source_mounts(service, target, writable=True):
        rc, _, err = store_run(storelib.restore_args(snap.id, service), mounts)
        if rc != 0:
            store_error(f"{service}: restore incomplete, not starting it", rc, err)
            return False
    if manifest.shared_db and not _restore_shared_database(service, env, meta):
        return False
    success(f"{service}: restored")
    for key, where in manifest.left_out.items():
        warn(f"  was never in the copy: {where} ({key})")
    if start if start is not None else (was_running or manifest.running):
        return do_up(service, env, None)
    info(f"  start it with: uv run homeserver.py {env} up {service}")
    return True


def _restore_shared_database(service: str, env: str, meta: dict[str, bytes]) -> bool:
    if not shared_db_ready(service, env):
        return False
    with tempfile.TemporaryDirectory(prefix=".backup-drive-", dir=BACKUP_ROOT) as tmp:
        for name, data in meta.items():
            if name.startswith("database/"):
                write_private(Path(tmp) / Path(name).name, data)
        return restore_shared_db(service, Path(tmp))


# ── The commands ──

def _need_store() -> bool:
    if problem := store_problem():
        error(problem)
        return False
    return True


def backups_status(argv: list[str]) -> int:
    """Every app, when it was last saved, and whether everything is safe to lose."""
    if not _need_store():
        return 1
    snaps = store_snapshots()
    if snaps is None:
        return 1
    now = datetime.now(UTC)
    print(f"\n{BOLD}Backup drive{RESET}: {BACKUP_STORE}  ({storelib.size_text(shutil.disk_usage(BACKUP_STORE).free)} free)\n")
    print(f"  {'App':<22} {'Last saved':<18} {'Size':>9}  {'Copies':>6}")
    missing, old, skipped = [], [], []
    here = saved_services()
    for service in [*here, *sorted({s.app for s in snaps} - set(here) - {storelib.HOST_APP})]:
        src = app_sources(service) if service in here else None
        last = storelib.newest(snaps, service)
        copies = sum(1 for s in snaps if s.app == service and s.restorable)
        if src is not None and not src.has_data:
            continue  # settings only: saved too, but nothing a user would look for
        skipped += [f"{service}: {where}" for where in (src.left_out.values() if src else ())]
        if last is None:
            missing.append(service)
            print(f"  {service:<22} {RED}{'never':<18}{RESET} {'-':>9}  {0:>6}")
            continue
        if src is not None and now - last.time > timedelta(days=1):
            old.append(service)
        colour = YELLOW if src is not None and now - last.time > storelib.STALE_AFTER else ""
        note = "" if src is not None else "  (not on this machine)"
        print(f"  {service:<22} {colour}{storelib.age_text(last.time, now):<18}{RESET} {storelib.size_text(last.size):>9}  {copies:>6}{note}")
    print()
    if missing or old:
        if missing:
            warn(f"never saved: {', '.join(missing)}")
        if old:
            warn(f"not saved in the last 24 hours: {', '.join(old)}")
        warn("Not ready for a reset. Save everything first: make backups-save")
    else:
        success("Every app was saved in the last 24 hours.")
        info("Before a reset, also check: you have the backup password on paper (make backups-password), and your own files"
             " (Documents, Downloads, ...) are copied. They are not part of this.")
    for line in skipped:
        warn(f"not in the backup: {line}")
    print("\n  make backups-save [s=<app>]   make backups-restore s=<app>   make backups-check   make backups-list s=<app>\n")
    return 0


def backups_list(argv: list[str]) -> int:
    if not argv or not _need_store():
        if not argv:
            error("usage: homeserver.py backups list <app>")
        return 1
    snaps = store_snapshots()
    if snaps is None:
        return 1
    mine = [s for s in snaps if s.app == argv[0] and s.restorable]
    for s in mine:
        note = "  (what a restore replaced)" if storelib.TAG_BEFORE_RESTORE in s.tags else ""
        print(f"  {s.id[:8]}  {s.time.astimezone():%Y-%m-%d %H:%M}  {storelib.size_text(s.size):>9}{note}")
    if not mine:
        warn(f"no copies of {argv[0]}")
    return 0 if mine else 1


def backups_save(argv: list[str]) -> int:
    global NO_WG_START
    names, env, _, _ = _parse_flags(argv)
    everything = not names or names == ["all"]
    unknown = [] if everything else [n for n in names if not is_valid_service(n)]
    if unknown:
        error(f"no such app: {', '.join(unknown)}")
        return 1
    if not _need_store():
        return 1
    NO_WG_START = True  # restarting an app must never start the VPN as a side effect
    ensure_network()
    store_run(["unlock"])  # only locks of runs that died
    return save_apps(saved_services() if everything else names, env, everything)


def backups_restore(argv: list[str]) -> int:
    global NO_WG_START
    date = argv[argv.index("--date") + 1] if "--date" in argv[:-1] else None
    if date is not None:
        i = argv.index("--date")
        argv = argv[:i] + argv[i + 2:]
    names, env, assume_yes, _ = _parse_flags(argv)
    if not names:
        error("usage: homeserver.py backups restore <app ...|all> [--date 2026-12-31 | --date <id>] [--yes]")
        return 1
    if not _need_store():
        return 1
    snaps = store_snapshots()
    if snaps is None:
        return 1
    if names == ["all"]:
        names = [s["slug"] for s in _SERVICES_DATA["services"] if storelib.newest(snaps, s["slug"])]
    elif unknown := [n for n in names if not is_valid_service(n)]:
        error(f"no such app: {', '.join(unknown)}")
        return 1
    # On a new machine, the shared servers' own settings come first: their apps log in to them.
    servers = {d for n in names for d in shared_dependencies(n)[0]}
    first = [d for d in sorted(servers) if d in names or not (SERVICES_DIR / d / ".env").is_file()]
    names = [*(d for d in first if storelib.newest(snaps, d)), *(n for n in names if n not in first)]
    picks = {n: storelib.find(snaps, n, date) if date and n not in servers else storelib.newest(snaps, n) for n in names}
    if gone := [n for n, s in picks.items() if s is None]:
        error(f"no copy of {', '.join(gone)}" + (f" for {date}" if date else "") + " (see: homeserver.py backups list <app>)")
        return 1
    print(f"\n{BOLD}This puts back:{RESET}")
    for n, s in picks.items():
        print(f"  {n:<22} as it was on {s.time.astimezone():%d %b %Y %H:%M}  ({storelib.size_text(s.size)})")
    print("What these apps hold now is replaced (and saved to the backup drive first).\n")
    if not assume_yes:
        if not sys.stdin.isatty():
            error("pass --yes to confirm when not running in a terminal")
            return 1
        if not _yes("Go ahead?", default=False, assume_yes=False):
            info("Cancelled: nothing changed")
            return 0
    NO_WG_START = True
    ensure_network()
    failed = [n for n, s in picks.items() if not restore_app(n, env, s)]
    release_shared_dbs(env)
    if failed:
        error(f"not restored: {', '.join(failed)}")
        return 1
    success(f"Restored {len(picks)} app(s)")
    return 0


# Root .env keys that describe this machine, not the server: never taken from a backup.
MACHINE_KEYS = (*PATH_KEYS, "BACKUP_STORE", "BACKUP_STORE_PASSWORD", "RUNTIME", "DOCKER_SOCKET", "DOCKER_BACKEND",
                "HOMESERVER_SUBNET")


def backups_restore_server(argv: list[str]) -> int:
    """The server's own settings from the backup drive, for a new machine: domain, users, access and the chosen apps
    (stack.toml). This machine's folders and runtime stay. Files that already exist here are kept, except .env,
    where the values are merged and the old file is kept as .env.pre-restore-<ts>."""
    if not _need_store():
        return 1
    snap = storelib.newest(store_snapshots() or [], storelib.HOST_APP)
    meta = _meta_files(snap.id, storelib.HOST_APP) if snap else None
    if meta is None:
        warn("the backup drive has no server settings: keeping this machine's")
        return 0
    here = load_env_file(BASE_DIR / ".env")
    files = [(name.removeprefix("config/"), data) for name, data in sorted(meta.items()) if name.startswith("config/")]
    root = next((data for name, data in files if name == ".env"), None)
    with tempfile.TemporaryDirectory(prefix=".backup-drive-", dir=BACKUP_ROOT) as tmp:
        others = Path(tmp) / "others.tar.gz"
        rest = [(n, d) for n, d in files if n != ".env"]
        if rest and not (_write_tar(rest, others) and restore_config_archive(others, overwrite=False, hint=False)):
            return 1
        if root is not None:
            text = storelib.set_env_values(root.decode("utf-8"), {k: here.get(k, "") for k in MACHINE_KEYS if k in here})
            merged = Path(tmp) / "env.tar.gz"
            if not (_write_tar([(".env", text.encode("utf-8"))], merged) and restore_config_archive(merged, overwrite=True)):
                return 1
            set_root_env({k: here[k] for k in MACHINE_KEYS if here.get(k)})  # a key the old file didn't have yet
            merged_env = load_env_file(BASE_DIR / ".env")  # the old server's ACCESS with this machine's runtime
            set_root_env(runtime_env(merged_env.get("RUNTIME") or "docker", merged_env, merged_env))
    success("server settings restored")
    return 0


def backups_check(argv: list[str]) -> int:
    """Read the copies back. 5% of the data, a different random part each time; --full reads all of it."""
    if not _need_store():
        return 1
    full = "--full" in argv
    info("Reading every saved byte back (this takes as long as the drive needs)..." if full else
         "Checking the backup drive and reading a random 5% of it back...")
    rc, _, err = store_run(["check", "--read-data" if full else "--read-data-subset=5%"])
    if rc != 0:
        store_error("the backup drive has a problem", rc, err)
        error("make a new backup on another drive before you trust this one")
        return 1
    success("No errors found" + ("" if full else " (everything: homeserver.py backups check --full)"))
    return 0


def backups_password(argv: list[str]) -> int:
    if not BACKUP_STORE_PASSWORD:
        error("no backup password set: run 'homeserver.py backups setup'")
        return 1
    print(f"\n  Backup password:  {BOLD}{BACKUP_STORE_PASSWORD}{RESET}\n")
    print("  Write it on paper and keep it away from this computer. Without it nobody can open the backups,\n"
          "  and if it is only in Vaultwarden you can't get at it after a reset.\n")
    return 0


STORE_README = """This folder holds the backups of a homeserver (https://restic.net, encrypted).

To bring everything back on a new computer:
  1. Install Docker, download the homeserver project and open a terminal in its folder.
  2. Run:  make setup
     Answer yes to "Bring back apps from a backup drive?" and choose this folder.
  3. Type the backup password you wrote on paper. It is not stored here.

Without the homeserver project, restic alone opens it too:
  restic -r <this folder>/restic snapshots
  restic -r <this folder>/restic restore latest --tag app:immich --target <an empty folder>

Don't change or delete files in the "restic" folder by hand.
"""


def store_folder_problem(folder: Path) -> str | None:
    if not folder.is_absolute():
        return "use a full path (starting with / or ~)"
    parent = folder if folder.exists() else folder.parent
    if not parent.is_dir() or not os.access(parent, os.W_OK):
        return f"{parent} doesn't exist or can't be written to"
    return None


def on_data_disk(folder: Path) -> bool:
    parent = folder if folder.exists() else folder.parent
    return bool(DATA_DIR and DATA_DIR.exists() and os.stat(parent).st_dev == os.stat(DATA_DIR).st_dev)


def choose_store_folder() -> Path | None:
    """Ask for the drive. A folder on another disk than the data: the same disk is refused unless insisted on."""
    mounts = Path("/proc/mounts")
    drives = storelib.external_drives(mounts.read_text(encoding="utf-8")) if mounts.is_file() else []
    print(f"\n{BOLD}Where should the backups go?{RESET} A USB drive or another disk is best.")
    for i, d in enumerate(drives, 1):
        print(f"  ({i}) {d}  ({storelib.size_text(shutil.disk_usage(d).free)} free)")
    while True:
        reply = _ask("Pick a number, or type a folder" if drives else "Folder")
        if not reply:
            return None
        pick = _pick_numbers(reply, len(drives)) if reply.isdigit() else []
        folder = Path(drives[pick[0] - 1]) / "homeserver-backups" if pick else Path(os.path.expanduser(reply))
        if problem := store_folder_problem(folder):
            warn(problem)
            continue
        if on_data_disk(folder):
            warn("that is the same disk as your data: if it breaks or is erased, the backups go with it")
            if not _yes("Use it anyway?", default=False, assume_yes=False):
                continue
        return folder


def _use_store(folder: Path, password: str) -> None:
    global BACKUP_STORE, BACKUP_STORE_PASSWORD
    BACKUP_STORE, BACKUP_STORE_PASSWORD = folder, password


def open_store(folder: Path, password: str) -> bool:
    """Use the backups already in `folder`; False (and why, printed) when the password doesn't open them."""
    _use_store(folder, password)
    rc, _, err = store_run(["cat", "config", "--no-lock"]) if password else (12, b"", "")
    if rc != 0:
        store_error("couldn't open it", rc, err)
    return rc == 0


def create_store(folder: Path, password: str) -> bool:
    (folder / "restic").mkdir(parents=True, exist_ok=True)
    _use_store(folder, password)
    rc, _, err = store_run(["init"])
    if rc != 0:
        store_error("couldn't set up the drive", rc, err)
        return False
    (folder / "READ-ME-FIRST.txt").write_text(STORE_README, encoding="utf-8")
    return True


def remember_store() -> None:
    set_root_env({"BACKUP_STORE": str(BACKUP_STORE), "BACKUP_STORE_PASSWORD": BACKUP_STORE_PASSWORD})
    success(f"Backup drive ready: {BACKUP_STORE}")


def backups_setup(argv: list[str]) -> int:
    """`backups setup [--folder <path>]`: pick the drive, make (or enter) the password, save it in the root .env."""
    import getpass
    if not sys.stdin.isatty():
        error("backups setup asks questions: run it in a terminal")
        return 1
    folder = Path(os.path.expanduser(argv[argv.index("--folder") + 1])) if "--folder" in argv[:-1] else choose_store_folder()
    if folder is None:
        info("Cancelled: nothing changed")
        return 1
    if (folder / "restic" / "config").is_file():
        info(f"Found existing backups in {folder}")
        for _ in range(3):
            if open_store(folder, getpass.getpass("Backup password (not shown): ").strip()):
                break
        else:
            return 1
    else:
        password = storelib.new_password()
        print(f"\n  Your backup password:  {BOLD}{password}{RESET}\n")
        print("  Write it on paper now. Without it nobody can open the backups, you included.")
        while _ask("To check your note, type the last group of four") != password[-4:]:
            warn("that doesn't match: look at the password above")
        if not create_store(folder, password):
            return 1
    remember_store()
    info("Every night by itself: make host-nightly-backup    Now: make backups-save")
    return 0


def backups_nightly(argv: list[str]) -> int:
    """What the 03:00 timer runs. To the backup drive when it is there; otherwise the local snapshots, and an error
    (the timer alerts on it) once the drive has been away too long."""
    if BACKUP_STORE is not None and store_problem() is None:
        return backups_save(["all", *argv])
    rc = subprocess.run([sys.executable, str(Path(__file__).resolve()), HOMESERVER_ENV_DEFAULT, "backup", "running",
                         "--no-wg"]).returncode
    if BACKUP_STORE is None:
        return rc
    marker = BACKUP_ROOT / LAST_STORE_RUN
    last = datetime.fromtimestamp(marker.stat().st_mtime, UTC) if marker.is_file() else None
    if last and datetime.now(UTC) - last <= storelib.STALE_AFTER:
        warn(f"{store_problem()} (last full backup: {storelib.age_text(last, datetime.now(UTC))})")
        return rc
    error(f"{store_problem()}. Last full backup: {storelib.age_text(last, datetime.now(UTC)) if last else 'never'}")
    return 1


def do_backups(argv: list[str]) -> int:
    commands = {"status": backups_status, "setup": backups_setup, "save": backups_save, "restore": backups_restore, "restore-server": backups_restore_server,
                "list": backups_list, "check": backups_check, "password": backups_password, "nightly": backups_nightly}
    name = argv[0] if argv else "status"
    if name not in commands:
        error(f"backups: no '{name}'. Use one of: {', '.join(commands)}")
        return 1
    try:
        return commands[name](argv[1:])
    except stacklib.StackError as exc:  # an unknown option
        error(str(exc))
        return 1


def show_stack_status(running: set[str]) -> None:
    """status: your stack first (when there is one), then anything running outside it."""
    try:
        stk = saved_stack()
    except stacklib.StackError as exc:
        warn(f"stack.toml: {exc}")
        return
    if stk is None:
        return
    plan = stack_plan(stk, load_catalog())
    base = stack_base(stk)
    print(f"  {BOLD}YOUR STACK (stack.toml · 'homeserver.py why <app>' says why each one is there):{RESET}")
    held = held_hosts()
    for s in [*base, *plan.order]:
        marker = f"{GREEN}●{RESET}" if s in running else "○"
        why = "base" if s in base else "in your stack" if plan.reason[s] == "chosen" else plan.reason[s]
        hold = "  (held: no admin account yet)" if f"{s}.{DOMAIN}" in held else ""
        print(f"    {marker} {s:<20} {why}{hold}")
    extra = sorted(running - set(base) - set(plan.order))
    if extra:
        print(f"  {BOLD}Running, not in your stack:{RESET} {' '.join(extra)}")
    print()


def main() -> int:
    global NO_WG_START, WG_ASSUME_YES
    argv = sys.argv[1:]
    RUN_FAILED.clear()
    _CONFIG_RESULTS.clear()

    # Standalone verb, not part of the <env> <action> <target> pattern below —
    # disk reclaim isn't env/service-scoped, it's a whole-Docker-host operation.
    if argv and argv[0] == "gc":
        return do_gc(assume_yes="--yes" in argv or "-y" in argv)

    # Same reasoning — a volume either exists on this host or it doesn't,
    # dev/prod doesn't change that.
    if argv and argv[0] == "orphaned-volumes":
        target = next((a for a in argv[1:] if not a.startswith("-")), "all")
        return do_orphaned_volumes(target, assume_yes="--yes" in argv or "-y" in argv)

    # Same reasoning — which containers are running doesn't depend on
    # dev/prod (only the port bindings do), so this needs no env argument.
    if argv and argv[0] in ("status", "ps"):
        return do_status()

    if argv and argv[0] == "list":
        which = argv[1] if len(argv) > 1 else ""
        if which not in ("up", "down"):
            error("usage: homeserver.py list up|down")
            return 1
        return do_list(which)

    # Same reasoning again — each affected container's own compose labels
    # say which env it was started under (see do_fix_network), so this
    # doesn't need one passed in either.
    # Not env-scoped either: it packs the whole repo + service_data.
    if argv and argv[0] == "archive":
        if len(argv) < 2:
            error("usage: homeserver.py archive <destination-folder>")
            return 1
        if not paths_ready():
            return 1
        return do_archive(argv[1])

    if argv and argv[0] == "backups":
        return do_backups(argv[1:]) if paths_ready() else 1

    if argv == ["local-hosts"]:
        print(local_hosts_line())
        return 0
    if argv and argv[0] == "paths":
        return do_paths(argv[1:])

    if argv and argv[0] == "fix-network":
        return do_fix_network(assume_yes="--yes" in argv or "-y" in argv)

    if argv and argv[0] == "restore-host-config":
        snap_arg = argv[argv.index("--snapshot") + 1] if "--snapshot" in argv[:-1] else None
        from_arg = argv[argv.index("--from") + 1] if "--from" in argv[:-1] else None
        return do_restore_host_config(snapshot=snap_arg, overwrite="--with-config" in argv, from_dir=from_arg)

    stack_commands = {"plan": do_plan, "why": do_why, "start": do_start, "stop": do_stop, "add": do_add,
                      "remove": do_remove, "setup": do_setup, "env": do_env}
    if argv and argv[0] in stack_commands:
        if argv[0] in ("start", "stop", "add", "remove") and not paths_ready():
            return 1
        try:
            return stack_commands[argv[0]](argv[1:])
        except stacklib.StackError as exc:
            error(str(exc))
            return 1

    if argv and argv[0] == "check-config":
        rest_args = argv[1:]
        check_env = HOMESERVER_ENV_DEFAULT
        if "--env" in rest_args:
            i = rest_args.index("--env")
            check_env = rest_args[i + 1] if i + 1 < len(rest_args) else ""
            del rest_args[i:i + 2]
        if check_env not in ("dev", "prod"):
            error("usage: homeserver.py check-config [--env dev|prod] [service ...]")
            return 1
        if not paths_ready():
            return 1
        return do_check_config(rest_args, check_env)

    if len(argv) < 3:
        show_help()
        return 1

    env = argv[0]
    action = argv[1]
    rest = argv[2:]

    if env in ("help", "--help", "-h"):
        show_help()
        return 0
    if env in ("dev", "prod") and not paths_ready():
        return 1
    if env not in ("dev", "prod"):
        error(f"Unknown env '{env}' — use dev or prod")
        show_help()
        return 1

    if action not in (
        "up", "-u", "down", "-d", "restart", "-r", "logs", "update",
        "backup", "restore", "snapshots", "dump", "migrate", "precreate", "reset",
    ):
        error(
            "Unknown action "
            f"'{action}' — use up, down, restart, logs, update, backup, restore, snapshots, dump, migrate, precreate, or reset"
        )
        show_help()
        return 1

    services_to_run: list[str] = []
    profile: str | None = None
    no_backup = False
    no_ml = False
    fresh = False
    update_flag = False
    assume_yes = False
    used_group_or_bundle = False
    snapshot: str | None = None
    image_flag: str | None = None
    with_config = False
    run_all = run_core = run_monitoring = run_daily = run_browser = run_office = run_automation_ai = run_extra = run_min = run_running = False

    i = 0
    while i < len(rest):
        tok = rest[i]
        if tok == "--profile":
            i += 1
            if i >= len(rest):
                error("--profile requires a name (e.g. --profile runner)")
                return 1
            profile = rest[i]
        elif tok == "--no-backup":
            no_backup = True
        elif tok == "--no-ml":
            no_ml = True
        elif tok == "--no-wg":
            NO_WG_START = True
        elif tok == "--fresh":
            fresh = True
        elif tok == "--update":
            update_flag = True
        elif tok in ("--yes", "-y"):
            assume_yes = True
            WG_ASSUME_YES = True
        elif tok == "--snapshot":
            i += 1
            if i >= len(rest):
                error("--snapshot requires a timestamp (e.g. --snapshot 20260710-160628)")
                return 1
            snapshot = rest[i]
        elif tok == "--with-config":
            with_config = True
        elif tok == "--image":
            i += 1
            if i >= len(rest):
                error("--image requires a tag or repo:tag (e.g. --image postgres:18.4-alpine)")
                return 1
            image_flag = rest[i]
        elif tok == "all":
            run_all = True
        elif tok == "core":
            run_core = True
        elif tok == "monitoring":
            run_monitoring = True
        elif tok == "daily":
            run_daily = True
        elif tok == "browser":
            # Tier keyword — checked before the bare-bundle branch below, so
            # 'browser' means the whole browser tier (same members as the
            # Browser Hub bundle) with normal tier semantics.
            run_browser = True
        elif tok == "office":
            run_office = True
        elif tok == "automation-ai":
            run_automation_ai = True
        elif tok == "extra":
            run_extra = True
        elif tok == "min":
            run_min = True
        elif tok == "running":
            run_running = True
        elif tok.startswith("group:"):
            group_name = tok[len("group:"):]
            if group_name not in SERVICE_GROUPS:
                error(f"Unknown group '{group_name}' — valid groups: {', '.join(sorted(SERVICE_GROUPS))}")
                return 1
            services_to_run.extend(SERVICE_GROUPS[group_name])
            used_group_or_bundle = True
            # Only splice in a bundle's "requires" (e.g. nginx-plain for
            # 'browser') on actions that bring things up — never on
            # down/restart/update/backup/restore/dump, which must only ever
            # touch the bundle's own members. See BUNDLE_REQUIRES above.
            if group_name in BUNDLE_REQUIRES and action in ("up", "-u", "precreate"):
                services_to_run.extend(BUNDLE_REQUIRES[group_name])
        elif tok in BUNDLE_MEMBERS:
            # Bare bundle name (e.g. 'browser', not 'group:browser') — see
            # the BUNDLE_MEMBERS/BUNDLE_REQUIRES derivation above for why
            # this expands instead of targeting a single (nonexistent)
            # service directory.
            services_to_run.extend(BUNDLE_MEMBERS[tok])
            used_group_or_bundle = True
            if tok in BUNDLE_REQUIRES and action in ("up", "-u", "precreate"):
                services_to_run.extend(BUNDLE_REQUIRES[tok])
        else:
            if is_valid_service(tok):
                services_to_run.append(tok)
            else:
                error(f"Unknown service '{tok}'")
                show_help()
                return 1
        i += 1

    # A group can overlap with another group or an explicitly named service
    # (e.g. 'up group:notes group:productivity') — dedupe while preserving
    # first-seen order so nothing runs twice.
    services_to_run = list(dict.fromkeys(services_to_run))

    if not (run_all or run_core or run_monitoring or run_daily or run_browser or run_office or run_automation_ai or run_extra or run_min or run_running) and not services_to_run:
        error("No services specified")
        show_help()
        return 1

    if no_ml:
        if action not in ("up", "-u") or services_to_run != ["immich"] or run_all or run_core or run_monitoring or run_daily or run_browser or run_office or run_automation_ai or run_extra or run_min or run_running:
            error("--no-ml is only valid with 'up immich' on its own (excludes immich-ml)")
            return 1

    if with_config and action != "restore":
        error("--with-config is only valid with the restore action (restore-host-config takes it too)")
        return 1

    if fresh and action not in ("up", "-u"):
        error("--fresh is only valid with the up action")
        return 1

    if update_flag and action != "precreate":
        error("--update is only valid with the precreate action")
        return 1

    if action == "migrate" and (run_all or run_core or run_monitoring or run_daily or run_browser or run_office or run_automation_ai or run_extra or run_min or run_running):
        error("migrate only works against explicitly named services, e.g. 'dev migrate forgejo' — no tier-wide migration")
        return 1

    if image_flag and action != "migrate":
        error("--image is only valid with the migrate action")
        return 1
    if image_flag and len(services_to_run) != 1:
        error("--image is only valid when migrating exactly one service")
        return 1

    if action in ("up", "-u"):
        ensure_network()
        exclude = ["immich-machine-learning"] if no_ml else None
        if run_all:
            services = SERVICES_MIN + SERVICES_CORE + SERVICES_MONITORING + SERVICES_DAILY + SERVICES_BROWSER + SERVICES_OFFICE + SERVICES_AUTOMATION_AI + SERVICES_EXTRA + services_to_run
            header(f"Starting all services (min + core + monitoring + daily + browser + office + automation-ai + extra) in {env} mode...")
            if not confirm_expansion(services, assume_yes):
                return 1
            run_list(do_up, services, env, profile, "All services", fresh=fresh)
        elif run_core:
            running = set(get_running_services())
            missing = [s for s in SERVICES_MIN if s not in running]
            if missing:
                header(f"Starting core services in {env} mode (bootstrapping missing min tier: {', '.join(missing)})...")
            else:
                header(f"Starting core services in {env} mode (min already running, left untouched)...")
            services = missing + SERVICES_CORE + services_to_run
            if not confirm_expansion(services, assume_yes):
                return 1
            run_list(do_up, services, env, profile, "Core services", fresh=fresh)
        elif run_monitoring:
            running = set(get_running_services())
            missing = [s for s in SERVICES_MIN + SERVICES_CORE if s not in running]
            if missing:
                header(f"Starting monitoring services in {env} mode (bootstrapping missing min/core: {', '.join(missing)})...")
            else:
                header(f"Starting monitoring services in {env} mode (min/core already running, left untouched)...")
            services = missing + SERVICES_MONITORING + services_to_run
            if not confirm_expansion(services, assume_yes):
                return 1
            run_list(do_up, services, env, profile, "Monitoring services", fresh=fresh)
        elif run_daily:
            running = set(get_running_services())
            missing = [s for s in SERVICES_MIN + SERVICES_CORE + SERVICES_MONITORING if s not in running]
            if missing:
                header(f"Starting daily services in {env} mode (bootstrapping missing min/core/monitoring: {', '.join(missing)})...")
            else:
                header(f"Starting daily services in {env} mode (min/core/monitoring already running, left untouched)...")
            services = missing + SERVICES_DAILY + services_to_run
            if not confirm_expansion(services, assume_yes):
                return 1
            run_list(do_up, services, env, profile, "Daily services", fresh=fresh)
        elif run_browser:
            running = set(get_running_services())
            missing = [s for s in SERVICES_MIN + SERVICES_CORE + SERVICES_MONITORING + SERVICES_DAILY if s not in running]
            if missing:
                header(f"Starting browser services in {env} mode (bootstrapping missing min/core/monitoring/daily: {', '.join(missing)})...")
            else:
                header(f"Starting browser services in {env} mode (min/core/monitoring/daily already running, left untouched)...")
            services = missing + SERVICES_BROWSER + services_to_run
            if not confirm_expansion(services, assume_yes):
                return 1
            run_list(do_up, services, env, profile, "Browser services", fresh=fresh)
        elif run_office:
            running = set(get_running_services())
            missing = [s for s in SERVICES_MIN + SERVICES_CORE + SERVICES_MONITORING + SERVICES_DAILY + SERVICES_BROWSER if s not in running]
            if missing:
                header(f"Starting office services in {env} mode (bootstrapping missing min/core/monitoring/daily/browser: {', '.join(missing)})...")
            else:
                header(f"Starting office services in {env} mode (min/core/monitoring/daily/browser already running, left untouched)...")
            services = missing + SERVICES_OFFICE + services_to_run
            if not confirm_expansion(services, assume_yes):
                return 1
            run_list(do_up, services, env, profile, "Office services", fresh=fresh)
        elif run_automation_ai:
            running = set(get_running_services())
            missing = [s for s in SERVICES_MIN + SERVICES_CORE + SERVICES_MONITORING + SERVICES_DAILY + SERVICES_BROWSER + SERVICES_OFFICE if s not in running]
            if missing:
                header(f"Starting automation-ai services in {env} mode (bootstrapping missing min/core/monitoring/daily/browser/office: {', '.join(missing)})...")
            else:
                header(f"Starting automation-ai services in {env} mode (min/core/monitoring/daily/browser/office already running, left untouched)...")
            services = missing + SERVICES_AUTOMATION_AI + services_to_run
            if not confirm_expansion(services, assume_yes):
                return 1
            run_list(do_up, services, env, profile, "Automation-AI services", fresh=fresh)
        elif run_extra:
            running = set(get_running_services())
            missing = [s for s in SERVICES_MIN + SERVICES_CORE + SERVICES_MONITORING + SERVICES_DAILY + SERVICES_BROWSER + SERVICES_OFFICE + SERVICES_AUTOMATION_AI if s not in running]
            if missing:
                header(f"Starting extra services in {env} mode (bootstrapping missing min/core/monitoring/daily/browser/office/automation-ai: {', '.join(missing)})...")
            else:
                header(f"Starting extra services in {env} mode (min/core/monitoring/daily/browser/office/automation-ai already running, left untouched)...")
            services = missing + SERVICES_AUTOMATION_AI + SERVICES_EXTRA + services_to_run
            if not confirm_expansion(services, assume_yes):
                return 1
            run_list(do_up, services, env, profile, "Extra services", fresh=fresh)
        elif run_min:
            services = SERVICES_MIN + services_to_run
            header(f"Starting min services in {env} mode...")
            if not confirm_expansion(services, assume_yes):
                return 1
            run_list(do_up, services, env, profile, "Min services", fresh=fresh)
        else:
            header(f"Starting services in {env} mode...")
            if used_group_or_bundle and not confirm_expansion(services_to_run, assume_yes):
                return 1
            run_list(do_up, services_to_run, env, profile, "Services", exclude=exclude, fresh=fresh)

    elif action == "precreate":
        ensure_network()
        if run_all:
            services = SERVICES_MIN + SERVICES_CORE + SERVICES_MONITORING + SERVICES_DAILY + SERVICES_BROWSER + SERVICES_OFFICE + SERVICES_AUTOMATION_AI + SERVICES_EXTRA + services_to_run
            header(f"Pre-creating all services (min + core + monitoring + daily + browser + office + automation-ai + extra) in {env} mode...")
            if not confirm_expansion(services, assume_yes):
                return 1
            run_list(do_precreate, services, env, profile, "All services", update=update_flag)
        elif run_core:
            services = SERVICES_MIN + SERVICES_CORE + services_to_run
            header(f"Pre-creating core services (min + core) in {env} mode...")
            if not confirm_expansion(services, assume_yes):
                return 1
            run_list(do_precreate, services, env, profile, "Core services", update=update_flag)
        elif run_monitoring:
            services = SERVICES_MIN + SERVICES_CORE + SERVICES_MONITORING + services_to_run
            header(f"Pre-creating monitoring services (min + core + monitoring) in {env} mode...")
            if not confirm_expansion(services, assume_yes):
                return 1
            run_list(do_precreate, services, env, profile, "Monitoring services", update=update_flag)
        elif run_daily:
            services = SERVICES_MIN + SERVICES_CORE + SERVICES_MONITORING + SERVICES_DAILY + services_to_run
            header(f"Pre-creating daily services (min + core + monitoring + daily) in {env} mode...")
            if not confirm_expansion(services, assume_yes):
                return 1
            run_list(do_precreate, services, env, profile, "Daily services", update=update_flag)
        elif run_browser:
            services = SERVICES_MIN + SERVICES_CORE + SERVICES_MONITORING + SERVICES_DAILY + SERVICES_BROWSER + services_to_run
            header(f"Pre-creating browser services (min + core + monitoring + daily + browser) in {env} mode...")
            if not confirm_expansion(services, assume_yes):
                return 1
            run_list(do_precreate, services, env, profile, "Browser services", update=update_flag)
        elif run_office:
            services = SERVICES_MIN + SERVICES_CORE + SERVICES_MONITORING + SERVICES_DAILY + SERVICES_BROWSER + SERVICES_OFFICE + services_to_run
            header(f"Pre-creating office services (min + core + monitoring + daily + browser + office) in {env} mode...")
            if not confirm_expansion(services, assume_yes):
                return 1
            run_list(do_precreate, services, env, profile, "Office services", update=update_flag)
        elif run_automation_ai:
            services = SERVICES_MIN + SERVICES_CORE + SERVICES_MONITORING + SERVICES_DAILY + SERVICES_BROWSER + SERVICES_OFFICE + SERVICES_AUTOMATION_AI + services_to_run
            header(f"Pre-creating automation-ai services (min + core + monitoring + daily + browser + office + automation-ai) in {env} mode...")
            if not confirm_expansion(services, assume_yes):
                return 1
            run_list(do_precreate, services, env, profile, "Automation-AI services", update=update_flag)
        elif run_extra:
            services = SERVICES_MIN + SERVICES_CORE + SERVICES_MONITORING + SERVICES_DAILY + SERVICES_BROWSER + SERVICES_OFFICE + SERVICES_AUTOMATION_AI + SERVICES_EXTRA + services_to_run
            header(f"Pre-creating extra services (min + core + monitoring + daily + browser + office + automation-ai + extra) in {env} mode...")
            if not confirm_expansion(services, assume_yes):
                return 1
            run_list(do_precreate, services, env, profile, "Extra services", update=update_flag)
        elif run_min:
            services = SERVICES_MIN + services_to_run
            header(f"Pre-creating min services in {env} mode...")
            if not confirm_expansion(services, assume_yes):
                return 1
            run_list(do_precreate, services, env, profile, "Min services", update=update_flag)
        else:
            header(f"Pre-creating services in {env} mode...")
            if used_group_or_bundle and not confirm_expansion(services_to_run, assume_yes):
                return 1
            run_list(do_precreate, services_to_run, env, profile, "Services", update=update_flag)

    elif action in ("down", "-d"):
        if run_all:
            header("Stopping all services and profile containers (reverse order)...")
            # MANUAL services are never auto-started, but 'down all' is the
            # one command that stops everything, so include the ones actually
            # running (not stopped ones, which would only churn snapshots).
            running_manual = [s for s in SERVICES_MANUAL if s in get_running_services()]
            lst = list(reversed(SERVICES_MIN + SERVICES_CORE + SERVICES_MONITORING + SERVICES_DAILY + SERVICES_BROWSER + SERVICES_OFFICE + SERVICES_AUTOMATION_AI + SERVICES_EXTRA + running_manual + services_to_run))
        elif run_core:
            header("Stopping core services (reverse order) — min stays running...")
            lst = list(reversed(SERVICES_CORE + services_to_run))
        elif run_monitoring:
            header("Stopping monitoring services (reverse order) — min/core stay running...")
            lst = list(reversed(SERVICES_MONITORING + services_to_run))
        elif run_daily:
            header("Stopping daily services (reverse order) — min/core stay running...")
            lst = list(reversed(SERVICES_DAILY + services_to_run))
        elif run_browser:
            header("Stopping browser services (reverse order) — min/core/monitoring/daily stay running...")
            lst = list(reversed(SERVICES_BROWSER + services_to_run))
        elif run_office:
            header("Stopping office services (reverse order) — min/core/monitoring/daily/browser stay running...")
            lst = list(reversed(SERVICES_OFFICE + services_to_run))
        elif run_automation_ai:
            header("Stopping automation-ai services (reverse order) — min/core/monitoring/daily/browser/office stay running...")
            lst = list(reversed(SERVICES_AUTOMATION_AI + services_to_run))
        elif run_extra:
            header("Stopping extra services (reverse order) — min/core/monitoring/daily/browser/office/automation-ai stay running...")
            lst = list(reversed(SERVICES_EXTRA + services_to_run))
        elif run_min:
            header("Stopping min services (reverse order)...")
            lst = list(reversed(SERVICES_MIN + services_to_run))
        else:
            header("Stopping services...")
            lst = services_to_run
        if (run_all or run_core or run_monitoring or run_daily or run_browser or run_office or run_automation_ai or run_extra or run_min or used_group_or_bundle) and not confirm_expansion(lst, assume_yes):
            return 1
        # A Compose profile is opt-in by default, so a plain `compose down`
        # misses profile-only containers that were previously started (for
        # example GitLab's CI runner). Always select every profile for any
        # down target: stopping a service must release all of its resources,
        # whether it was selected by name, group, tier, or `all`.
        down_profile = "*"
        for service in lst:
            if not do_down(service, env, down_profile, no_backup=no_backup):
                RUN_FAILED.append(service)
        # Reference count: stop a shared database server once no running
        # service uses it any more (see the Shared databases section).
        release_shared_dbs(env)
        print()
        success("Done")

    elif action in ("restart", "-r"):
        ensure_network()
        if run_all:
            services = SERVICES_MIN + SERVICES_CORE + SERVICES_MONITORING + SERVICES_DAILY + SERVICES_BROWSER + SERVICES_OFFICE + SERVICES_AUTOMATION_AI + SERVICES_EXTRA + services_to_run
            header(f"Restarting all services in {env} mode...")
            if not confirm_expansion(services, assume_yes):
                return 1
            run_list(do_restart, services, env, profile, "All services")
        elif run_core:
            services = SERVICES_MIN + SERVICES_CORE + services_to_run
            header(f"Restarting core services in {env} mode...")
            if not confirm_expansion(services, assume_yes):
                return 1
            run_list(do_restart, services, env, profile, "Core services")
        elif run_monitoring:
            services = SERVICES_MIN + SERVICES_CORE + SERVICES_MONITORING + services_to_run
            header(f"Restarting monitoring services in {env} mode...")
            if not confirm_expansion(services, assume_yes):
                return 1
            run_list(do_restart, services, env, profile, "Monitoring services")
        elif run_daily:
            services = SERVICES_MIN + SERVICES_CORE + SERVICES_MONITORING + SERVICES_DAILY + services_to_run
            header(f"Restarting daily services in {env} mode...")
            if not confirm_expansion(services, assume_yes):
                return 1
            run_list(do_restart, services, env, profile, "Daily services")
        elif run_browser:
            services = SERVICES_MIN + SERVICES_CORE + SERVICES_MONITORING + SERVICES_DAILY + SERVICES_BROWSER + services_to_run
            header(f"Restarting browser services in {env} mode...")
            if not confirm_expansion(services, assume_yes):
                return 1
            run_list(do_restart, services, env, profile, "Browser services")
        elif run_office:
            services = SERVICES_MIN + SERVICES_CORE + SERVICES_MONITORING + SERVICES_DAILY + SERVICES_BROWSER + SERVICES_OFFICE + services_to_run
            header(f"Restarting office services in {env} mode...")
            if not confirm_expansion(services, assume_yes):
                return 1
            run_list(do_restart, services, env, profile, "Office services")
        elif run_automation_ai:
            services = SERVICES_MIN + SERVICES_CORE + SERVICES_MONITORING + SERVICES_DAILY + SERVICES_BROWSER + SERVICES_OFFICE + SERVICES_AUTOMATION_AI + services_to_run
            header(f"Restarting automation-ai services in {env} mode...")
            if not confirm_expansion(services, assume_yes):
                return 1
            run_list(do_restart, services, env, profile, "Automation-AI services")
        elif run_extra:
            services = SERVICES_MIN + SERVICES_CORE + SERVICES_MONITORING + SERVICES_DAILY + SERVICES_BROWSER + SERVICES_OFFICE + SERVICES_AUTOMATION_AI + SERVICES_EXTRA + services_to_run
            header(f"Restarting extra services in {env} mode...")
            if not confirm_expansion(services, assume_yes):
                return 1
            run_list(do_restart, services, env, profile, "Extra services")
        elif run_min:
            services = SERVICES_MIN + services_to_run
            header(f"Restarting min services in {env} mode...")
            if not confirm_expansion(services, assume_yes):
                return 1
            run_list(do_restart, services, env, profile, "Min services")
        else:
            header(f"Restarting services in {env} mode...")
            if used_group_or_bundle and not confirm_expansion(services_to_run, assume_yes):
                return 1
            run_list(do_restart, services_to_run, env, profile, "Services")

    elif action == "logs":
        service = services_to_run[0] if services_to_run else (SERVICES_MIN[0] if run_all else None)
        if service:
            do_logs(service, env)

    elif action == "update":
        ensure_network()
        if run_all:
            services = SERVICES_MIN + SERVICES_CORE + SERVICES_MONITORING + SERVICES_DAILY + SERVICES_BROWSER + SERVICES_OFFICE + SERVICES_AUTOMATION_AI + SERVICES_EXTRA + services_to_run
            header(f"Updating all services (min + core + monitoring + daily + browser + office + automation-ai + extra) in {env} mode...")
            if not confirm_expansion(services, assume_yes):
                return 1
            run_list(do_update, services, env, profile, "All services")
        elif run_core:
            services = SERVICES_MIN + SERVICES_CORE + services_to_run
            header(f"Updating core services (min + core) in {env} mode...")
            if not confirm_expansion(services, assume_yes):
                return 1
            run_list(do_update, services, env, profile, "Core services")
        elif run_monitoring:
            services = SERVICES_MIN + SERVICES_CORE + SERVICES_MONITORING + services_to_run
            header(f"Updating monitoring services (min + core + monitoring) in {env} mode...")
            if not confirm_expansion(services, assume_yes):
                return 1
            run_list(do_update, services, env, profile, "Monitoring services")
        elif run_daily:
            services = SERVICES_MIN + SERVICES_CORE + SERVICES_MONITORING + SERVICES_DAILY + services_to_run
            header(f"Updating daily services (min + core + monitoring + daily) in {env} mode...")
            if not confirm_expansion(services, assume_yes):
                return 1
            run_list(do_update, services, env, profile, "Daily services")
        elif run_browser:
            services = SERVICES_MIN + SERVICES_CORE + SERVICES_MONITORING + SERVICES_DAILY + SERVICES_BROWSER + services_to_run
            header(f"Updating browser services (min + core + monitoring + daily + browser) in {env} mode...")
            if not confirm_expansion(services, assume_yes):
                return 1
            run_list(do_update, services, env, profile, "Browser services")
        elif run_office:
            services = SERVICES_MIN + SERVICES_CORE + SERVICES_MONITORING + SERVICES_DAILY + SERVICES_BROWSER + SERVICES_OFFICE + services_to_run
            header(f"Updating office services (min + core + monitoring + daily + browser + office) in {env} mode...")
            if not confirm_expansion(services, assume_yes):
                return 1
            run_list(do_update, services, env, profile, "Office services")
        elif run_automation_ai:
            services = SERVICES_MIN + SERVICES_CORE + SERVICES_MONITORING + SERVICES_DAILY + SERVICES_BROWSER + SERVICES_OFFICE + SERVICES_AUTOMATION_AI + services_to_run
            header(f"Updating automation-ai services (min + core + monitoring + daily + browser + office + automation-ai) in {env} mode...")
            if not confirm_expansion(services, assume_yes):
                return 1
            run_list(do_update, services, env, profile, "Automation-AI services")
        elif run_extra:
            services = SERVICES_MIN + SERVICES_CORE + SERVICES_MONITORING + SERVICES_DAILY + SERVICES_BROWSER + SERVICES_OFFICE + SERVICES_AUTOMATION_AI + SERVICES_EXTRA + services_to_run
            header(f"Updating extra services (min + core + monitoring + daily + browser + office + automation-ai + extra) in {env} mode...")
            if not confirm_expansion(services, assume_yes):
                return 1
            run_list(do_update, services, env, profile, "Extra services")
        elif run_min:
            services = SERVICES_MIN + services_to_run
            header(f"Updating min services in {env} mode...")
            if not confirm_expansion(services, assume_yes):
                return 1
            run_list(do_update, services, env, profile, "Min services")
        elif run_running:
            header(f"Updating running services in {env} mode...")
            lst = get_running_services()
            if not lst:
                warn("No running services detected")
                return 0
            info(f"Detected running services: {' '.join(lst)}")
            print()
            if not confirm_expansion(lst, assume_yes):
                return 1
            run_list(do_update, lst, env, profile, "Running services")
        else:
            header(f"Updating services in {env} mode...")
            if used_group_or_bundle and not confirm_expansion(services_to_run, assume_yes):
                return 1
            run_list(do_update, services_to_run, env, profile, "Services")

    elif action == "backup":
        if run_all:
            services = SERVICES_MIN + SERVICES_CORE + SERVICES_MONITORING + SERVICES_DAILY + SERVICES_BROWSER + SERVICES_OFFICE + SERVICES_AUTOMATION_AI + SERVICES_EXTRA + services_to_run
            header("Backing up all services (named volumes + service_data) to service_data/backup/...")
            if not confirm_expansion(services, assume_yes):
                return 1
            run_list(do_backup, services, env, profile, "All services")
        elif run_core:
            services = SERVICES_MIN + SERVICES_CORE + services_to_run
            header("Backing up core services...")
            if not confirm_expansion(services, assume_yes):
                return 1
            run_list(do_backup, services, env, profile, "Core services")
        elif run_monitoring:
            services = SERVICES_MIN + SERVICES_CORE + SERVICES_MONITORING + services_to_run
            header("Backing up monitoring services...")
            if not confirm_expansion(services, assume_yes):
                return 1
            run_list(do_backup, services, env, profile, "Monitoring services")
        elif run_daily:
            services = SERVICES_MIN + SERVICES_CORE + SERVICES_MONITORING + SERVICES_DAILY + services_to_run
            header("Backing up daily services...")
            if not confirm_expansion(services, assume_yes):
                return 1
            run_list(do_backup, services, env, profile, "Daily services")
        elif run_browser:
            services = SERVICES_MIN + SERVICES_CORE + SERVICES_MONITORING + SERVICES_DAILY + SERVICES_BROWSER + services_to_run
            header("Backing up browser services...")
            if not confirm_expansion(services, assume_yes):
                return 1
            run_list(do_backup, services, env, profile, "Browser services")
        elif run_office:
            services = SERVICES_MIN + SERVICES_CORE + SERVICES_MONITORING + SERVICES_DAILY + SERVICES_BROWSER + SERVICES_OFFICE + services_to_run
            header("Backing up office services...")
            if not confirm_expansion(services, assume_yes):
                return 1
            run_list(do_backup, services, env, profile, "Office services")
        elif run_automation_ai:
            services = SERVICES_MIN + SERVICES_CORE + SERVICES_MONITORING + SERVICES_DAILY + SERVICES_BROWSER + SERVICES_OFFICE + SERVICES_AUTOMATION_AI + services_to_run
            header("Backing up automation-ai services...")
            if not confirm_expansion(services, assume_yes):
                return 1
            run_list(do_backup, services, env, profile, "Automation-AI services")
        elif run_extra:
            services = SERVICES_MIN + SERVICES_CORE + SERVICES_MONITORING + SERVICES_DAILY + SERVICES_BROWSER + SERVICES_OFFICE + SERVICES_AUTOMATION_AI + SERVICES_EXTRA + services_to_run
            header("Backing up extra services...")
            if not confirm_expansion(services, assume_yes):
                return 1
            run_list(do_backup, services, env, profile, "Extra services")
        elif run_min:
            services = SERVICES_MIN + services_to_run
            header("Backing up min services...")
            if not confirm_expansion(services, assume_yes):
                return 1
            run_list(do_backup, services, env, profile, "Min services")
        elif run_running:
            header("Backing up running services...")
            lst = get_running_services() + services_to_run
            if not lst:
                error("backup running: no running services detected, nothing to back up")
                return 1
            info(f"Detected running services: {' '.join(lst)}")
            if not confirm_expansion(lst, assume_yes):
                return 1
            run_list(do_backup, lst, env, profile, "Running services")
        else:
            header("Backing up services...")
            if not services_to_run:
                # `backup running` once matched nothing here and reported success: a backup that did
                # nothing must never look like one that worked.
                error("backup: no service named and no tier or target given, nothing to back up")
                return 1
            if used_group_or_bundle and not confirm_expansion(services_to_run, assume_yes):
                return 1
            run_list(do_backup, services_to_run, env, profile, "Services")
        # The root .env (and other config outside services/) belongs to no service: snapshot it on every backup run
        # (the nightly timer included). An unchanged copy writes nothing.
        if not backup_host_config():
            RUN_FAILED.append(HOST_SNAPSHOT)
        # Backing up a stopped app starts its shared server to dump its
        # database; stop it again if nothing running needs it.
        release_shared_dbs(env)

    elif action == "restore":
        ensure_network()
        if snapshot and (run_all or run_core or run_monitoring or run_daily or run_browser or run_office or run_automation_ai or run_extra or run_min):
            error("--snapshot only works when restoring a single named service")
            return 1
        if run_all:
            services = SERVICES_MIN + SERVICES_CORE + SERVICES_MONITORING + SERVICES_DAILY + SERVICES_BROWSER + SERVICES_OFFICE + SERVICES_AUTOMATION_AI + SERVICES_EXTRA + services_to_run
            header("Restoring all services from service_data/backup/...")
            if not confirm_expansion(services, assume_yes):
                return 1
            run_list(do_restore, services, env, profile, "All services", with_config=with_config)
        elif run_core:
            services = SERVICES_MIN + SERVICES_CORE + services_to_run
            header("Restoring core services...")
            if not confirm_expansion(services, assume_yes):
                return 1
            run_list(do_restore, services, env, profile, "Core services", with_config=with_config)
        elif run_monitoring:
            services = SERVICES_MIN + SERVICES_CORE + SERVICES_MONITORING + services_to_run
            header("Restoring monitoring services...")
            if not confirm_expansion(services, assume_yes):
                return 1
            run_list(do_restore, services, env, profile, "Monitoring services", with_config=with_config)
        elif run_daily:
            services = SERVICES_MIN + SERVICES_CORE + SERVICES_MONITORING + SERVICES_DAILY + services_to_run
            header("Restoring daily services...")
            if not confirm_expansion(services, assume_yes):
                return 1
            run_list(do_restore, services, env, profile, "Daily services", with_config=with_config)
        elif run_browser:
            services = SERVICES_MIN + SERVICES_CORE + SERVICES_MONITORING + SERVICES_DAILY + SERVICES_BROWSER + services_to_run
            header("Restoring browser services...")
            if not confirm_expansion(services, assume_yes):
                return 1
            run_list(do_restore, services, env, profile, "Browser services", with_config=with_config)
        elif run_office:
            services = SERVICES_MIN + SERVICES_CORE + SERVICES_MONITORING + SERVICES_DAILY + SERVICES_BROWSER + SERVICES_OFFICE + services_to_run
            header("Restoring office services...")
            if not confirm_expansion(services, assume_yes):
                return 1
            run_list(do_restore, services, env, profile, "Office services", with_config=with_config)
        elif run_automation_ai:
            services = SERVICES_MIN + SERVICES_CORE + SERVICES_MONITORING + SERVICES_DAILY + SERVICES_BROWSER + SERVICES_OFFICE + SERVICES_AUTOMATION_AI + services_to_run
            header("Restoring automation-ai services...")
            if not confirm_expansion(services, assume_yes):
                return 1
            run_list(do_restore, services, env, profile, "Automation-AI services", with_config=with_config)
        elif run_extra:
            services = SERVICES_MIN + SERVICES_CORE + SERVICES_MONITORING + SERVICES_DAILY + SERVICES_BROWSER + SERVICES_OFFICE + SERVICES_AUTOMATION_AI + SERVICES_EXTRA + services_to_run
            header("Restoring extra services...")
            if not confirm_expansion(services, assume_yes):
                return 1
            run_list(do_restore, services, env, profile, "Extra services", with_config=with_config)
        elif run_min:
            services = SERVICES_MIN + services_to_run
            header("Restoring min services...")
            if not confirm_expansion(services, assume_yes):
                return 1
            run_list(do_restore, services, env, profile, "Min services", with_config=with_config)
        else:
            header("Restoring services...")
            if used_group_or_bundle and not confirm_expansion(services_to_run, assume_yes):
                return 1
            run_list(do_restore, services_to_run, env, profile, "Services", snapshot=snapshot, with_config=with_config)
        release_shared_dbs(env)

    elif action == "reset":
        # Same target semantics as 'down': a tier keyword means just that
        # tier (never cascades into lower tiers). Order is startup order,
        # since each service comes back up as part of its own reset.
        if run_running:
            error("reset takes services, tiers or groups — not 'running'")
            return 1
        if run_all:
            lst = SERVICES_MIN + SERVICES_CORE + SERVICES_MONITORING + SERVICES_DAILY + SERVICES_BROWSER + SERVICES_OFFICE + SERVICES_AUTOMATION_AI + SERVICES_EXTRA + [s for s in SERVICES_MANUAL if s in get_running_services()] + services_to_run
        elif run_core:
            lst = SERVICES_CORE + services_to_run
        elif run_monitoring:
            lst = SERVICES_MONITORING + services_to_run
        elif run_daily:
            lst = SERVICES_DAILY + services_to_run
        elif run_browser:
            lst = SERVICES_BROWSER + services_to_run
        elif run_office:
            lst = SERVICES_OFFICE + services_to_run
        elif run_automation_ai:
            lst = SERVICES_AUTOMATION_AI + services_to_run
        elif run_extra:
            lst = SERVICES_EXTRA + services_to_run
        elif run_min:
            lst = SERVICES_MIN + services_to_run
        else:
            lst = services_to_run
        header(f"Reset = snapshot, wipe, start blank ('restore <service>' undoes it): {' '.join(lst)}")
        # Never auto-confirmed: unlike other tier commands, a non-interactive
        # reset without -y refuses instead of proceeding (see the
        # homeserver-py-no-dry-run note in docs/08-maintenance.md).
        if not assume_yes:
            if not sys.stdin.isatty():
                error("reset deletes data — pass -y to confirm when not running interactively")
                return 1
            if input(f"Type 'reset' to snapshot and wipe {len(lst)} service(s): ").strip() != "reset":
                warn("Aborted — nothing changed")
                return 1
        ensure_network()
        run_list(do_reset, lst, env, profile, "Reset")
        release_shared_dbs(env)

    elif action == "snapshots":
        if not services_to_run:
            error(f"Specify a service: python homeserver.py {env} snapshots <service>")
            return 1
        for service in services_to_run:
            do_snapshots(service)

    elif action == "dump":
        if run_all:
            services = SERVICES_MIN + SERVICES_CORE + SERVICES_MONITORING + SERVICES_DAILY + SERVICES_BROWSER + SERVICES_OFFICE + SERVICES_AUTOMATION_AI + SERVICES_EXTRA + services_to_run
            header("Dumping all running services' databases to service_data/db_dump/...")
            if not confirm_expansion(services, assume_yes):
                return 1
            run_list(do_dump, services, env, profile, "All services")
        elif run_core:
            services = SERVICES_MIN + SERVICES_CORE + services_to_run
            header("Dumping core services' databases...")
            if not confirm_expansion(services, assume_yes):
                return 1
            run_list(do_dump, services, env, profile, "Core services")
        elif run_monitoring:
            services = SERVICES_MIN + SERVICES_CORE + SERVICES_MONITORING + services_to_run
            header("Dumping monitoring services' databases...")
            if not confirm_expansion(services, assume_yes):
                return 1
            run_list(do_dump, services, env, profile, "Monitoring services")
        elif run_daily:
            services = SERVICES_MIN + SERVICES_CORE + SERVICES_MONITORING + SERVICES_DAILY + services_to_run
            header("Dumping daily services' databases...")
            if not confirm_expansion(services, assume_yes):
                return 1
            run_list(do_dump, services, env, profile, "Daily services")
        elif run_browser:
            services = SERVICES_MIN + SERVICES_CORE + SERVICES_MONITORING + SERVICES_DAILY + SERVICES_BROWSER + services_to_run
            header("Dumping browser services' databases...")
            if not confirm_expansion(services, assume_yes):
                return 1
            run_list(do_dump, services, env, profile, "Browser services")
        elif run_office:
            services = SERVICES_MIN + SERVICES_CORE + SERVICES_MONITORING + SERVICES_DAILY + SERVICES_BROWSER + SERVICES_OFFICE + services_to_run
            header("Dumping office services' databases...")
            if not confirm_expansion(services, assume_yes):
                return 1
            run_list(do_dump, services, env, profile, "Office services")
        elif run_automation_ai:
            services = SERVICES_MIN + SERVICES_CORE + SERVICES_MONITORING + SERVICES_DAILY + SERVICES_BROWSER + SERVICES_OFFICE + SERVICES_AUTOMATION_AI + services_to_run
            header("Dumping automation-ai services' databases...")
            if not confirm_expansion(services, assume_yes):
                return 1
            run_list(do_dump, services, env, profile, "Automation-AI services")
        elif run_extra:
            services = SERVICES_MIN + SERVICES_CORE + SERVICES_MONITORING + SERVICES_DAILY + SERVICES_BROWSER + SERVICES_OFFICE + SERVICES_AUTOMATION_AI + SERVICES_EXTRA + services_to_run
            header("Dumping extra services' databases...")
            if not confirm_expansion(services, assume_yes):
                return 1
            run_list(do_dump, services, env, profile, "Extra services")
        elif run_min:
            services = SERVICES_MIN + services_to_run
            header("Dumping min services' databases...")
            if not confirm_expansion(services, assume_yes):
                return 1
            run_list(do_dump, services, env, profile, "Min services")
        else:
            header("Dumping databases...")
            if used_group_or_bundle and not confirm_expansion(services_to_run, assume_yes):
                return 1
            run_list(do_dump, services_to_run, env, profile, "Services")

    elif action == "migrate":
        ensure_network()
        header(f"Migrating database{' to ' + image_flag if image_flag else ' to postgres-alpine'}...")
        run_list(do_migrate, services_to_run, env, profile, "Services", image_override=image_flag)

    return 1 if RUN_FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
