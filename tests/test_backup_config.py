"""Snapshots carry the config a fresh clone can't recreate: every git-ignored file. A service's snapshot holds
the files under services/<service>/ (its .env: Firefly's APP_KEY decrypts its database, so data without it is
lost); a separate _host snapshot holds the rest (root .env). Restore puts config back only where it is missing unless --with-config is given, and then keeps
the replaced file as <name>.pre-restore-<ts>. Unencrypted by decision (2026-12-09): archives are mode 600."""

from __future__ import annotations

import shutil
import stat
import subprocess
import tarfile
from pathlib import Path

import pytest

import homeserver as hs

STAMPS = [f"20260101-00000{i}" for i in range(10)]


def daily():
    return next(s for s in hs.SERVICES_DAILY if not hs.shared_db_creds(s))


def clock(monkeypatch):
    it = iter(STAMPS)
    monkeypatch.setattr(hs.time, "strftime", lambda fmt: next(it))


@pytest.fixture
def repo(fake, monkeypatch, tmp_path):
    """A stand-in repo for the config files, and git's answer for it: everything written through put() counts
    as git-ignored, plus a wholly ignored folder that must never ride along."""
    root = tmp_path / "repo"
    root.mkdir()
    (root / ".git").mkdir()  # a clone: config_files asks git (faked below), not the no-git fallback
    ignored: list[str] = ["research"]
    (root / "research").mkdir()
    (root / "research" / "notes.md").write_text("big notes")
    monkeypatch.setattr(hs, "CONFIG_ROOT", root)
    monkeypatch.setattr(hs, "archive_ignored_paths", lambda: sorted(ignored))

    def put(rel: str, text: str) -> Path:
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
        if rel not in ignored:
            ignored.append(rel)
        return p

    return put


def seed(fake, svc):
    fake.volumes.add(f"{svc}_data")
    fake.running.add(svc)


def members(archive: Path) -> dict[str, str]:
    with tarfile.open(archive) as t:
        return {m.name: t.extractfile(m).read().decode() for m in t.getmembers() if m.isfile()}


def config_archive(snap: Path) -> Path:
    found = list(snap.glob("config_*.tar.gz"))
    assert len(found) == 1, f"one config archive expected in {snap}, found {found}"
    return found[0]


# ── per-service snapshot ──


def test_snapshot_holds_the_services_ignored_files_and_nothing_else(fake, cli, repo, monkeypatch):
    svc = daily()
    seed(fake, svc)
    clock(monkeypatch)
    repo(f"services/{svc}/.env", "APP_KEY=one")
    repo(f"services/{svc}/sync.env", "TOKEN=t")
    repo(".env", "DOMAIN=example.org")
    repo("services/other-svc/.env", "X=1")
    assert cli("prod", "backup", svc) == 0
    snap = hs.list_snapshots(svc)[-1]
    archive = config_archive(snap)
    assert archive.name == f"config_{snap.name}.tar.gz", "timestamp in the name, like the other archives"
    assert members(archive) == {f"services/{svc}/.env": "APP_KEY=one", f"services/{svc}/sync.env": "TOKEN=t"}


def test_config_archive_and_snapshot_folder_are_private(fake, cli, repo, monkeypatch):
    svc = daily()
    seed(fake, svc)
    repo(f"services/{svc}/.env", "APP_KEY=one")
    assert cli("prod", "backup", svc) == 0
    snap = hs.list_snapshots(svc)[-1]
    assert stat.S_IMODE(config_archive(snap).stat().st_mode) == 0o600
    assert stat.S_IMODE(snap.stat().st_mode) == 0o700


def test_no_config_archive_when_the_service_has_no_ignored_files(fake, cli, repo, monkeypatch):
    svc = daily()
    seed(fake, svc)
    assert cli("prod", "backup", svc) == 0
    assert not list(hs.list_snapshots(svc)[-1].glob("config_*"))


def test_a_folder_git_ignores_whole_is_not_config(fake, cli, repo, monkeypatch):
    svc = daily()
    seed(fake, svc)
    repo(f"services/{svc}/.env", "APP_KEY=one")
    cache = hs.CONFIG_ROOT / "services" / svc / "cache"
    cache.mkdir()
    (cache / "blob.bin").write_text("x" * 100)
    monkeypatch.setattr(hs, "archive_ignored_paths", lambda: [f"services/{svc}/.env", f"services/{svc}/cache"])
    assert cli("prod", "backup", svc) == 0
    assert list(members(config_archive(hs.list_snapshots(svc)[-1]))) == [f"services/{svc}/.env"]


