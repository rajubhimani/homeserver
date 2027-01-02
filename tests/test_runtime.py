"""Docker or Podman: what the choice in setup writes, what Podman needs turned on, and the files that differ."""

from __future__ import annotations

import builtins
import subprocess
import sys
from types import SimpleNamespace

import pytest

import homeserver as hs

DOCKER = {"RUNTIME": "docker", "DOCKER_SOCKET": "/var/run/docker.sock", "PROXY_PORT": ""}
PODMAN = {"RUNTIME": "podman", "DOCKER_SOCKET": "/run/user/1000/podman/podman.sock"}
LOCAL = {"ACCESS": "local"}


@pytest.fixture
def user(monkeypatch):
    """A normal user who may not answer on port 80."""
    monkeypatch.setattr(hs.os, "getuid", lambda: 1000)
    monkeypatch.setenv("XDG_RUNTIME_DIR", "/run/user/1000")
    monkeypatch.setattr(hs, "low_ports_blocked", lambda: True)


def test_choosing_podman_sets_its_socket_and_a_port_it_may_use(user):
    assert hs.runtime_env("podman", DOCKER, LOCAL) == {**PODMAN, "PROXY_PORT": "8180"}
    assert hs.runtime_env("podman", DOCKER, {"ACCESS": "internet", "DOMAIN": "home.test"}) == PODMAN  # never port 80 there
    assert hs.runtime_env("podman", {**DOCKER, "PROXY_PORT": "9000"}, LOCAL) == PODMAN


def test_choosing_docker_again_goes_back_to_its_socket(user):
    assert hs.runtime_env("docker", PODMAN, LOCAL) == {k: DOCKER[k] for k in ("RUNTIME", "DOCKER_SOCKET")}


def test_a_socket_set_by_hand_is_kept(user):
    assert "DOCKER_SOCKET" not in hs.runtime_env("podman", {**PODMAN, "DOCKER_SOCKET": "/mine.sock"}, LOCAL)


def test_the_default_is_the_one_that_works(monkeypatch):
    broken = {"docker"}
    monkeypatch.setattr(hs, "runtime_problem", lambda r: "off" if r in broken else None)
    assert hs.default_runtime(DOCKER) == "podman"
    broken.add("podman")
    assert hs.default_runtime(DOCKER) == "docker"
    broken.clear()
    assert hs.default_runtime(PODMAN) == "podman"


def test_switching_with_apps_set_up_warns_that_data_stays_behind(monkeypatch, capsys):
    monkeypatch.setattr(hs, "runtime_problem", lambda r: None)
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
    replies = iter(["2", "n", "1"])
    monkeypatch.setattr(builtins, "input", lambda prompt="": next(replies))
    assert hs.ask_runtime(DOCKER, moving=True) == "docker"
    assert "don't move along" in capsys.readouterr().out


def test_prepare_podman_turns_on_what_docker_has_by_itself(user, monkeypatch, tmp_path):
    ran = []
    monkeypatch.setattr(subprocess, "run", lambda cmd, **kw: ran.append(" ".join(cmd)) or SimpleNamespace(returncode=0, stderr=""))
    monkeypatch.setenv("DOCKER_HOST", "")
    monkeypatch.setenv("CONTAINER_HOST", "")
    own, other = tmp_path / "podman.sock", tmp_path / "other.sock"
    monkeypatch.setattr(hs, "podman_socket", lambda: str(own))
    assert hs.prepare_podman(str(own)) is False  # systemd said yes, but there is no socket
    own.touch()
    ran.clear()
    assert hs.prepare_podman(str(own)) is True
    assert ran == ["systemctl --user enable --now podman.socket", "systemctl --user enable podman-restart.service",
                   "loginctl enable-linger"]
    ran.clear()
    other.touch()
    assert hs.prepare_podman(str(other)) is True and ran == []


