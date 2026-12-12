"""DATA_ROOT resolution: a custom DATA_ROOT in services/<svc>/.env wins,
otherwise (or when it points at the default spot) the automatic
SERVICE_DATA_ROOT/<svc>. And 'up' creates it as the host user, so Docker
never creates it (or service_data/ above it) root-owned."""

from __future__ import annotations

import pytest

import homeserver as hs


def with_env(monkeypatch, value):
    monkeypatch.setattr(hs, "load_env_file", lambda path: {} if value is None else {"DATA_ROOT": value})


def test_unset_uses_auto_path(monkeypatch):
    with_env(monkeypatch, None)
    assert hs.data_root_for("firefly") == hs.SERVICE_DATA_ROOT / "firefly"


def test_empty_uses_auto_path(monkeypatch):
    with_env(monkeypatch, "")
    assert hs.data_root_for("firefly") == hs.SERVICE_DATA_ROOT / "firefly"


def test_env_example_default_uses_auto_path(monkeypatch, tmp_path):
    # ../../service_data/data/<svc> is the default spot: keep following
    # SERVICE_DATA_ROOT, so moving that (or the tests' tmp_path) still works.
    monkeypatch.setattr(hs, "SERVICE_DATA_ROOT", tmp_path)
    with_env(monkeypatch, "../../service_data/data/firefly")
    assert hs.data_root_for("firefly") == tmp_path / "firefly"


def test_absolute_path_wins(monkeypatch, tmp_path):
    with_env(monkeypatch, str(tmp_path / "ff"))
    assert hs.data_root_for("firefly") == tmp_path / "ff"


def test_relative_path_is_from_the_service_folder(monkeypatch):
    with_env(monkeypatch, "../../../elsewhere/firefly")
    assert hs.data_root_for("firefly") == hs.BASE_DIR.parent / "elsewhere" / "firefly"


def test_home_is_expanded(monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))
    with_env(monkeypatch, "~/data/firefly")
    assert hs.data_root_for("firefly") == tmp_path / "data" / "firefly"


def test_compose_gets_the_resolved_path(monkeypatch, tmp_path):
    with_env(monkeypatch, str(tmp_path / "ff"))
    assert hs.compose_env("firefly")["DATA_ROOT"] == str(tmp_path / "ff")


def test_up_creates_data_root_before_compose(fake, cli):
    folder = hs.data_root_for("firefly")
    assert not folder.exists()
    cli("dev", "up", "firefly")
    assert folder.is_dir()


def test_backup_root_is_never_guessed():
    # Set by the user or not at all (decided 2026-12-10): no fallback to DATA_DIR/backup.
    assert hs.root_path({}, "BACKUP_ROOT") is None
    assert hs.root_path({"BACKUP_ROOT": "  "}, "BACKUP_ROOT") is None


def test_backup_root_absolute_relative_and_home(monkeypatch, tmp_path):
    assert hs.root_path({"BACKUP_ROOT": str(tmp_path / "bk")}, "BACKUP_ROOT") == tmp_path / "bk"
    assert hs.root_path({"BACKUP_ROOT": "../bk"}, "BACKUP_ROOT") == hs.BASE_DIR.parent / "bk"
    monkeypatch.setenv("HOME", str(tmp_path))
    assert hs.root_path({"BACKUP_ROOT": "~/bk"}, "BACKUP_ROOT") == tmp_path / "bk"


def test_snapshots_go_to_backup_root(fake, cli):
    folder = hs.data_root_for("firefly")
    folder.mkdir(parents=True)
    (folder / "x").write_text("x")
    cli("dev", "backup", "firefly")
    assert hs.list_snapshots("firefly")
    assert hs.list_snapshots("firefly")[-1].parent == hs.BACKUP_ROOT / "firefly"


# ── DATA_DIR / MEDIA_DIR (root .env) ──