def test_a_failed_config_archive_fails_the_snapshot(fake, cli, repo, monkeypatch):
    svc = daily()
    seed(fake, svc)
    clock(monkeypatch)
    repo(f"services/{svc}/.env", "APP_KEY=one")
    monkeypatch.setattr(hs, "write_config_archive", lambda *a, **k: False)
    assert cli("prod", "backup", svc) == 1
    assert not hs.list_snapshots(svc)
    assert (hs.BACKUP_ROOT / svc / f"failed-{STAMPS[0]}").is_dir()


def test_config_alone_does_not_make_a_snapshot(fake, cli, repo, monkeypatch):
    # A service that never ran has no data to pair the .env with; 'down' must not pile up config-only snapshots.
    svc = daily()
    repo(f"services/{svc}/.env", "APP_KEY=one")
    hs.backup_service(svc)
    assert not hs.list_snapshots(svc)


# ── per-service restore ──


def backed_up(fake, cli, repo, monkeypatch, text="APP_KEY=one"):
    svc = daily()
    seed(fake, svc)
    clock(monkeypatch)
    env = repo(f"services/{svc}/.env", text)
    assert cli("prod", "backup", svc) == 0
    return svc, env


def test_restore_puts_back_a_missing_config_file(fake, cli, repo, monkeypatch):
    svc, env = backed_up(fake, cli, repo, monkeypatch)
    env.unlink()
    assert cli("prod", "restore", svc) == 0
    assert env.read_text() == "APP_KEY=one"
    assert stat.S_IMODE(env.stat().st_mode) == 0o600


def test_restore_keeps_a_config_file_that_changed_since(fake, cli, repo, monkeypatch, capsys):
    svc, env = backed_up(fake, cli, repo, monkeypatch)
    env.write_text("APP_KEY=two")
    assert cli("prod", "restore", svc) == 0
    assert env.read_text() == "APP_KEY=two", "an existing .env is never overwritten without --with-config"
    assert "--with-config" in capsys.readouterr().out, "and the user is told how to take the snapshot's copy"


def test_restore_with_config_overwrites_and_keeps_the_replaced_file(fake, cli, repo, monkeypatch):
    svc, env = backed_up(fake, cli, repo, monkeypatch)
    env.write_text("APP_KEY=two")
    assert cli("prod", "restore", svc, "--with-config") == 0
    assert env.read_text() == "APP_KEY=one"
    kept = list(env.parent.glob(".env.pre-restore-*"))
    assert len(kept) == 1 and kept[0].read_text() == "APP_KEY=two"


def test_restore_with_config_leaves_an_identical_file_alone(fake, cli, repo, monkeypatch):
    svc, env = backed_up(fake, cli, repo, monkeypatch)
    assert cli("prod", "restore", svc, "--with-config") == 0
    assert not list(env.parent.glob(".env.pre-restore-*")), "nothing replaced, nothing to keep"


def test_with_config_is_only_for_restore(fake, cli, repo, monkeypatch):
    assert cli("prod", "backup", daily(), "--with-config") == 1


def test_restore_refuses_an_archive_path_outside_the_repo(fake, cli, repo, monkeypatch, tmp_path):
    svc, env = backed_up(fake, cli, repo, monkeypatch)
    archive = config_archive(hs.list_snapshots(svc)[-1])
    evil = tmp_path / "evil.txt"
    evil.write_text("pwned")
    with tarfile.open(archive, "w:gz") as t:
        t.add(evil, arcname="../outside.txt")
    assert cli("prod", "restore", svc) == 1
    assert not (hs.CONFIG_ROOT.parent / "outside.txt").exists()


def test_snapshots_from_before_config_archives_still_restore(fake, cli, repo, monkeypatch):
    svc, env = backed_up(fake, cli, repo, monkeypatch)
    config_archive(hs.list_snapshots(svc)[-1]).unlink()
    env.unlink()
    assert cli("prod", "restore", svc) == 0
    assert not env.exists()