def test_podman_files_take_the_dns_address_from_the_network():
    """A fixed address here made every app unreachable through the proxy on Podman (found 2027-01-02)."""
    assert hs.network_gateway("172.19.0.0/16") == "172.19.0.1"
    for path in hs.SERVICES_DIR.glob("*/*podman*"):
        assert "10.89." not in path.read_text(), path


def test_helper_images_have_their_full_name():
    assert hs.HELPER_IMAGE.startswith("docker.io/") and hs.storelib.IMAGE.startswith("docker.io/")


# ── The apps' own network ──

ROUTES = """Iface	Destination	Gateway 	Flags	RefCnt	Use	Metric	Mask		MTU	Window	IRTT
wlan0	00000000	0101A8C0	0003	0	0	600	00000000	0	0	0
wlan0	0001A8C0	00000000	0001	0	0	600	00FFFFFF	0	0	0
tun0	000013AC	00000000	0001	0	0	0	0000FFFF	0	0	0
"""


def test_routes_are_read_without_the_default_one():
    assert hs.routed_subnets(ROUTES) == ["192.168.1.0/24", "172.19.0.0/16"]


def test_a_free_subnet_is_picked_only_when_the_wanted_one_is_taken():
    wanted = "172.19.0.0/16"
    assert hs.free_subnet(wanted, ["192.168.1.0/24", "fd00::/64"]) == wanted
    assert hs.free_subnet(wanted, ["172.19.4.0/24", "172.18.0.0/16"]) == "172.20.0.0/16"
    assert hs.free_subnet(wanted, ["172.16.0.0/12"]) == "10.200.0.0/16"


def test_the_subnet_of_a_network_that_exists_is_kept(monkeypatch):
    monkeypatch.setattr(hs, "container_subnets", lambda r: {"homeserver": ["172.25.0.0/16"], "other": ["172.19.0.0/16"]})
    assert hs.subnet_env("docker", {"HOMESERVER_SUBNET": "172.19.0.0/16"}) == {"HOMESERVER_SUBNET": "172.25.0.0/16"}


@pytest.mark.parametrize("net", [
    {"name": "web", "subnets": [{"subnet": "10.89.0.0/24", "gateway": "10.89.0.1"}]},  # podman network inspect
    {"Name": "web", "IPAM": {"Config": [{"Subnet": "10.89.0.0/24"}]}},                 # docker network inspect
])
def test_both_runtimes_networks_are_understood(monkeypatch, net):
    import json
    monkeypatch.setattr(subprocess, "run", lambda cmd, **kw: SimpleNamespace(
        returncode=0, stdout="web\n" if "ls" in cmd else json.dumps([net])))
    assert hs.container_subnets("any") == {"web": ["10.89.0.0/24"]}


def test_home_network_under_podman_gets_ports_it_may_use(user):
    names = {"ACCESS": "home", "HOME_NETWORK": "on", "DOMAIN": "local"}
    assert hs.runtime_env("podman", DOCKER, names)["PROXY_PORT"] == "8180"
    own = hs.runtime_env("podman", DOCKER, {**names, "DOMAIN": "home.test"})
    assert own["HTTPS_PORT"] == "8444" and "PROXY_PORT" not in own
    assert not {"PROXY_PORT", "HTTPS_PORT"} & set(hs.runtime_env("docker", DOCKER, names))


def test_podman_override_covers_every_container_and_docker_has_none(monkeypatch):
    monkeypatch.setattr(hs, "BACKEND", SimpleNamespace(compose_config=lambda files, env: {"services": {"app": {}, "app-db": {}}}))
    monkeypatch.setattr(hs, "compose_env", lambda service: {})
    monkeypatch.setattr(hs, "RUNTIME", "podman")
    override = [f for f in hs.compose_files("miniflux", "prod") if f.name.startswith("homeserver-podman-")]
    assert override and override[0].read_text().count("label=disable") == 2
    monkeypatch.setattr(hs, "RUNTIME", "docker")
    assert not [f for f in hs.compose_files("miniflux", "prod") if "podman" in f.name]
