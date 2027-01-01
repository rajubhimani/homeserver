"""Nothing in the repo may depend on one particular machine: a fresh clone on any host must work with only
DATA_DIR/MEDIA_DIR (root .env) and each service's secrets filled in. These checks catch the leftovers that
used to slip in: a drive path or LAN IP as a .env.example default, a compose bind mount from a folder that
doesn't follow DATA_DIR, a k8s override naming a setting the service no longer has, a root setting nothing
reads, and this machine's own paths written into a tracked file. Exceptions are listed with a reason."""

from __future__ import annotations

import getpass
import re
import subprocess
from pathlib import Path

import yaml

import homeserver as hs
from conftest import each

REPO = hs.BASE_DIR
ENV_LINE = re.compile(r"^([A-Z_0-9]+)=(.*)$", re.M)

# Host folders that only exist on someone's machine. Container-side paths (/config, /var/www/...) don't match.
HOST_PATH = re.compile(r"^(/mnt/|/media/|/run/media/|/path/to\b|/absolute/path\b|/home/(?!youruser/))")
# One device's address on a home LAN (192.168.x.y, y != 0). Subnets (/16) and 10.8.0.1 (the VPN) are generic.
LAN_HOST_IP = re.compile(r"(?<![\d.])192\.168\.\d{1,3}\.(?!0(?![\d]))\d{1,3}(?![\d./])")

ENV_EXAMPLE_EXCEPTIONS = {
    ("kubernetes/.env.example", "K8S_BACKUP_PATH"): "placeholder for a second disk; the comment says to set it",
    ("kubernetes/.env.example", "K8S_EXPORT_PATH"): "placeholder for a second disk; the comment says to set it",
}
# compose bind sources that are deliberately not service data under DATA_DIR
BIND_VAR_EXCEPTIONS = {
    "WORKSPACE_ROOT": "code-server opens the repo itself, not data",
    "BACKUP_STORE": "the backup drive, chosen in the root .env, on another disk than the data on purpose",
    "BESZEL_SMART_DISK": "a disk device for S.M.A.R.T., not a folder",
}
SYSTEM_SOURCES = {"/", "/proc", "/sys", "/dev/disk", "/var/run", "/var/lib/docker", "/etc/localtime", "/lib/modules"}
RELATIVE_PATH_EXCEPTIONS = {("code-server", "WORKSPACE_ROOT"): "the repo root, on purpose"}


def tracked(*patterns: str) -> list[Path]:
    out = subprocess.run(["git", "-C", str(REPO), "ls-files", "-z", *patterns], capture_output=True, text=True)
    return [REPO / p for p in out.stdout.split("\0") if p]


def env_examples() -> list[Path]:
    return sorted(p for p in tracked("*.env.example", ".env.example") if p.is_file())


def settings(path: Path) -> list[tuple[str, str]]:
    return [(k, v.strip().strip("'\"")) for k, v in ENV_LINE.findall(path.read_text())]


def compose_files() -> list[Path]:
    return sorted(REPO.glob("services/*/*compose*.yml"))


def bind_sources(compose: Path) -> list[str]:
    doc = yaml.safe_load(compose.read_text()) or {}
    out = []
    for svc in (doc.get("services") or {}).values():
        for v in (svc.get("volumes") or []) + (svc.get("devices") or []):
            out.append(v.split(":", 1)[0] if isinstance(v, str) else str(v.get("source") or ""))
    return out


def test_env_examples_have_no_host_specific_defaults():
    def check(path: Path):
        rel = str(path.relative_to(REPO))
        for key, val in settings(path):
            if (rel, key) in ENV_EXAMPLE_EXCEPTIONS:
                continue
            assert not HOST_PATH.match(val), f"{key}={val}: a folder from one machine; default under ../../service_data/ (follows DATA_DIR) or leave empty"
            assert not LAN_HOST_IP.search(val), f"{key}={val}: one machine's LAN address; leave it empty and say how to find it"
    each(env_examples(), check, ids=lambda p: str(p.relative_to(REPO)))


