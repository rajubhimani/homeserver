"""The backup drive (`backups ...`): what it promises is that an app comes back whole on any machine, and that
nothing is lost on the way: not by an incomplete copy, an unplugged drive, or a restore someone regrets."""

from __future__ import annotations

import json
import os
from datetime import UTC, datetime

import pytest
import store

import homeserver as hs

APP = "vaultwarden"  # data folder only
MEDIA_APP = "immich"  # volumes plus a media folder outside its data folder


@pytest.fixture
def drive(fake, tmp_path, monkeypatch):
    """A set-up, plugged-in backup drive, and .env files that live in the test's own repo folder."""
    repo = tmp_path / "usb" / "restic"
    repo.mkdir(parents=True)
    (repo / "config").write_text("x")
    monkeypatch.setattr(hs, "BACKUP_STORE", tmp_path / "usb")
    monkeypatch.setattr(hs, "BACKUP_STORE_PASSWORD", "pw")
    (tmp_path / "repo").mkdir()
    return fake


def data(service: str, name: str = "db.sqlite3"):
    p = hs.data_root_for(service) / name
    p.parent.mkdir(parents=True, exist_ok=True)
    return p


def settings(service: str, text: str):
    p = hs.CONFIG_ROOT / "services" / service / ".env"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text)
    return p


def backups(fake):
    return [e for e in fake.events if e[:2] == ("restic", "backup")]


# ── Saving ──

def test_a_running_app_is_copied_first_and_stopped_only_for_the_second_pass(drive, cli):
    data(APP).write_text("v1")
    drive.running.add(APP)
    assert cli("backups", "save", APP) == 0
    kinds = [e[1] if e[0] == "restic" else e[0] for e in drive.events if e[0] in ("up", "down") or e[:2] == ("restic", "backup")]
    assert kinds[:4] == ["backup", "down", "backup", "up"]
    assert APP in drive.running
    mine = [s for s in drive.saved if f"app:{APP}" in s["tags"]]
    assert len(mine) == 1 and store.TAG_EARLY not in mine[0]["tags"], "the helper copy is removed"


def test_a_stopped_app_is_saved_and_stays_stopped(drive, cli):
    # The nightly snapshot only ever covered running apps: a stopped one's newest copy was months old.
    data(APP).write_text("v1")
    assert cli("backups", "save", "all") == 0
    assert any(f"app:{APP}" in s["tags"] for s in drive.saved)
    assert APP not in drive.running


def test_photos_are_included(drive, cli):
    photos = hs.service_path(MEDIA_APP, "UPLOAD_LOCATION")
    photos.mkdir(parents=True)
    (photos / "cat.jpg").write_bytes(b"meow")
    drive.volumes.add(f"{MEDIA_APP}_db")
    assert cli("backups", "save", MEDIA_APP) == 0
    snap = next(s for s in drive.saved if f"app:{MEDIA_APP}" in s["tags"])
    assert snap["files"][f"/apps/{MEDIA_APP}/folders/UPLOAD_LOCATION"] == {"cat.jpg": b"meow"}
    assert snap["volumes"] == [f"{MEDIA_APP}_db"]


def test_what_is_left_out_is_said(drive, cli, capsys):
    films = hs.service_path("jellyfin", "MEDIA_ROOT")
    films.mkdir(parents=True)
    data("jellyfin").write_text("x")
    assert cli("backups", "save", "jellyfin") == 0
    assert f"not included: {films}" in capsys.readouterr().out
    cli("backups")
    assert f"not in the backup: jellyfin: {films}" in capsys.readouterr().out


def test_an_incomplete_copy_is_a_failure_and_is_removed(drive, cli):
    data(APP).write_text("v1")
    drive.backup_exit = 3
    assert cli("backups", "save", APP) == 1
    assert not [s for s in drive.saved if f"app:{APP}" in s["tags"]], "restic keeps it; it must not pass for a good one"


