"""The settings writer: a .env from every .env.example passes its own checks, except values only the user has."""

from __future__ import annotations

import stat
from pathlib import Path

import pytest

import homeserver as hs

EXAMPLES = sorted(hs.SERVICES_DIR.glob("*/.env.example"))
ROOT_ENV = {"DOMAIN": "home.test", "DATA_DIR": "/srv/data"}


@pytest.mark.parametrize("example", EXAMPLES, ids=lambda p: p.parent.name)
def test_written_env_passes_its_checks(example: Path, tmp_path: Path):
    service = example.parent.name
    text, report = hs.draft_env(service, example, None, ROOT_ENV)
    env = tmp_path / ".env"
    env.write_text(text, encoding="utf-8")
    errors, _ = hs.env_file_problems(env, example, service)
    left = {k for k, _ in report.to_fill}
    schema = hs.env_schema(example)
    unexpected = [e for e in errors if e.split(" ", 1)[0] not in left]
    assert not unexpected, f"{service}: {unexpected}"
    assert all(schema[k].ask is not None or "worked out" in how for k, how in report.to_fill)
    settings = "\n".join(x for x in text.splitlines() if not x.lstrip().startswith("#")).lower()
    assert "yourdomain" not in settings and "example.com" not in settings


def test_secrets_are_unique_per_file():
    example = hs.SERVICES_DIR / "paperless" / ".env.example"
    a, _ = hs.draft_env("paperless", example, None, ROOT_ENV)
    b, _ = hs.draft_env("paperless", example, None, ROOT_ENV)
    key = "PAPERLESS_SECRET_KEY="
    line = lambda t: next(x for x in t.splitlines() if x.startswith(key))  # noqa: E731
    assert line(a) != line(b)


def test_existing_values_are_kept_and_only_missing_keys_added():
    example = hs.SERVICES_DIR / "paperless" / ".env.example"
    full = hs.env_schema(example)
    existing = {k: "kept-value-123456789012345678901234567890" for k in list(full)[:-1]}
    last = list(full)[-1]
    text, report = hs.draft_env("paperless", example, existing, ROOT_ENV)
    assert report.added == [last]
    assert "kept-value" not in text
    assert text.count("=") == 1


def test_choice_overrides_and_answers():
    example = hs.SERVICES_DIR / "open-webui" / ".env.example"
    text, _ = hs.draft_env("open-webui", example, None, ROOT_ENV, overrides={"OLLAMA_BASE_URL": "http://ollama:11434"})
    assert "OLLAMA_BASE_URL=http://ollama:11434" in text
    cf = hs.SERVICES_DIR / "cloudflared" / ".env.example"
    text, report = hs.draft_env("cloudflared", cf, None, ROOT_ENV, answers={"TUNNEL_TOKEN": "t" * 120})
    assert "TUNNEL_TOKEN=" + "t" * 120 in text and report.to_fill == []


def test_write_service_env_never_overwrites(tmp_path, monkeypatch):
    svc = tmp_path / "services" / "demo"
    svc.mkdir(parents=True)
    (svc / ".env.example").write_text("# @check required min-len=32\nSECRET=change_me\nNEW=1\n", encoding="utf-8")
    (svc / ".env").write_text("SECRET=mine\n", encoding="utf-8")
    monkeypatch.setattr(hs, "SERVICES_DIR", tmp_path / "services")
    report = hs.write_service_env("demo")
    assert report is not None and report.added == ["NEW"]
    text = (svc / ".env").read_text(encoding="utf-8")
    assert text.startswith("SECRET=mine\n") and text.rstrip().endswith("NEW=1")
    assert stat.S_IMODE((svc / ".env").stat().st_mode) == 0o600


def test_ask_tag_parsed(tmp_path):
    ex = tmp_path / ".env.example"
    ex.write_text("# @ask later make it in the UI\n# @check min-len=8\nTOKEN=\n\nPLAIN=1\n", encoding="utf-8")
    schema = hs.env_schema(ex)
    assert schema["TOKEN"].ask == "later make it in the UI" and schema["TOKEN"].ask_later
    assert schema["PLAIN"].ask is None