# ── host snapshot (_host) ──


def test_backup_also_snapshots_the_root_env(fake, cli, repo, monkeypatch):
    svc = daily()
    seed(fake, svc)
    repo(".env", "DOMAIN=example.org")
    repo(f"services/{svc}/.env", "APP_KEY=one")
    assert cli("prod", "backup", svc) == 0
    snap = hs.list_snapshots(hs.HOST_SNAPSHOT)[-1]
    assert members(config_archive(snap)) == {".env": "DOMAIN=example.org"}, "service files stay in their own snapshot"
    assert stat.S_IMODE(snap.stat().st_mode) == 0o700


def test_unchanged_host_config_writes_no_new_snapshot(fake, cli, repo, monkeypatch):
    # Every 'backup' runs this; identical copies would push the older, different ones out of retention.
    svc = daily()
    seed(fake, svc)
    clock(monkeypatch)
    env = repo(".env", "DOMAIN=example.org")
    assert cli("prod", "backup", svc) == 0
    assert cli("prod", "backup", svc) == 0
    assert len(hs.list_snapshots(hs.HOST_SNAPSHOT)) == 1
    env.write_text("DOMAIN=example.net")
    assert cli("prod", "backup", svc) == 0
    assert len(hs.list_snapshots(hs.HOST_SNAPSHOT)) == 2


def test_host_snapshots_follow_backup_retention(fake, cli, repo, monkeypatch):
    svc = daily()
    seed(fake, svc)
    clock(monkeypatch)
    monkeypatch.setattr(hs, "BACKUP_RETENTION", 2)
    env = repo(".env", "v0")
    for i in range(1, 4):
        env.write_text(f"v{i}")
        assert cli("prod", "backup", svc) == 0
    assert len(hs.list_snapshots(hs.HOST_SNAPSHOT)) == 2


def test_a_failed_host_snapshot_fails_the_run(fake, cli, repo, monkeypatch):
    svc = daily()
    seed(fake, svc)
    repo(".env", "DOMAIN=example.org")
    monkeypatch.setattr(hs, "write_config_archive", lambda *a, **k: False)
    assert cli("prod", "backup", svc) == 1


def test_restore_host_config_puts_back_a_missing_root_env(fake, cli, repo, monkeypatch):
    svc = daily()
    seed(fake, svc)
    env = repo(".env", "DOMAIN=example.org")
    assert cli("prod", "backup", svc) == 0
    env.unlink()
    monkeypatch.setattr(hs.sys, "argv", ["homeserver.py", "restore-host-config"])
    assert hs.main() == 0
    assert env.read_text() == "DOMAIN=example.org"


def test_restore_host_config_with_config_overwrites(fake, cli, repo, monkeypatch):
    svc = daily()
    seed(fake, svc)
    clock(monkeypatch)
    env = repo(".env", "DOMAIN=example.org")
    assert cli("prod", "backup", svc) == 0
    env.write_text("DOMAIN=yourdomain.com")
    monkeypatch.setattr(hs.sys, "argv", ["homeserver.py", "restore-host-config", "--with-config"])
    assert hs.main() == 0
    assert env.read_text() == "DOMAIN=example.org"


def test_restore_host_config_without_a_snapshot_fails(fake, cli, repo, monkeypatch):
    monkeypatch.setattr(hs.sys, "argv", ["homeserver.py", "restore-host-config"])
    assert hs.main() == 1


# ── which files count as config (real git) ──


def test_config_files_are_the_ignored_files_not_folders(tmp_path, monkeypatch):
    if not shutil.which("git"):
        pytest.skip("git not installed")
    root = tmp_path / "r"
    (root / "services" / "a" / "cache").mkdir(parents=True)
    (root / ".gitignore").write_text(".env\n*.log\nservices/a/cache/\n")
    (root / ".env").write_text("x")
    (root / "services" / "a" / ".env").write_text("y")
    (root / "services" / "a" / "cache" / "big").write_text("z")
    (root / "services" / "a" / "compose.yml").write_text("tracked")
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    subprocess.run(["git", "-C", str(root), "add", ".gitignore", "services/a/compose.yml"], check=True)
    monkeypatch.setattr(hs, "BASE_DIR", root)
    monkeypatch.setattr(hs, "CONFIG_ROOT", root)
    assert hs.config_files() == [Path(".env"), Path("services/a/.env")]