def test_a_broken_drive_never_stops_the_app(drive, cli):
    data(APP).write_text("v1")
    drive.running.add(APP)
    drive.restic_exit["backup"] = 1
    assert cli("backups", "save", APP) == 1
    assert ("down", APP) not in drive.events and APP in drive.running


def test_the_app_starts_again_when_the_second_pass_fails(drive, cli, monkeypatch):
    data(APP).write_text("v1")
    drive.running.add(APP)
    monkeypatch.setattr(hs, "_write_meta", lambda *a, **k: False)
    assert cli("backups", "save", APP) == 1
    assert APP in drive.running


def test_old_copies_are_only_thinned_after_a_good_one(drive, cli):
    data(APP).write_text("v1")
    drive.backup_exit = 3
    cli("backups", "save", APP)
    assert not [e for e in drive.events if e[:2] == ("restic", "forget") and f"app:{APP}" in e]


def test_an_unplugged_drive_is_refused(drive, cli, capsys):
    # Docker would create the missing folder and fill the system disk instead.
    (hs.BACKUP_STORE / "restic" / "config").unlink()
    data(APP).write_text("v1")
    assert cli("backups", "save") == 1
    assert "plug it in" in capsys.readouterr().out and not drive.events


def test_a_shared_database_goes_along_as_a_dump(drive, cli):
    app = next(s for s in hs.SERVICES_DAILY + hs.SERVICES_OFFICE if (hs.shared_db_creds(s) or {}).get("engine") == "postgres")
    creds = hs.shared_db_creds(app)
    drive.dbs["shared-postgres"].add(creds["db"])
    drive.volumes.add("shared-postgres_shared-postgres-data")
    assert "shared-postgres" not in drive.running, "the server is off: its databases must not count as missing"
    assert cli("backups", "save", app) == 0
    meta = next(s for s in drive.saved if f"app:{app}" in s["tags"])["files"][f"/apps/{app}/meta"]
    assert any(n.startswith("database/") for n in meta) and json.loads(meta["manifest.json"])["shared_db"] is True
    assert cli("backups", "restore", app, "--yes") == 0
    assert any(e[0] == "pg_restore" for e in drive.events)


# ── Restoring ──

def test_restore_brings_back_files_and_settings_and_saves_what_was_there(drive, cli):
    data(APP).write_text("v1")
    env = settings(APP, "ADMIN_TOKEN=old\nDATA_ROOT=../../service_data/data/vaultwarden\n")
    assert cli("backups", "save", APP) == 0
    data(APP).write_text("v2")
    data(APP, "newer.txt").write_text("added later")
    env.write_text("ADMIN_TOKEN=new\nDATA_ROOT=../../service_data/data/vaultwarden\n")
    assert cli("backups", "restore", APP, "--yes") == 0
    assert data(APP).read_text() == "v1" and not data(APP, "newer.txt").exists()
    assert "ADMIN_TOKEN=old" in env.read_text(), "its data only opens with the settings it was saved with"
    replaced = next(s for s in drive.saved if store.TAG_BEFORE_RESTORE in s["tags"])
    assert replaced["files"][f"/apps/{APP}/folders/DATA_ROOT"]["newer.txt"] == b"added later"


def test_restore_changes_nothing_when_the_current_state_cant_be_saved(drive, cli):
    data(APP).write_text("v1")
    cli("backups", "save", APP)
    data(APP).write_text("v2")
    drive.running.add(APP)
    drive.restic_exit["backup"] = 1
    assert cli("backups", "restore", APP, "--yes") == 1
    assert data(APP).read_text() == "v2" and APP in drive.running
    assert not [e for e in drive.events if e[:2] == ("restic", "restore")]


def test_restore_twice_still_picks_the_saved_copy(drive, cli):
    # The copy of what a restore replaced is newer than the save: it must never become "the newest".
    data(APP).write_text("good")
    cli("backups", "save", APP)
    data(APP).write_text("broken")
    cli("backups", "restore", APP, "--yes")
    cli("backups", "restore", APP, "--yes")
    assert data(APP).read_text() == "good"


