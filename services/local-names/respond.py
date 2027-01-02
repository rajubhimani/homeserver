"""Answers <app>.local on the home network with this machine's address (multicast DNS, RFC 6762).

Only A questions for names of our own get an answer; anything else is left to other responders (Avahi can run next to
this, on the same port). Standard library only.
"""

from __future__ import annotations

import json
import select
import socket
import struct
import sys

GROUP, PORT = "224.0.0.251", 5353
A, AAAA, NSEC, ANY = 1, 28, 47, 255
TTL = 120


def own_names(services: dict) -> set[str]:
    """Every app on the landing page, the landing page itself (status) and the server."""
    apps = {s.get("sub") or s["slug"] for s in services["services"] if s.get("category")}
    return {f"{n}.local" for n in apps | {"status", "homeserver"}}


def encode(name: str) -> bytes:
    return b"".join(bytes([len(p)]) + p.encode() for p in name.split(".")) + b"\0"


def read_name(packet: bytes, at: int) -> tuple[str, int]:
    """The name at `at` and where it ends, following compression pointers, which may only point backwards."""
    parts: list[str] = []
    end = None
    while True:
        size = packet[at]
        if size >= 0xC0:
            target = struct.unpack_from("!H", packet, at)[0] & 0x3FFF
            if target >= at:
                raise ValueError("pointer not backwards")
            end = at + 2 if end is None else end
            at = target
        elif size == 0:
            return ".".join(parts).lower(), at + 1 if end is None else end
        elif size > 63:
            raise ValueError("bad label")
        else:
            parts.append(packet[at + 1:at + 1 + size].decode("utf-8", "replace"))
            at += 1 + size


def reply(packet: bytes, names: set[str], addr: str, legacy: bool) -> bytes | None:
    """The answer to one packet, or None. `legacy`: a plain DNS client asked, which wants its question and id back."""
    try:
        ident, flags, count = struct.unpack_from("!HHH", packet)
        if flags & 0x8000:
            return None  # somebody's answer
        at, asked = 12, []
        for _ in range(count):
            name, at = read_name(packet, at)
            kind, _cls = struct.unpack_from("!HH", packet, at)
            at += 4
            if name in names and kind in (A, AAAA, ANY):
                asked.append((name, kind))
    except (ValueError, IndexError, struct.error):
        return None
    if not asked:
        return None
    cls, ttl = (1, 10) if legacy else (0x8001, TTL)  # 0x8000: this is the whole truth, drop what you had
    answers = []
    for name, kind in dict.fromkeys(asked):
        if kind == AAAA:  # "only an A record": without it, devices wait for an IPv6 address that never comes
            data = encode(name) + bytes([0, 1, 0x40])
            answers.append(encode(name) + struct.pack("!HHIH", NSEC, cls, ttl, len(data)) + data)
        else:
            answers.append(encode(name) + struct.pack("!HHIH", A, cls, ttl, 4) + socket.inet_aton(addr))
    questions = [encode(n) + struct.pack("!HH", k, 1) for n, k in asked] if legacy else []
    head = struct.pack("!HHHHHH", ident if legacy else 0, 0x8400, len(questions), len(answers), 0, 0)
    return head + b"".join(questions) + b"".join(answers)


def home_address() -> str | None:
    """This machine's address on the network its default route uses (nothing is sent)."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(("192.0.2.1", 9))
            return s.getsockname()[0]
        except OSError:
            return None


def listen(addr: str) -> socket.socket:
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
    s.bind(("", PORT))
    s.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, socket.inet_aton(GROUP) + socket.inet_aton(addr))
    s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton(addr))
    s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 255)
    return s


def serve(names: set[str]) -> None:
    sock, addr = None, None
    while True:
        now = home_address()
        if now != addr:  # started before the network was up, or the router gave out another address
            if sock:
                sock.close()
            sock, addr = (listen(now) if now else None), now
            print(f"answering {len(names)} names with {addr}" if addr else "no network yet", flush=True)
        ready = select.select([sock] if sock else [], [], [], 15)[0]
        if not ready:
            continue
        packet, sender = sock.recvfrom(9000)
        legacy = sender[1] != PORT
        if answer := reply(packet, names, addr, legacy):
            try:
                sock.sendto(answer, sender if legacy else (GROUP, PORT))
            except OSError as exc:
                print(f"couldn't answer {sender[0]}: {exc}", flush=True)


def check(name: str = "homeserver.local") -> bool:
    addr = home_address()
    if addr is None:
        return True  # no network: nobody can ask either
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton(addr))
        s.settimeout(3)
        s.sendto(struct.pack("!HHHHHH", 7, 0, 1, 0, 0, 0) + encode(name) + struct.pack("!HH", A, 1), (GROUP, PORT))
        try:
            return s.recv(9000).endswith(socket.inet_aton(addr))
        except TimeoutError:
            return False


if __name__ == "__main__":
    if "--check" in sys.argv:
        sys.exit(0 if check() else 1)
    with open("/services.json", encoding="utf-8") as fh:
        serve(own_names(json.load(fh)))
