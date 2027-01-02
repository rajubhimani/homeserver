"""ACCESS (root .env): who can reach the server: this machine, the home network, a VPN, or the internet."""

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
    "ports": h.proxy_ports(), "urls": h.shortcut_urls(), "dev_files": [f.name for f in h.compose_files("nginx-plain", "dev")],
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


@pytest.mark.parametrize("runtime", ["docker", "podman"])
def test_home_network_without_a_domain(settings, runtime):
    s = settings(ACCESS="home", DOMAIN="local", HOMESERVER_ENV="dev", WG_TUNNEL="off", RUNTIME=runtime)
    assert set(s["min"]) == {"nginx-plain", "landing", "local-names"}
    assert s["urls"]["immich"] == "http://immich.local/" and s["env"] == "prod"
    assert s["ports"] == ["0.0.0.0:80:80"] and "compose.dev.yml" not in s["dev_files"]  # only the proxy is opened
    assert settings(ACCESS="home", DOMAIN="local", PROXY_PORT="8180")["urls"]["immich"] == "http://immich.local:8180/"


@pytest.mark.parametrize("runtime", ["docker", "podman"])
def test_home_network_with_a_domain_has_https(settings, runtime):
    s = settings(ACCESS="home", DOMAIN="home.test", RUNTIME=runtime, HTTPS_PORT="8444")
    assert set(s["min"]) == {"nginx-plain", "landing", "acme"}
    assert s["urls"]["immich"] == "https://immich.home.test:8444/"
    assert [p for p in s["ports"] if p.startswith("0.0.0.0")] == ["0.0.0.0:8444:443"]


def test_private_opens_nothing_on_the_home_network_unless_asked(settings):
    s = settings(ACCESS="private", DOMAIN="home.test")
    assert set(s["min"]) == {"nginx-plain", "landing", "acme"} and s["env"] == "prod"
    assert all(p.startswith(("127.0.0.1:", "10.8.0.1:")) for p in s["ports"]) and "10.8.0.1:443:443" in s["ports"]
    assert "0.0.0.0:443:443" in settings(ACCESS="private", DOMAIN="home.test", HOME_NETWORK="on")["ports"]


def test_home_network_is_refused_on_a_public_address(monkeypatch):
    monkeypatch.setattr(hs, "home_address", lambda: "8.8.8.8")
    assert "8.8.8.8" in hs.home_network_problem()
    for addr in ("192.168.1.9", None):
        monkeypatch.setattr(hs, "home_address", lambda a=addr: a)
        assert hs.home_network_problem() is None


def test_which_domains_are_accepted():
    reach = hs.stacklib.Reach
    lan, vpn = hs.stacklib.Stack(reach=[reach.LAN]), hs.stacklib.Stack(reach=[reach.LAN, reach.VPN])
    assert hs.domain_problem("local", lan) is None and hs.domain_problem("local", vpn)
    assert hs.domain_problem("home.mydomain.net", vpn) is None
    for bad in ("yourdomain.com", "nas.local", "x y", "", "localhost"):
        assert hs.domain_problem(bad, lan), bad


def test_notes_say_what_is_left_to_do(monkeypatch):
    reach = hs.stacklib.Reach
    monkeypatch.setattr(hs, "home_address", lambda: "192.168.1.9")
    monkeypatch.setattr(hs.shutil, "which", lambda name: name)
    text = "\n".join(hs.reach_notes(hs.stacklib.Stack(reach=[reach.LAN]), {"DOMAIN": "local", "PROXY_PORT": "8180"}, ["vaultwarden"]))
    assert "http://homeserver.local:8180" in text and "Vaultwarden" in text and "192.168.1.0/24 to any port 8180" in text
    assert hs.reach_notes(hs.stacklib.Stack(reach=[reach.HOME]), {}, ["vaultwarden"]) == []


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
    monkeypatch.setattr(hs, "ACCESS", hs.Access.INTERNET)
    hs.write_shortcuts()
    assert "default " not in path.read_text()  # the bare domain keeps its own redirect
    monkeypatch.setattr(hs, "ACCESS", hs.Access.LOCAL)
    hs.write_shortcuts()
    text = path.read_text()
    assert text.count("default ") == 1 and "//status." in text and '"~*^/immich/?$"' in text


def test_a_busy_local_port_stops_the_proxy_and_kills_nothing(fake, monkeypatch):
    monkeypatch.setattr(hs, "config_ready", lambda service, env: True)
    monkeypatch.setattr(hs, "LOCAL_ACCESS", True)
    monkeypatch.setattr(hs, "PLAIN_HTTP", True)
    with socket.create_server(("127.0.0.1", 0)) as server:
        monkeypatch.setattr(hs, "PROXY_PORT", str(server.getsockname()[1]))
        assert hs.do_up("nginx-plain", "prod", None) is False
    assert "nginx-plain" not in fake.running


def test_setup_answers_set_access():
    reach = hs.stacklib.Reach
    for reaches, access, home, wg in (
            ([reach.HOME], "local", "off", "off"), ([reach.LAN], "home", "on", "off"), ([reach.VPN], "private", "off", "on"),
            ([reach.HOME, reach.LAN, reach.TAILSCALE], "private", "on", "off"), ([reach.DOMAIN], "internet", "off", "off"),
            ([reach.LAN, reach.VPN, reach.DOMAIN], "internet", "on", "on")):
        env = hs.reach_env(hs.stacklib.Stack(reach=reaches))
        assert (env["ACCESS"], env["HOME_NETWORK"], env["WG_TUNNEL"]) == (access, home, wg)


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