def test_restore_on_a_new_machine_uses_its_folders_and_starts_what_ran(drive, cli, monkeypatch, tmp_path):
    data(APP).write_text("v1")
    settings(APP, "ADMIN_TOKEN=t\n")
    drive.running.add(APP)
    cli("backups", "save", APP)
    drive.running.clear()
    monkeypatch.setattr(hs, "SERVICE_DATA_ROOT", tmp_path / "other" / "data")
    monkeypatch.setattr(hs, "CONFIG_ROOT", tmp_path / "other-repo")
    assert cli("backups", "restore", "all", "--yes") == 0
    assert (tmp_path / "other" / "data" / APP / "db.sqlite3").read_text() == "v1"
    assert (tmp_path / "other-repo" / "services" / APP / ".env").read_text() == "ADMIN_TOKEN=t\n"
    assert APP in drive.running


def test_restore_asks_first(drive, cli):
    data(APP).write_text("v1")
    cli("backups", "save", APP)
    data(APP).write_text("v2")
    assert cli("backups", "restore", APP) == 1, "no terminal and no --yes: refuse"
    assert data(APP).read_text() == "v2"


def test_the_other_machines_drive_falls_back_to_the_automatic_folder(fake):
    saved = b"A=1\nUPLOAD_LOCATION=/mnt/only-there/photos\n"
    text = hs._localised_env("immich", saved).decode()
    assert "A=1" in text and "/mnt/only-there" not in text


# ── Status ──

def test_status_says_whether_a_reset_is_safe(drive, cli, capsys, monkeypatch):
    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 12, 31, 12, tzinfo=UTC)
    monkeypatch.setattr(hs, "datetime", Clock)
    data(APP).write_text("v1")
    cli("backups")
    assert f"never saved: {APP}" in capsys.readouterr().out
    cli("backups", "save")
    capsys.readouterr()
    assert cli("backups") == 0
    out = capsys.readouterr().out
    assert "Every app was saved in the last 24 hours" in out and "Not ready" not in out


# ── store.py ──

def test_password_is_easy_to_write_down_and_long_enough():
    pw = store.new_password()
    assert len(pw.replace("-", "")) == 24 and not set(pw) & set("0o1li")
    assert pw != store.new_password()


def test_manifest_round_trip_and_newer_format():
    m = store.Manifest(service="a", running=True, volumes=("a_db",), folders={"DATA_ROOT": "/x"}, shared_db=True)
    assert store.manifest_from_json(m.to_json()) == m
    with pytest.raises(store.StoreError, match="newer version"):
        store.manifest_from_json(m.to_json().replace('"format": 1', '"format": 2'))
    with pytest.raises(store.StoreError):
        store.manifest_from_json(b"")


def test_each_app_has_its_own_path_in_the_drive():
    # One shared path would compare Immich with whatever was saved last, and read every photo again each night.
    assert store.backup_args("immich")[-1] != store.backup_args("vaultwarden")[-1]


def test_find_by_day_or_id():
    snaps = store.parse_snapshots(json.dumps([
        {"id": "aaaa1111", "time": "2026-12-30T12:00:00Z", "tags": ["app:x"]},
        {"id": "bbbb2222", "time": "2026-12-31T12:00:00.123456789+00:00", "tags": ["app:x"]},
        {"id": "cccc3333", "time": "2026-12-31T12:30:00Z", "tags": ["app:x", "early"]},
        {"id": "dddd4444", "time": "2026-12-31T12:30:00Z", "tags": None}]))
    assert store.find(snaps, "x", "2026-12-30").id == "aaaa1111"
    assert store.find(snaps, "x", "bbbb").id == "bbbb2222"
    assert store.find(snaps, "x", "cccc") is None and store.find(snaps, "x", "2020-01-01") is None
    assert store.newest(snaps, "x").id == "bbbb2222" and len(snaps) == 3


