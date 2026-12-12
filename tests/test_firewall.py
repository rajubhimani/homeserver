"""docker/firewall.sh: the host firewall on firewalld, ufw or nftables. These run the script's pure parts
(backend choice, the nftables rules it writes, input checks, what make passes through sudo) without root.
Loading the rules into a kernel and the ufw commands were checked in throwaway containers (see the PR)."""

from __future__ import annotations

import os
import subprocess

import homeserver as hs

FW = hs.BASE_DIR / "docker" / "firewall.sh"


def fw(snippet: str, tmp_path, **env) -> subprocess.CompletedProcess:
    full = {**os.environ, "FW_NFT_DIR": str(tmp_path / "hs"), **env}
    for k in ("HOST_FIREWALL", "HOST_FIREWALL_ALLOW", "HOST_FORWARD_IFACES"):
        if k not in env:
            full.pop(k, None)
    return subprocess.run(["bash", "-c", f'. "{FW}"; {snippet}'], capture_output=True, text=True, env=full)


def test_forced_backend_wins(tmp_path):
    for want, got in (("nftables", "nftables"), ("ufw", "ufw"), ("firewalld", "firewalld"), ("off", "none")):
        assert fw("fw_backend", tmp_path, HOST_FIREWALL=want).stdout.strip() == got


def test_auto_picks_something_known(tmp_path):
    assert fw("fw_backend", tmp_path).stdout.strip() in {"firewalld", "ufw", "nftables", "none"}


def test_remembered_backend_is_read_not_executed(tmp_path):
    (tmp_path / "hs").mkdir()
    (tmp_path / "hs" / "firewall.env").write_text(f"HOST_FIREWALL=$(touch {tmp_path}/pwned)\nHOST_FIREWALL=ufw\n")
    assert fw("fw_backend", tmp_path).stdout.strip() == "ufw"
    assert not (tmp_path / "pwned").exists()


def test_nftables_rules_default_deny_with_the_allowed_ports(tmp_path):
    r = fw("fw_nft_write_main", tmp_path, HOST_FIREWALL="nftables", HOST_FIREWALL_ALLOW="22/tcp 6000-6010/udp",
           HOST_FORWARD_IFACES="virbr+ wg0")
    assert r.returncode == 0, r.stderr
    main = (tmp_path / "hs" / "firewall.nft").read_text()
    ports = (tmp_path / "hs" / "firewall.d" / "10-ports.nft").read_text().splitlines()
    assert "policy drop;" in main
    assert "delete table inet homeserver_fw" in main, "reloading must replace the table, not add a second copy"
    assert 'iifname "br-*" accept' in main and 'iifname "virbr*" accept' in main
    assert '"wg0"' not in main, "wg0 is the wg0-zone item's decision, not the lockdown's"
    assert ports == ["tcp dport 22 accept", "udp dport 6000-6010 accept", "udp dport 51820 accept"]


def test_ssh_stays_open_by_default(tmp_path):
    fw("fw_nft_write_main", tmp_path, HOST_FIREWALL="nftables")
    assert "tcp dport 22 accept" in (tmp_path / "hs" / "firewall.d" / "10-ports.nft").read_text()


def test_bad_ports_are_refused(tmp_path):
    for bad in ("22;reboot", "abc", "22/icmp", ""):
        assert fw(f'fw_port_ok "{bad}"', tmp_path).returncode != 0, bad
    for good in ("22", "22/tcp", "51820/udp", "6000-6010/tcp"):
        assert fw(f'fw_port_ok "{good}"', tmp_path).returncode == 0, good


def test_lockdown_and_wg0_files_are_saved_for_revert(tmp_path):
    files = fw("fw_lockdown_files; fw_wg0_files", tmp_path, HOST_FIREWALL="nftables").stdout.split()
    assert {str(tmp_path / "hs" / "firewall.nft"), str(tmp_path / "hs" / "firewall.d" / "20-wg0.nft")} <= set(files)
    assert "/etc/ufw/user.rules" in fw("fw_lockdown_files", tmp_path, HOST_FIREWALL="ufw").stdout.split()


def test_make_passes_the_firewall_settings_through_sudo():
    out = subprocess.run(["make", "-n", "host-firewall", "HOST_FIREWALL=nftables", "HOST_FIREWALL_ALLOW=2222/tcp"],
                         cwd=hs.BASE_DIR, capture_output=True, text=True).stdout
    assert 'HOST_FIREWALL="nftables"' in out and 'HOST_FIREWALL_ALLOW="2222/tcp"' in out
    out = subprocess.run(["make", "-n", "firewall-open", "PORT=8096/tcp", "HOST_FIREWALL=ufw"],
                         cwd=hs.BASE_DIR, capture_output=True, text=True).stdout
    assert 'HOST_FIREWALL="ufw"' in out and "docker/firewall.sh open 8096/tcp" in out