def test_root_path_unset_absolute_relative_and_home(monkeypatch, tmp_path):
    assert hs.root_path({}, "DATA_DIR") is None
    assert hs.root_path({"DATA_DIR": " "}, "DATA_DIR") is None
    assert hs.root_path({"DATA_DIR": str(tmp_path / "d")}, "DATA_DIR") == tmp_path / "d"
    assert hs.root_path({"DATA_DIR": "../d"}, "DATA_DIR") == hs.BASE_DIR.parent / "d"
    monkeypatch.setenv("HOME", str(tmp_path))
    assert hs.root_path({"DATA_DIR": "~/d"}, "DATA_DIR") == tmp_path / "d"


def test_env_example_defaults_follow_data_dir_and_media_dir(fake):
    # fake: DATA_DIR = tmp, MEDIA_DIR = tmp/media, services read their .env.example.
    assert hs.service_path("immich", "UPLOAD_LOCATION") == hs.MEDIA_DIR / "immich"
    assert hs.service_path("jellyfin", "MEDIA_ROOT") == hs.MEDIA_DIR / "jellyfin"
    assert hs.service_path("jellyfin", "METADATA_ROOT") == hs.DATA_DIR / "cache" / "jellyfin" / "metadata"
    assert hs.service_path("ollama", "MODELS_ROOT") == hs.DATA_DIR / "cache" / "ollama"
    assert hs.data_root_for("firefly") == hs.SERVICE_DATA_ROOT / "firefly"


def test_media_dir_can_live_apart_from_data_dir(fake, monkeypatch, tmp_path):
    monkeypatch.setattr(hs, "MEDIA_DIR", tmp_path / "other-disk")
    assert hs.service_path("immich", "UPLOAD_LOCATION") == tmp_path / "other-disk" / "immich"
    assert hs.data_root_for("immich") == hs.SERVICE_DATA_ROOT / "immich"


def test_custom_service_path_wins_over_media_dir(monkeypatch, tmp_path):
    monkeypatch.setattr(hs, "load_env_file", lambda path: {"UPLOAD_LOCATION": str(tmp_path / "photos")})
    assert hs.service_path("immich", "UPLOAD_LOCATION") == tmp_path / "photos"


def test_managed_keys_are_the_service_data_paths(fake):
    keys = hs.managed_path_keys("jellyfin")
    assert {"DATA_ROOT", "MEDIA_ROOT", "METADATA_ROOT"} <= set(keys)
    assert "JELLYFIN_CACHE_DIR" not in keys  # a path inside the container, not on the host
    assert "WORKSPACE_ROOT" not in hs.managed_path_keys("code-server")  # the repo, not service data


def test_compose_gets_every_resolved_path(fake):
    env = hs.compose_env("jellyfin")
    assert env["MEDIA_ROOT"] == str(hs.MEDIA_DIR / "jellyfin")
    assert env["METADATA_ROOT"] == str(hs.DATA_DIR / "cache" / "jellyfin" / "metadata")
    assert env["DATA_DIR"] == str(hs.DATA_DIR)
    # Dockge needs the same absolute path on both sides of its mount.
    assert hs.compose_env("dockge")["DOCKGE_STACKS_DIR"] == str(hs.DATA_DIR / "stacks" / "dockge")


def test_up_creates_the_other_path_folders_too(fake, cli):
    cli("dev", "up", "jellyfin")
    assert (hs.MEDIA_DIR / "jellyfin").is_dir()
    assert (hs.DATA_DIR / "cache" / "jellyfin" / "metadata").is_dir()


def test_host_mounts_from_fstab(fake, monkeypatch, tmp_path):
    monkeypatch.setattr(hs, "BASE_DIR", tmp_path / "repo")
    monkeypatch.setattr(hs, "DATA_DIR", tmp_path / "hdd" / "homeserver")
    monkeypatch.setattr(hs, "BACKUP_ROOT", tmp_path / "hdd" / "homeserver" / "backup")
    monkeypatch.setattr(hs, "MEDIA_DIR", tmp_path / "media")
    monkeypatch.setattr(hs, "SERVICES_DIR", tmp_path / "no-services")
    (tmp_path / "no-services").mkdir()
    monkeypatch.setattr(hs, "fstab_mountpoints", lambda: [str(tmp_path / "media"), str(tmp_path / "hdd")])
    assert hs.host_mounts() == ([str(tmp_path / "hdd")], [str(tmp_path / "media")])