def test_compose_bind_mounts_follow_data_dir():
    # Every host folder a container mounts is DATA_ROOT, a setting that follows DATA_DIR/MEDIA_DIR, a repo-local
    # ./file, or a fixed system path. Anything else is a path only one machine has.
    def check(compose: Path):
        svc = compose.parent.name
        managed = set(hs.managed_path_keys(svc)) | {"DATA_ROOT", "DOCKER_SOCKET"}
        for src in bind_sources(compose):
            if m := re.match(r"^\$\{([A-Z_0-9]+)", src):
                var = m.group(1)
                assert var in managed or var in BIND_VAR_EXCEPTIONS, (
                    f"${{{var}}} is mounted but its .env.example default isn't under ../../service_data/ "
                    f"(so it ignores DATA_DIR/MEDIA_DIR)")
            elif src.startswith("/"):
                assert src in SYSTEM_SOURCES, f"{src}: absolute host path; use a ${{...}} setting under DATA_DIR"
    each(compose_files(), check, ids=lambda p: str(p.relative_to(REPO)))


def test_relative_path_settings_live_under_service_data():
    # A relative default that points elsewhere (../data, ../../media) wouldn't move with DATA_DIR.
    def check(path: Path):
        svc = path.parent.name
        for key, val in settings(path):
            if val.startswith("../") and (svc, key) not in RELATIVE_PATH_EXCEPTIONS:
                assert val.startswith("../../service_data/"), f"{key}={val}: put it under ../../service_data/ so it follows DATA_DIR"
    each(sorted(REPO.glob("services/*/.env.example")), check, ids=lambda p: p.parent.name)


def test_k8s_overrides_name_settings_the_service_has():
    # A mount 'env:'/'copy_from:' naming a removed setting makes cluster.py create stop ("isn't set").
    def check(path: Path):
        svc = path.stem
        keys = {k for k, _ in settings(REPO / "services" / svc / ".env.example")} if (REPO / "services" / svc / ".env.example").is_file() else set()
        for cname, co in ((yaml.safe_load(path.read_text()) or {}).get("containers") or {}).items():
            for tgt, mo in (co.get("mounts") or {}).items():
                for field in ("env", "copy_from"):
                    if (key := (mo or {}).get(field)):
                        assert key in keys, f"{cname} {tgt}: {field}: {key} isn't in services/{svc}/.env.example"
    each(sorted(REPO.glob("kubernetes/overrides/*.yaml")), check, ids=lambda p: p.stem)


def test_every_root_setting_is_read_by_something():
    # A setting left in .env.example after the code stopped reading it (HOST_DATA_MOUNTS did) misleads every install.
    code = "\n".join(p.read_text(errors="replace") for p in [
        REPO / "homeserver.py", REPO / "Makefile", *REPO.glob("docker/*.sh"), *REPO.glob("kubernetes/*.py"),
        *REPO.glob("scripts/*.py"), *compose_files()])
    def check(key: str):
        assert re.search(rf"\b{key}\b", code), f"{key} is in .env.example but nothing reads it"
    each([k for k, _ in settings(REPO / ".env.example")], check)


def test_no_tracked_file_holds_this_machines_paths():
    # Whoever runs the tests: their home folder and this checkout's location must not be written into the repo.
    home = str(Path.home())
    needles = {n for n in (home.rstrip("/") + "/", str(REPO) + "/") if len(n) > 8}
    user = getpass.getuser()
    if len(user) >= 4 and user not in ("root", "user", "runner"):
        needles.add(f"/run/media/{user}/")
    def check(path: Path):
        try:
            text = path.read_text()
        except (UnicodeDecodeError, OSError):
            return
        for n in needles:
            assert n not in text, f"contains {n}: this machine's path; use a placeholder (youruser, $USER, <you>)"
    each([p for p in tracked() if p.is_file() and "kubernetes/generated/" not in str(p)], check,
         ids=lambda p: str(p.relative_to(REPO)))


def test_a_fresh_clone_has_no_paths_until_the_user_sets_them():
    # Nothing is guessed (decided 2026-12-10): empty means not set, and .env.example asks for all three.
    for key in ("DATA_DIR", "MEDIA_DIR", "BACKUP_ROOT"):
        assert hs.root_path({}, key) is None
    assert {"DATA_DIR", "MEDIA_DIR", "BACKUP_ROOT"} <= {k for k, _ in settings(REPO / ".env.example")}


def test_drive_mounts_are_worked_out_not_configured():
    # make computes HOST_DATA_MOUNTS/HOST_MEDIA_MOUNTS from DATA_DIR/MEDIA_DIR (homeserver.py paths); a copy in
    # .env.example would be ignored and drift from where the data really is.
    keys = {k for k, _ in settings(REPO / ".env.example")}
    assert not keys & {"HOST_DATA_MOUNTS", "HOST_MEDIA_MOUNTS"}
    assert {"DATA_DIR", "MEDIA_DIR"} <= keys
