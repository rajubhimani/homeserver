"""The backup drive: restic's commands and what one app's saved copy looks like. No Docker and no files here:
homeserver.py runs the commands (its "Backup drive" section), this module builds them and reads the answers.

One restic repository holds every app. Each save is one snapshot, tagged app:<service>, with this layout:

    /apps/<service>/volumes/<docker volume>/...   its named volumes
    /apps/<service>/folders/<PATH KEY>/...        its data and media folders (DATA_ROOT, UPLOAD_LOCATION, ...)
    /apps/<service>/meta/manifest.json            what is in it, for the restore
    /apps/<service>/meta/config/...               its .env and other settings files
    /apps/<service>/meta/database/...             its database, when it lives on a shared server

The path holds the service's name on purpose: restic finds the previous save by path, and compares against it to
see what changed. One path for all apps would compare Immich with Vaultwarden and read every photo again.
"""

from __future__ import annotations

import json
import re
import secrets
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

# restic has no LTS line: the newest release (docs/10-new-services.md, "Which version to run").
IMAGE = "docker.io/restic/restic:0.20.0"
REPO_MOUNT = "/repo"
CACHE_VOLUME = "homeserver-restic-cache"  # restic's own index cache; deleting it costs time, never data
HOSTNAME = "homeserver"  # fixed, so saves from an old and a new machine count as the same series
HOST_APP = "_host"  # the root .env, stack.toml and other settings that belong to no app

TAG_EARLY = "early"  # the copy made while the app still runs: only there to make the real one short
TAG_BEFORE_RESTORE = "before-restore"  # the state a restore replaced

MANIFEST_FORMAT = 1
KEEP = ("--keep-last", "3", "--keep-daily", "7", "--keep-weekly", "4", "--keep-monthly", "6")
STALE_AFTER = timedelta(days=3)

# No 0/O, 1/l/i: the password is meant to be written on paper and typed back.
_PASSWORD_ALPHABET = "abcdefghjkmnpqrstuvwxyz23456789"


class StoreError(Exception):
    """The backup drive holds something this version can't use; the text is shown to the user."""


def app_tag(service: str) -> str:
    return f"app:{service}"


def app_path(service: str) -> str:
    return f"/apps/{service}"


def new_password(groups: int = 6, size: int = 4) -> str:
    """A password easy to write down: 24 random characters (about 118 bits) in groups of four."""
    return "-".join("".join(secrets.choice(_PASSWORD_ALPHABET) for _ in range(size)) for _ in range(groups))


@dataclass(frozen=True, slots=True)
class Mount:
    """One bind mount or named volume for the restic container. Read-only unless writable."""

    source: str
    target: str
    writable: bool = False

    def arg(self) -> str:
        return f"{self.source}:{self.target}" + ("" if self.writable else ":ro")


@dataclass(frozen=True, slots=True)
class Snapshot:
    id: str
    time: datetime
    app: str
    tags: tuple[str, ...]
    size: int

    @property
    def restorable(self) -> bool:
        return TAG_EARLY not in self.tags


@dataclass(frozen=True, slots=True)
class Manifest:
    """What one save holds. `folders` maps a path setting (DATA_ROOT) to where it was: the restore puts it where
    that setting points on the machine it runs on."""

    service: str
    running: bool
    volumes: tuple[str, ...] = ()
    folders: Mapping[str, str] = field(default_factory=dict)
    left_out: Mapping[str, str] = field(default_factory=dict)
    shared_db: bool = False

    def to_json(self) -> str:
        return json.dumps({"format": MANIFEST_FORMAT, "service": self.service, "running": self.running,
                           "volumes": list(self.volumes), "folders": dict(self.folders),
                           "left_out": dict(self.left_out), "shared_db": self.shared_db}, indent=2)


def manifest_from_json(text: str | bytes) -> Manifest:
    try:
        raw = json.loads(text)
        if raw["format"] != MANIFEST_FORMAT:
            raise StoreError(f"this copy was made by a newer version (format {raw['format']}): update homeserver first")
        return Manifest(service=raw["service"], running=bool(raw["running"]), volumes=tuple(raw["volumes"]),
                        folders=dict(raw["folders"]), left_out=dict(raw.get("left_out", {})),
                        shared_db=bool(raw.get("shared_db", False)))
    except (ValueError, KeyError, TypeError) as exc:
        raise StoreError(f"its manifest can't be read ({exc!r})") from exc


