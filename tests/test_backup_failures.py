"""A backup that fails must look like one: no ✔, a non-zero exit (the nightly timer alerts on it), no pruning
of the good snapshots, and nothing that restore or reset could mistake for a complete snapshot. Before this,
a failed folder tar printed success, every failure exited 0, the old snapshots were pruned anyway, and reset
only checked archive *names* — which a failed tar used to leave behind half-written."""

from __future__ import annotations

from pathlib import Path

import homeserver as hs

STAMPS = [f"20260101-00000{i}" for i in range(10)]


def daily():
    return next(s for s in hs.SERVICES_DAILY if not hs.shared_db_creds(s))


def seed(fake, svc):
    fake.volumes.add(f"{svc}_data")
    (hs.SERVICE_DATA_ROOT / svc).mkdir(parents=True, exist_ok=True)
    (hs.SERVICE_DATA_ROOT / svc / "keep.txt").write_text("x")
    fake.running.add(svc)


def clock(monkeypatch):
    it = iter(STAMPS)
    monkeypatch.setattr(hs.time, "strftime", lambda fmt: next(it))


def half_written(dest_dir, archive_name, *_):
    """The worst case a broken tar could leave: a partial file under the final name, then failure."""
    (Path(dest_dir) / archive_name).write_bytes(b"trunc")
    return False


def test_failed_volume_tar_exits_1_sets_the_snapshot_aside_and_prunes_nothing(fake, cli, monkeypatch):
    svc = daily()
    seed(fake, svc)
    clock(monkeypatch)
    monkeypatch.setattr(hs, "BACKUP_RETENTION", 2)
    assert cli("prod", "backup", svc) == 0
    assert cli("prod", "backup", svc) == 0
    good = [p.name for p in hs.list_snapshots(svc)]
    monkeypatch.setattr(fake, "tar_volume_to", lambda v, d, n: half_written(d, n))
    assert cli("prod", "backup", svc) == 1, "a failed backup must exit non-zero"
    assert [p.name for p in hs.list_snapshots(svc)] == good, "good snapshots must survive a failed one"
    assert (hs.BACKUP_ROOT / svc / f"failed-{STAMPS[2]}").is_dir(), "the incomplete one is kept aside, not deleted"


def test_failed_folder_tar_is_a_failure_too(fake, cli, monkeypatch):
    # It used to print "✔ service_data -> ..." whatever tar_dir_to returned.
    svc = daily()
    seed(fake, svc)
    monkeypatch.setattr(fake, "tar_dir_to", lambda h, d, n: False)
    assert cli("prod", "backup", svc) == 1
    assert not hs.list_snapshots(svc)


def test_backup_still_restarts_a_running_service_after_a_failure(fake, cli, monkeypatch):
    svc = daily()
    seed(fake, svc)
    monkeypatch.setattr(fake, "tar_volume_to", lambda v, d, n: False)
    cli("prod", "backup", svc)
    assert svc in fake.running


def test_reset_deletes_nothing_when_a_tar_left_a_half_written_archive(fake, cli, monkeypatch):
    svc = daily()
    seed(fake, svc)
    monkeypatch.setattr(fake, "tar_volume_to", lambda v, d, n: half_written(d, n))
    assert cli("prod", "reset", svc, "-y") == 1
    assert f"{svc}_data" in fake.volumes
    assert (hs.SERVICE_DATA_ROOT / svc / "keep.txt").exists()
    assert not hs.list_reset_backups(svc)


def test_restore_overwrites_nothing_when_the_safety_snapshot_fails(fake, cli, monkeypatch):
    svc = daily()
    seed(fake, svc)
    clock(monkeypatch)
    assert cli("prod", "backup", svc) == 0           # a good snapshot to restore from
    fake.running.add(svc)
    monkeypatch.setattr(fake, "tar_volume_to", lambda v, d, n: False)
    fake.events.clear()
    assert cli("prod", "restore", svc, "-y") == 1
    assert not [e for e in fake.events if e[0].startswith("untar")], "nothing may be overwritten"
    assert svc in fake.running, "the service is started again as it was"


def test_down_reports_a_failed_snapshot(fake, cli, monkeypatch):
    svc = daily()
    seed(fake, svc)
    monkeypatch.setattr(fake, "tar_volume_to", lambda v, d, n: False)
    assert cli("prod", "down", svc) == 1
    assert svc not in fake.running, "the stop itself still happens"


def test_retention_zero_keeps_the_snapshot_just_taken(fake, cli, monkeypatch):
    svc = daily()
    seed(fake, svc)
    clock(monkeypatch)
    monkeypatch.setattr(hs, "BACKUP_RETENTION", 0)
    cli("prod", "backup", svc)
    cli("prod", "backup", svc)
    assert [p.name for p in hs.list_snapshots(svc)] == [STAMPS[1]]


def test_successful_backup_exits_0(fake, cli):
    svc = daily()
    seed(fake, svc)
    assert cli("prod", "backup", svc) == 0
    assert len(hs.list_snapshots(svc)) == 1


def test_archives_get_their_name_only_after_a_good_read_back():
    cmd = hs.tar_to_backup_cmd("v_1.tar.gz")
    assert cmd.index("tar czf '/backup/v_1.tar.gz.part'") < cmd.index("gzip -t") < cmd.index("mv ")
    assert "rm -f '/backup/v_1.tar.gz.part'; exit 1" in cmd


def test_archives_are_private_before_they_get_their_name():
    # Data archives hold database files and secrets: mode 600, owned by the snapshot folder's owner (the host
    # user), set before the rename so no complete archive is ever world-readable.
    cmd = hs.tar_to_backup_cmd("v_1.tar.gz")
    assert cmd.startswith("umask 077 && ")
    assert cmd.index("gzip -t") < cmd.index("stat -c %u:%g '/backup'") < cmd.index("chmod 600") < cmd.index("mv ")


def test_write_private_is_owner_only_even_over_an_existing_file(tmp_path):
    dump = tmp_path / "app.dump"
    dump.write_bytes(b"old")
    dump.chmod(0o644)
    hs.write_private(dump, b"pg_dump output")
    assert dump.read_bytes() == b"pg_dump output"
    assert dump.stat().st_mode & 0o777 == 0o600


def test_retention_minus_one_still_keeps_everything(fake, cli, monkeypatch):
    svc = daily()
    seed(fake, svc)
    clock(monkeypatch)
    monkeypatch.setattr(hs, "BACKUP_RETENTION", -1)
    for _ in range(3):
        cli("prod", "backup", svc)
    assert len(hs.list_snapshots(svc)) == 3
