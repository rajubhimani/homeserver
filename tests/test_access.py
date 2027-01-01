"""ACCESS (root .env): who can reach the server. local = this machine only, internet = through the domain."""

from __future__ import annotations

import json
import re
import shutil
import socket
import subprocess
import sys
from collections import Counter
from pathlib import Path

import pytest

import homeserver as hs

REPO = Path(__file__).resolve().parents[1]
RUN = subprocess.run  # the real one: the fake backend's fixture blocks subprocess for the code under test
PROBE = """
import json, homeserver as h
print(json.dumps({
    "domain": h.DOMAIN, "scheme": h.URL_SCHEME, "port": h.PROXY_PORT, "url_port": h.URL_PORT, "wg": h.WG_TUNNEL,
    "env": h.HOMESERVER_ENV_DEFAULT, "min": h.SERVICES_MIN, "manual": h.SERVICES_MANUAL,
    "urls": h.shortcut_urls(), "dev_files": [f.name for f in h.compose_files("nginx-plain", "dev")],
}))
"""


@pytest.fixture
def settings(tmp_path):
    """homeserver.py's settings as a fresh process works them out from a given root .env."""
    for name in ("homeserver.py", "stack.py", "store.py", "services.json", "setup.json"):
        shutil.copy(REPO / name, tmp_path / name)
    (tmp_path / "services").symlink_to(REPO / "services")

    def load(**root_env: str) -> dict:
        lines = {"DATA_DIR": str(tmp_path / "d"), "MEDIA_DIR": str(tmp_path / "m"), "BACKUP_ROOT": str(tmp_path / "b"),
                 **root_env}
        (tmp_path / ".env").write_text("".join(f"{k}={v}\n" for k, v in lines.items()), encoding="utf-8")
        probe = PROBE.replace("h.compose_files(", "(setattr(h, '_without_tunnel_ports', lambda *a: None), h.compose_files)[1](")
        proc = RUN([sys.executable, "-c", probe], cwd=tmp_path, capture_output=True, text=True, timeout=30)
        if proc.returncode:
            raise ValueError(proc.stderr)
        return json.loads(proc.stdout.splitlines()[-1])

    return load


def test_local_needs_no_domain_and_stays_on_this_machine(settings):
    s = settings(ACCESS="local", DOMAIN="home.test", WG_TUNNEL="on", HOMESERVER_ENV="dev")
    assert s["min"] == ["nginx-plain", "landing"]
    assert {"cloudflared", "acme", "wg-easy"} <= set(s["manual"])
    assert (s["domain"], s["scheme"], s["port"], s["url_port"]) == ("localhost", "http", "80", "")
    assert s["env"] == "prod" and s["wg"] is False
    # even a typed 'dev' gets the 127.0.0.1 ports
    assert "compose.prod.yml" in s["dev_files"] and "compose.dev.yml" not in s["dev_files"]


@pytest.mark.parametrize("extra", [{}, {"ACCESS": "internet"}])
def test_internet_is_what_installs_without_the_setting_keep(settings, extra):
    s = settings(DOMAIN="home.test", **extra)
    assert set(s["min"]) == {"cloudflared", "acme", "nginx-plain", "landing"}
    assert (s["domain"], s["scheme"], s["port"], s["url_port"]) == ("home.test", "https", "8180", "")
    assert s["env"] == "dev" and s["wg"] is True and "compose.dev.yml" in s["dev_files"]
    assert s["urls"]["immich"] == "https://immich.home.test/"


def test_another_local_port_is_in_every_address(settings):
    s = settings(ACCESS="local", PROXY_PORT="8180")
    assert s["urls"]["photos"] == s["urls"]["immich"] == "http://immich.localhost:8180/"
    assert s["urls"]["firefox"] == "http://browser.localhost:8180/firefox/"


@pytest.mark.parametrize("bad", [{"ACCESS": "moon"}, {"PROXY_PORT": "web"}, {"PROXY_PORT": "70000"}])
def test_bad_values_stop_with_the_setting_named(settings, bad):
    with pytest.raises(ValueError, match=next(iter(bad))):
        settings(**bad)


def test_shortcut_names_are_unique_and_safe():
    apps = [s for s in hs._SERVICES_DATA["services"] if s.get("category")]
    names = Counter(n for s in apps for n in (s["slug"], *s.get("shortcuts", ())))
    assert not [n for n, count in names.items() if count > 1]
    assert all(re.fullmatch(r"[a-z0-9-]+", n) for n in names)


def test_shortcuts_file(fake, monkeypatch):
    path = hs.data_root_for("nginx-plain") / "shortcuts" / "shortcuts.map"
    monkeypatch.setattr(hs, "LOCAL_ACCESS", False)
    hs.write_shortcuts()
    assert "default " not in path.read_text()  # the bare domain keeps its own redirect
    monkeypatch.setattr(hs, "LOCAL_ACCESS", True)
    hs.write_shortcuts()
    text = path.read_text()
    assert text.count("default ") == 1 and "//status." in text and '"~*^/immich/?$"' in text


def test_a_busy_local_port_stops_the_proxy_and_kills_nothing(fake, monkeypatch):
    monkeypatch.setattr(hs, "config_ready", lambda service, env: True)
    monkeypatch.setattr(hs, "LOCAL_ACCESS", True)
    with socket.create_server(("127.0.0.1", 0)) as server:
        monkeypatch.setattr(hs, "PROXY_PORT", str(server.getsockname()[1]))
        assert hs.do_up("nginx-plain", "prod", None) is False
    assert "nginx-plain" not in fake.running


def test_setup_answers_set_access():
    reach = hs.stacklib.Reach
    for reaches, access in (([reach.HOME], "local"), ([reach.DOMAIN], "internet"), ([reach.HOME, reach.VPN], "internet")):
        assert hs.reach_env(hs.stacklib.Stack(reach=reaches))["ACCESS"] == access


def test_local_ignores_the_example_domain(tmp_path, monkeypatch):
    (tmp_path / ".env.example").write_text("DOMAIN=yourdomain.com\n")
    (tmp_path / ".env").write_text("DOMAIN=yourdomain.com\n")
    monkeypatch.setattr(hs, "BASE_DIR", tmp_path)
    for local in (True, False):
        monkeypatch.setattr(hs, "LOCAL_ACCESS", local)
        assert bool(hs.root_config_problems()[0]) is not local


def test_an_env_from_before_the_setting_still_passes(tmp_path, monkeypatch):
    """An existing server's root .env has no ACCESS or PROXY_PORT: that must not stop its next start."""
    shutil.copy(REPO / ".env.example", tmp_path / ".env.example")
    old = [ln for ln in (REPO / ".env.example").read_text().splitlines() if not ln.startswith(("ACCESS=", "PROXY_PORT="))]
    text = "\n".join(old).replace("yourdomain.com", "home.test")
    for key in ("DATA_DIR", "MEDIA_DIR", "BACKUP_ROOT"):
        text = text.replace(f"\n{key}=\n", f"\n{key}={tmp_path}\n")
    (tmp_path / ".env").write_text(text + "\n")
    monkeypatch.setattr(hs, "BASE_DIR", tmp_path)
    assert hs.root_config_problems()[0] == []


def test_local_service_env_uses_localhost(tmp_path):
    example = tmp_path / ".env.example"
    example.write_text("DOMAIN=yourdomain.com\nURL=https://app.yourdomain.com\n")
    text, _ = hs.draft_env("app", example, None, {"ACCESS": "local", "DOMAIN": "yourdomain.com"})
    assert "DOMAIN=localhost" in text and "yourdomain" not in text
