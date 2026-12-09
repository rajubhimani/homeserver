"""DATA_ROOT resolution: a custom DATA_ROOT in services/<svc>/.env wins,
otherwise (or when it points at the default spot) the automatic
SERVICE_DATA_ROOT/<svc>. And 'up' creates it as the host user, so Docker
never creates it (or service_data/ above it) root-owned."""

from __future__ import annotations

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


def test_backup_root_default_when_unset_or_empty():
    default = hs.DATA_DIR / "backup"
    assert hs.backup_root_from({}) == default
    assert hs.backup_root_from({"BACKUP_ROOT": "  "}) == default


def test_backup_root_absolute_relative_and_home(monkeypatch, tmp_path):
    assert hs.backup_root_from({"BACKUP_ROOT": str(tmp_path / "bk")}) == tmp_path / "bk"
    assert hs.backup_root_from({"BACKUP_ROOT": "../bk"}) == hs.BASE_DIR.parent / "bk"
    monkeypatch.setenv("HOME", str(tmp_path))
    assert hs.backup_root_from({"BACKUP_ROOT": "~/bk"}) == tmp_path / "bk"


def test_snapshots_go_to_backup_root(fake, cli):
    folder = hs.data_root_for("firefly")
    folder.mkdir(parents=True)
    (folder / "x").write_text("x")
    cli("dev", "backup", "firefly")
    assert hs.list_snapshots("firefly")
    assert hs.list_snapshots("firefly")[-1].parent == hs.BACKUP_ROOT / "firefly"


# ── DATA_DIR / MEDIA_DIR (root .env) ──

def test_root_path_default_absolute_relative_and_home(monkeypatch, tmp_path):
    default = tmp_path / "default"
    assert hs.root_path({}, "DATA_DIR", default) == default
    assert hs.root_path({"DATA_DIR": " "}, "DATA_DIR", default) == default
    assert hs.root_path({"DATA_DIR": str(tmp_path / "d")}, "DATA_DIR", default) == tmp_path / "d"
    assert hs.root_path({"DATA_DIR": "../d"}, "DATA_DIR", default) == hs.BASE_DIR.parent / "d"
    monkeypatch.setenv("HOME", str(tmp_path))
    assert hs.root_path({"DATA_DIR": "~/d"}, "DATA_DIR", default) == tmp_path / "d"


def test_empty_root_env_keeps_todays_layout():
    # A fresh clone (no DATA_DIR/MEDIA_DIR) must behave exactly as before they existed.
    data = hs.root_path({}, "DATA_DIR", hs.LEGACY_DATA_DIR)
    assert data == hs.BASE_DIR / "service_data"
    assert hs.root_path({}, "MEDIA_DIR", data / "media") == hs.BASE_DIR / "service_data" / "media"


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
