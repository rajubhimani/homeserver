"""No two services may publish the same host port: whichever started second would fail to bind, and only on the
day both happen to run. Reads every services/*/compose*.yml (dev and prod overlays included). One service may
publish a port on several addresses (127.0.0.1 and the VPN address); that is not a clash."""

from __future__ import annotations

import re
from collections import defaultdict
from pathlib import Path

import yaml

import homeserver as hs

# Pairs allowed to share ports, each with the reason it can never clash.
SHARED_PORT_PAIRS = {
    frozenset({"nginx", "nginx-plain"}): "alternative proxies: starting either stops the other (PROXY_STANDBY)",
}

VAR = re.compile(r"\$\{\w+(?::-([^}]*))?[^}]*\}")


def host_ports(spec: object) -> list[tuple[int, str]]:
    """Host ports a compose `ports:` entry publishes, as (port, protocol). Empty when none is published."""
    if isinstance(spec, dict):
        published = spec.get("published")
        if published is None:
            return []
        return [(int(published), spec.get("protocol", "tcp"))]
    # A variable takes its default ("${GRAFANA_PORT:-8134}" -> "8134"); one without ("${DNS_BIND_IP:?msg}") is an
    # address, never the host port, so it becomes a placeholder.
    text = VAR.sub(lambda m: m[1] or "X", str(spec))
    proto = "udp" if text.endswith("/udp") else "tcp"
    parts = text.split("/")[0].split(":")
    if len(parts) < 2:
        return []  # container port only: Docker picks a random host port
    low, _, high = parts[-2].partition("-")
    return [(port, proto) for port in range(int(low), int(high or low) + 1)]


def published_ports() -> dict[tuple[int, str], set[str]]:
    """Every published host port, mapped to the services that publish it."""
    users: dict[tuple[int, str], set[str]] = defaultdict(set)
    for compose in sorted(Path(hs.SERVICES_DIR).glob("*/compose*.yml")):
        doc = yaml.safe_load(compose.read_text()) or {}
        for definition in (doc.get("services") or {}).values():
            for spec in (definition or {}).get("ports") or []:
                for port in host_ports(spec):
                    users[port].add(compose.parent.name)
    return users


def test_host_port_parsing() -> None:
    assert host_ports("127.0.0.1:8180:80") == [(8180, "tcp")]
    assert host_ports("8180:80") == [(8180, "tcp")]
    assert host_ports("${DNS_BIND_IP:?set it}:53:53/udp") == [(53, "udp")]
    assert host_ports("6000-6002:6000-6002") == [(6000, "tcp"), (6001, "tcp"), (6002, "tcp")]
    assert host_ports("127.0.0.1:${GRAFANA_PORT:-8134}:3000") == [(8134, "tcp")]
    assert host_ports("80") == []
    assert host_ports({"target": 80, "published": 8080}) == [(8080, "tcp")]


def test_no_two_services_publish_the_same_host_port() -> None:
    users = published_ports()
    assert users, "found no published ports: the compose files moved or the parser broke"
    clashes = {
        f"{port}/{proto}": sorted(services)
        for (port, proto), services in users.items()
        if len(services) > 1 and frozenset(services) not in SHARED_PORT_PAIRS
    }
    assert not clashes, f"services publishing the same host port: {clashes}"


def test_proxies_that_share_ports_still_stop_each_other() -> None:
    # nginx-plain is the default proxy; nginx (NPM) is the standby that starting nginx-plain stops, and vice versa
    assert hs.PROXY_STANDBY == "nginx"