def parse_snapshots(text: str | bytes) -> list[Snapshot]:
    """`restic snapshots --json`, oldest first. Snapshots without an app: tag (made by hand) are left alone."""
    found: list[Snapshot] = []
    for raw in json.loads(text or "[]") or []:
        tags = tuple(raw.get("tags") or ())
        app = next((t.removeprefix("app:") for t in tags if t.startswith("app:")), None)
        if app is None:
            continue
        found.append(Snapshot(id=raw["id"], time=parse_time(raw["time"]), app=app, tags=tags,
                              size=int((raw.get("summary") or {}).get("total_bytes_processed", 0))))
    return sorted(found, key=lambda s: s.time)


def parse_time(text: str) -> datetime:
    """restic writes nanoseconds and Z or an offset; Python reads at most microseconds."""
    return datetime.fromisoformat(re.sub(r"(\.\d{6})\d+", r"\1", text)).astimezone(UTC)


def newest(snapshots: Iterable[Snapshot], app: str) -> Snapshot | None:
    """The copy a plain restore uses: the newest save of the app itself, never what a restore replaced."""
    return max((s for s in snapshots if s.app == app and s.restorable and TAG_BEFORE_RESTORE not in s.tags),
               key=lambda s: s.time, default=None)


def find(snapshots: Iterable[Snapshot], app: str, wanted: str) -> Snapshot | None:
    """A copy by the start of its id, or the newest one from a day (2026-12-31, in local time)."""
    mine = [s for s in snapshots if s.app == app and s.restorable]
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", wanted):
        mine = [s for s in mine if s.time.astimezone().date().isoformat() == wanted]
        return mine[-1] if mine else None
    hits = [s for s in mine if s.id.startswith(wanted)] if len(wanted) >= 4 else []
    return hits[0] if len(hits) == 1 else None


def backup_args(service: str, extra_tags: Iterable[str] = ()) -> list[str]:
    tags = [a for t in (app_tag(service), *extra_tags) for a in ("--tag", t)]
    return ["backup", "--json", "--host", HOSTNAME, *tags, app_path(service)]


def restore_args(snapshot: str, service: str) -> list[str]:
    """Into the mounted volumes and folders, exactly as saved: --delete removes what was added since. --include
    keeps that to this app's own mounts."""
    base = app_path(service)
    return ["restore", snapshot, "--target", "/", "--include", f"{base}/volumes", "--include", f"{base}/folders",
            "--delete"]


def forget_args(service: str) -> list[str]:
    """Thin out one app's old saves. Grouped by tags, so what a restore replaced has its own count."""
    return ["forget", "--tag", app_tag(service), "--group-by", "tags", *KEEP]


def summary(output: str) -> dict:
    """The last line of `restic backup --json`: snapshot_id, data_added, total_bytes_processed, ..."""
    for line in reversed(output.splitlines()):
        if '"summary"' in line:
            try:
                raw = json.loads(line)
            except ValueError:
                continue
            if raw.get("message_type") == "summary":
                return raw
    return {}


def size_text(n: float) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1000:
            return f"{n:.0f} {unit}" if unit in ("B", "KB") or n >= 100 else f"{n:.1f} {unit}"
        n /= 1000
    return f"{n:.1f} TB"


def age_text(then: datetime, now: datetime) -> str:
    days = (now.astimezone().date() - then.astimezone().date()).days
    clock = then.astimezone().strftime("%H:%M")
    return f"today {clock}" if days <= 0 else f"yesterday {clock}" if days == 1 else f"{days} days ago"


def external_drives(mounts_text: str) -> list[str]:
    """Mount points of other drives from /proc/mounts: where desktops and people put them."""
    found = []
    for line in mounts_text.splitlines():
        parts = line.split()
        if len(parts) < 3 or not parts[0].startswith("/dev/"):
            continue
        where = re.sub(r"\\([0-7]{3})", lambda m: chr(int(m.group(1), 8)), parts[1])  # a space is \040 there
        if where.startswith(("/run/media/", "/media/", "/mnt/")) and where not in found:
            found.append(where)
    return found


def set_env_values(text: str, values: Mapping[str, str]) -> str:
    """An .env's text with these keys' values replaced where they are set; everything else as it was."""
    def line_for(line: str) -> str:
        m = re.match(r"\s*([A-Za-z_]\w*)\s*=", line)
        return f"{m.group(1)}={values[m.group(1)]}" if m and m.group(1) in values else line
    return "\n".join(line_for(ln) for ln in text.split("\n"))