# ── a config archive is never a volume ──


def test_backup_and_up_never_turn_a_config_archive_into_a_volume(fake, cli, repo, monkeypatch):
    # 'backup' is down + snapshot + up, and up's restore_lost_state restores every volume the newest snapshot holds
    # that Docker lacks. It read config_<ts>.tar.gz as a missing volume "config", created it and unpacked the .env
    # into it (found on the live Firefly, 2026-12-10).
    svc = daily()
    seed(fake, svc)
    repo(f"services/{svc}/.env", "APP_KEY=one")
    assert cli("prod", "backup", svc) == 0
    assert cli("prod", "up", svc) == 0
    assert fake.volumes == {f"{svc}_data"}


def test_volume_archives_skip_data_folder_and_config(tmp_path):
    for name in ("app_db_20260101-000000.tar.gz", "app_cache.tar.gz", "service_data_20260101-000000.tar.gz",
                 "config_20260101-000000.tar.gz", "app_shareddb_x.sql.gz"):
        (tmp_path / name).write_bytes(b"x")
    assert [(v, f.name) for v, f in hs.volume_archives(tmp_path)] == [
        ("app_cache", "app_cache.tar.gz"), ("app_db", "app_db_20260101-000000.tar.gz")]


def test_down_reports_a_compose_down_that_failed(fake, cli, repo, monkeypatch):
    # It printed "stopped" and returned True whatever compose said, so restore went on to overwrite the volumes
    # of a database that was still running.
    svc = daily()
    seed(fake, svc)
    monkeypatch.setattr(fake, "compose_down", lambda files, env, profile: False)
    assert hs.do_down(svc, "prod", None) is False
    assert not hs.list_snapshots(svc), "no 'safety' snapshot of a service that is still running"


def test_restore_stops_when_the_service_cannot_be_stopped(fake, cli, repo, monkeypatch):
    svc, env = backed_up(fake, cli, repo, monkeypatch)
    monkeypatch.setattr(fake, "compose_down", lambda files, env_name, profile: False)
    fake.events.clear()
    assert cli("prod", "restore", svc) == 1
    assert not [e for e in fake.events if e[0] == "untar_volume"], "nothing overwritten under a running service"


def test_with_config_still_replaces_only_after_the_safety_snapshot(fake, cli, repo, monkeypatch):
    # The safety snapshot must hold the config as it was before the restore replaced it.
    svc, env = backed_up(fake, cli, repo, monkeypatch)
    env.write_text("APP_KEY=two")
    assert cli("prod", "restore", svc, "--with-config") == 0
    assert env.read_text() == "APP_KEY=one"
    safety = hs.list_snapshots(svc)[-1]
    assert members(config_archive(safety)) == {f"services/{svc}/.env": "APP_KEY=two"}


def test_with_config_does_not_also_say_to_rerun_with_it(fake, cli, repo, monkeypatch, capsys):
    svc, env = backed_up(fake, cli, repo, monkeypatch)
    env.write_text("APP_KEY=two")
    assert cli("prod", "restore", svc, "--with-config") == 0
    assert "run the restore again with --with-config" not in capsys.readouterr().out


# ── a config file gone since the last snapshot ──


def test_a_config_file_gone_since_the_last_snapshot_is_carried_forward(fake, cli, repo, monkeypatch, capsys):
    # Found live (2026-12-10): a snapshot taken while Firefly's .env was missing held no config, became the newest,
    # and plain 'restore' then reported success without bringing the .env back. Five nightly runs would have pruned
    # every snapshot that still had it.
    svc = daily()
    seed(fake, svc)
    clock(monkeypatch)
    env = repo(f"services/{svc}/.env", "APP_KEY=one")
    sync = repo(f"services/{svc}/sync.env", "TOKEN=old")
    assert cli("prod", "backup", svc) == 0
    env.unlink()
    sync.write_text("TOKEN=new")
    capsys.readouterr()
    assert cli("prod", "backup", svc) == 0
    newest = hs.list_snapshots(svc)[-1]
    assert members(config_archive(newest)) == {f"services/{svc}/.env": "APP_KEY=one",
                                               f"services/{svc}/sync.env": "TOKEN=new"}
    out = capsys.readouterr().out
    assert f"services/{svc}/.env" in out and "missing" in out, "a lost .env is worth a warning"