def test_host_mounts_empty_on_a_single_disk(fake, monkeypatch):
    monkeypatch.setattr(hs, "fstab_mountpoints", lambda: [])
    assert hs.host_mounts() == ([], [])


# ── no guessed paths: DATA_DIR, MEDIA_DIR and BACKUP_ROOT are set by the user (decided 2026-12-10) ──
# A missing root .env once sent restore-host-config to the repo's service_data/, where it reported "no snapshot"
# instead of "location unknown". Nothing is guessed now: a command that needs an unset path stops and names it.

PATHS = ("DATA_DIR", "MEDIA_DIR", "BACKUP_ROOT")


def unset(monkeypatch, *keys):
    for k in keys:
        monkeypatch.setattr(hs, k, None)


@pytest.mark.parametrize("key", PATHS)
def test_a_data_command_refuses_to_run_without_each_path(fake, cli, monkeypatch, capsys, key):
    unset(monkeypatch, key)
    assert cli("prod", "up", "firefly") == 1
    assert key in capsys.readouterr().out
    assert not [e for e in fake.events if e[0] == "up"], "nothing started"


def test_the_error_names_every_missing_path_and_the_way_back(fake, cli, monkeypatch, capsys):
    unset(monkeypatch, *PATHS)
    assert cli("prod", "backup", "running") == 1
    out = capsys.readouterr().out
    assert all(k in out for k in PATHS)
    assert "restore-host-config --from" in out


def test_commands_that_touch_no_data_still_work_without_paths(fake, monkeypatch):
    unset(monkeypatch, *PATHS)
    monkeypatch.setattr(hs.sys, "argv", ["homeserver.py", "list", "up"])
    assert hs.main() == 0


def test_paths_reports_what_is_not_set(fake, monkeypatch, capsys):
    unset(monkeypatch, "MEDIA_DIR")
    monkeypatch.setattr(hs, "host_mounts", lambda: ([], []))
    monkeypatch.setattr(hs.sys, "argv", ["homeserver.py", "paths"])
    assert hs.main() == 1
    line = next(ln for ln in capsys.readouterr().out.splitlines() if ln.startswith("MEDIA_DIR"))
    assert "not set" in line


def test_paths_mounts_refuses_without_paths(fake, monkeypatch):
    # make host-setup asks this for the drives; an empty answer would silently skip the boot ordering.
    unset(monkeypatch, "DATA_DIR")
    monkeypatch.setattr(hs.sys, "argv", ["homeserver.py", "paths", "--mounts", "data"])
    assert hs.main() == 1


def test_archive_refuses_without_paths(fake, monkeypatch, tmp_path):
    unset(monkeypatch, "BACKUP_ROOT")
    monkeypatch.setattr(hs.sys, "argv", ["homeserver.py", "archive", str(tmp_path)])
    assert hs.main() == 1


def test_require_path_stops_a_tool_that_needs_an_unset_one(monkeypatch):
    # kubernetes/cluster.py and to_docker.py read BACKUP_ROOT through this.
    unset(monkeypatch, "BACKUP_ROOT")
    with pytest.raises(SystemExit, match="BACKUP_ROOT"):
        hs.require_path("BACKUP_ROOT")


def test_up_creates_folders_mounted_below_a_path_setting(fake, cli):
    # code-server mounts ${DATA_ROOT}/home: Docker created it root-owned and the editor (uid 1000) crash-looped
    # on "mkdir /home/coder/.config: permission denied". 'up' now creates it as the host user first.
    cli("dev", "up", "code-server")
    assert (hs.data_root_for("code-server") / "home").is_dir()


def test_up_leaves_file_mounts_to_the_user(fake, cli):
    # documenso mounts ${DATA_ROOT}/cert.p12, a file the user provides: a folder by that name would block it.
    cli("dev", "up", "documenso")
    assert not (hs.data_root_for("documenso") / "cert.p12").exists()