def test_external_drives_reads_names_with_spaces():
    text = "/dev/sdb1 /run/media/me/My\\040Passport exfat rw 0 0\n/dev/nvme0n1p3 / btrfs rw 0 0\ntmpfs /mnt/x tmpfs rw 0 0\n"
    assert store.external_drives(text) == ["/run/media/me/My Passport"]


# ── The web page, the nightly run, a new machine ──

def test_only_backrest_gets_the_key_to_every_backup(drive):
    assert hs.compose_env("backrest")["BACKUP_STORE_PASSWORD"] == "pw"
    assert "BACKUP_STORE_PASSWORD" not in hs.compose_env("immich")


def test_backrest_does_not_start_without_the_drive(fake, cli, capsys):
    assert cli("prod", "up", "backrest") == 1
    assert "backups setup" in capsys.readouterr().out and ("up", "backrest") not in fake.events


@pytest.fixture
def local_snapshots(monkeypatch):
    calls = []
    monkeypatch.setattr(hs.subprocess, "run", lambda cmd, **k: calls.append(cmd[2:]) or hs.subprocess.CompletedProcess(cmd, 0))
    return calls


def test_nightly_uses_the_drive_when_it_is_there(drive, cli, local_snapshots):
    data(APP).write_text("v1")
    assert cli("backups", "nightly") == 0
    assert any(f"app:{APP}" in s["tags"] for s in drive.saved)


@pytest.mark.parametrize(("days_ago", "code"), [(1, 0), (4, 1), (None, 1)])
def test_nightly_without_the_drive_snapshots_locally_and_alerts_when_too_old(drive, cli, local_snapshots, days_ago, code):
    (hs.BACKUP_STORE / "restic" / "config").unlink()
    hs.BACKUP_ROOT.mkdir(parents=True, exist_ok=True)
    if days_ago is not None:
        marker = hs.BACKUP_ROOT / hs.LAST_STORE_RUN
        marker.touch()
        then = datetime.now(UTC).timestamp() - days_ago * 86400
        os.utime(marker, (then, then))
    assert cli("backups", "nightly") == code
    assert [c[1:] for c in local_snapshots] == [["backup", "running", "--no-wg"]]


def test_server_settings_come_back_without_the_old_machines_folders(drive, cli):
    hs.CONFIG_ROOT.mkdir(exist_ok=True)
    root = hs.CONFIG_ROOT / ".env"
    meta = {"manifest.json": b"", "config/.env": b"DOMAIN=home.test\nDATA_DIR=/mnt/old\nBACKUP_STORE=/mnt/old-usb\n"}
    root.write_text("DOMAIN=yourdomain.com\nDATA_DIR=/new\nBACKUP_STORE=/new-usb\n")
    def read(path):
        return dict(line.split("=", 1) for line in path.read_text().splitlines())
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(hs, "load_env_file", read)  # the fixture's reads .env.example instead
        mp.setattr(hs, "BASE_DIR", hs.CONFIG_ROOT)
        mp.setattr(hs, "store_snapshots", lambda: [store.Snapshot(id="a", time=datetime.now(UTC), app=store.HOST_APP,
                                                                 tags=(f"app:{store.HOST_APP}",), size=1)])
        mp.setattr(hs, "_meta_files", lambda *a: meta)
        hs.BACKUP_ROOT.mkdir(parents=True, exist_ok=True)
        assert cli("backups", "restore-server") == 0
    got = read(root)
    assert (got["DOMAIN"], got["DATA_DIR"], got["BACKUP_STORE"]) == ("home.test", "/new", "/new-usb")


def test_the_restic_image_has_its_full_name():
    # Podman refuses a short name ("restic/restic") when there is no terminal to ask in, such as the nightly run.
    assert store.IMAGE.startswith("docker.io/")