def test_restore_from_the_newest_snapshot_brings_back_a_file_lost_before_it(fake, cli, repo, monkeypatch):
    svc, env = backed_up(fake, cli, repo, monkeypatch)
    env.unlink()
    assert cli("prod", "backup", svc) == 0
    assert cli("prod", "restore", svc) == 0
    assert env.read_text() == "APP_KEY=one"


def test_carry_forward_looks_past_snapshots_without_config(fake, cli, repo, monkeypatch):
    # Snapshots from before config archives existed sit between; the newest one that has config is the source.
    svc, env = backed_up(fake, cli, repo, monkeypatch)
    assert cli("prod", "backup", svc) == 0
    config_archive(hs.list_snapshots(svc)[-1]).unlink()
    env.unlink()
    assert cli("prod", "backup", svc) == 0
    assert members(config_archive(hs.list_snapshots(svc)[-1])) == {f"services/{svc}/.env": "APP_KEY=one"}


def test_backup_fails_when_the_service_does_not_come_back(fake, cli, repo, monkeypatch):
    # Found live: with Firefly's .env gone the snapshot worked, the restart didn't, and backup still exited 0, so the
    # nightly timer would not have alerted on a service it left stopped.
    svc = daily()
    seed(fake, svc)
    monkeypatch.setattr(fake, "compose_up", lambda *a, **k: (False, "env file .env not found"))
    assert cli("prod", "backup", svc) == 1
    assert hs.list_snapshots(svc), "the snapshot itself is still kept"


def test_restore_fails_when_the_service_does_not_come_back(fake, cli, repo, monkeypatch):
    svc, env = backed_up(fake, cli, repo, monkeypatch)
    monkeypatch.setattr(fake, "compose_up", lambda *a, **k: (False, "env file .env not found"))
    assert cli("prod", "restore", svc) == 1



# ── restore-host-config without the root .env ──


def host_snapshot_then_lose_root_env(fake, cli, repo, monkeypatch):
    svc = daily()
    seed(fake, svc)
    env = repo(".env", "DOMAIN=example.org")
    assert cli("prod", "backup", svc) == 0
    env.unlink()
    backups = hs.BACKUP_ROOT
    for k in ("DATA_DIR", "MEDIA_DIR", "BACKUP_ROOT"):  # what a lost root .env means: no path is known
        monkeypatch.setattr(hs, k, None)
    return env, backups


def test_restore_host_config_without_the_root_env_asks_for_from(fake, cli, repo, monkeypatch, capsys):
    host_snapshot_then_lose_root_env(fake, cli, repo, monkeypatch)
    monkeypatch.setattr(hs.sys, "argv", ["homeserver.py", "restore-host-config"])
    assert hs.main() == 1
    assert "--from" in capsys.readouterr().out


def test_restore_host_config_from_a_backup_folder(fake, cli, repo, monkeypatch):
    env, backups = host_snapshot_then_lose_root_env(fake, cli, repo, monkeypatch)
    monkeypatch.setattr(hs.sys, "argv", ["homeserver.py", "restore-host-config", "--from", str(backups)])
    assert hs.main() == 0
    assert env.read_text() == "DOMAIN=example.org"


def test_restore_host_config_from_the_host_folder_itself(fake, cli, repo, monkeypatch):
    env, backups = host_snapshot_then_lose_root_env(fake, cli, repo, monkeypatch)
    monkeypatch.setattr(hs.sys, "argv", ["homeserver.py", "restore-host-config", "--from", str(backups / "_host")])
    assert hs.main() == 0
    assert env.read_text() == "DOMAIN=example.org"


def test_restore_host_config_from_a_folder_without_host_snapshots(fake, cli, repo, monkeypatch, tmp_path):
    host_snapshot_then_lose_root_env(fake, cli, repo, monkeypatch)
    monkeypatch.setattr(hs.sys, "argv", ["homeserver.py", "restore-host-config", "--from", str(tmp_path / "nothing")])
    assert hs.main() == 1
