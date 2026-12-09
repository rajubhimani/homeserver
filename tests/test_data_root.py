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
