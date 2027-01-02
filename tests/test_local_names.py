"""services/local-names: which multicast DNS questions get an answer, and what it says."""

from __future__ import annotations

import importlib.util
import json
import socket
import struct
from pathlib import Path

import pytest

import homeserver as hs

REPO = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("respond", REPO / "services/local-names/respond.py")
respond = importlib.util.module_from_spec(spec)
spec.loader.exec_module(respond)

NAMES = {"immich.local", "homeserver.local"}
ADDR = socket.inet_aton("192.168.1.9")


def ask(name: str, kind: int = respond.A, flags: int = 0) -> bytes:
    return struct.pack("!HHHHHH", 7, flags, 1, 0, 0, 0) + respond.encode(name) + struct.pack("!HH", kind, 1)


def test_our_names_get_this_machines_address_whatever_their_case():
    for name in ("immich.local", "Immich.LOCAL"):
        answer = respond.reply(ask(name), NAMES, "192.168.1.9", legacy=False)
        assert answer.endswith(ADDR) and answer[:8] == struct.pack("!HHHH", 0, 0x8400, 0, 1)


def test_a_plain_dns_client_gets_its_id_and_question_back():
    answer = respond.reply(ask("immich.local"), NAMES, "192.168.1.9", legacy=True)
    assert answer[:8] == struct.pack("!HHHH", 7, 0x8400, 1, 1) and answer.endswith(ADDR)


def test_ipv6_is_answered_with_only_ipv4_exists():
    answer = respond.reply(ask("immich.local", respond.AAAA), NAMES, "192.168.1.9", legacy=False)
    assert struct.pack("!H", respond.NSEC) in answer and ADDR not in answer


@pytest.mark.parametrize("packet", [
    ask("printer.local"), ask("immich.local", 16), ask("immich.local", flags=0x8400), b"", b"\0" * 11,
    struct.pack("!HHHHHH", 0, 0, 1, 0, 0, 0) + b"\xc0\x0c\0\1\0\1",  # a name that points to itself
    struct.pack("!HHHHHH", 0, 0, 9, 0, 0, 0) + b"\x3fabc",
])
def test_everything_else_is_ignored(packet):
    assert respond.reply(packet, NAMES, "192.168.1.9", legacy=False) is None


def test_the_hosts_line_has_the_same_names():
    services = json.loads((REPO / "services.json").read_text())
    addr, *names = hs.local_hosts_line().split()
    assert addr == "127.0.0.1" and set(names) == respond.own_names(services)


def test_only_a_machine_that_cant_find_itself_needs_the_hosts_line(tmp_path):
    conf = tmp_path / "nsswitch.conf"
    conf.write_text("hosts: files mdns_minimal [NOTFOUND=return] dns\n")
    assert not hs.own_names_need_hosts(conf) and not hs.own_names_need_hosts(tmp_path / "missing")
    conf.write_text("hosts: mymachines resolve [!UNAVAIL=return] files myhostname dns\n")
    assert hs.own_names_need_hosts(conf)


def test_every_app_address_has_a_name():
    services = json.loads((REPO / "services.json").read_text())
    names = respond.own_names(services)
    assert {"immich.local", "status.local", "homeserver.local", "browser.local"} <= names
