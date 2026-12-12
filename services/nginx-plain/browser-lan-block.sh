#!/usr/bin/env bash
# Blocks the 10 remote-browser containers (Firefox/Chromium/Brave/Mullvad
# Browser/LibreWolf/Zen/Helium/Chrome/Edge/Vivaldi —
# services/{firefox,chromium,...}/compose.yml)
# from reaching this host's LAN, while leaving their internet access
# untouched. Scoped to just these 10 static IPs deliberately — never applied
# stack-wide, since e.g. Guacamole's whole job is reaching LAN devices.
#
# Usage:
#   browser-lan-block.sh apply   — add the rules (default if no argument)
#   browser-lan-block.sh undo    — remove everything this script has ever added
#
# Both subcommands are idempotent — safe to run repeatedly, safe to run
# `undo` even if `apply` was never run (no-ops on rules that aren't there).
#
# Two independent mechanisms are needed, confirmed live — see
# docs/services/browser-hub.md for the full writeup of why each exists:
#
# 1. DOCKER-USER iptables chain (genuine LAN devices, e.g. the router) — the
#    one chain Docker guarantees it will never rewrite/reorder on daemon
#    restart, unlike rules added directly to FORWARD. Matches on the
#    ORIGINAL (pre-NAT) destination via conntrack --ctorigdst, not a plain
#    -d match — Docker's own DNAT for port-published containers rewrites
#    the destination *before* DOCKER-USER ever sees the packet, so a plain
#    match silently never fires.
#
# 2. A host-firewall rule (this host's own
#    published dev ports, e.g. Jellyfin on :8096) — this traffic goes
#    through a per-port `docker-proxy` userspace relay process, not
#    iptables DNAT at all. It's delivered locally (INPUT chain) straight to
#    that process, never traversing FORWARD/DOCKER-USER regardless of match
#    type, so mechanism 1 above cannot see it no matter how it's written.
#    It goes through whichever firewall the host runs (docker/firewall.sh:
#    fw_lanblock), never a raw iptables INPUT rule, which firewalld/ufw would
#    drop on their next reload. firewalld: a rich rule in the 'docker' zone
#    (Fedora's docker-ce puts every docker/br-* bridge there; a rule without
#    --zone is never evaluated for bridge traffic). ufw: a prepended deny.
#    nftables: its own table 'ip homeserver_lanblock' (a drop is final).
#
# IPv6 is deliberately not covered: confirmed live, the browser containers
# have no IPv6 connectivity whatsoever (`ip -6 addr` shows only loopback,
# outbound IPv6 fails with "no route") — the `homeserver` Docker network is
# IPv4-only, so there is nothing for an IPv6 rule to restrict.
set -euo pipefail

MODE="${1:-apply}"

# The LAN subnet and this host's own LAN IP are read from the default-route
# interface each run (they used to be hardcoded as 192.168.1.0/24 and
# 192.168.1.7; after the 2026-10-04 reinstall the host came up as .8, so the
# host-IP rule protected an address nobody had). Override with
# LAN_SUBNET=... HOST_LAN_IP=... if the default route isn't the LAN.
# Note: rules added for an old IP stay until removed; `undo` only removes
# rules for the current values.
LAN_IF=$(ip route show default | awk '/^default/ {print $5; exit}')
: "${HOST_LAN_IP:=$(ip -4 -o addr show dev "$LAN_IF" scope global 2>/dev/null | awk '{split($4, a, "/"); print a[1]; exit}')}"
: "${LAN_SUBNET:=$(ip -4 route show dev "$LAN_IF" scope link proto kernel 2>/dev/null | awk '{print $1; exit}')}"
[ -n "$HOST_LAN_IP" ] && [ -n "$LAN_SUBNET" ] || { echo "Could not detect the LAN subnet/IP from the default route; set LAN_SUBNET and HOST_LAN_IP" >&2; exit 1; }
# The shared firewall helper: the installed copy at boot (host-boot-safety.sh puts it there), the repo's otherwise.
for lib in /usr/local/lib/homeserver/firewall.sh "$(dirname "$(readlink -f "$0")")/../../docker/firewall.sh"; do
    # shellcheck source=docker/firewall.sh
    [ -f "$lib" ] && { . "$lib"; break; }
done
command -v fw_lanblock >/dev/null || { echo "docker/firewall.sh not found (install: make host-browser-lan-block)" >&2; exit 1; }

# The browsers' fixed IPs are <a>.<b>.255.<n> inside the 'homeserver' network (compose: ipv4_address
# ${BROWSER_NET}.<n>, with BROWSER_NET derived by homeserver.py from HOMESERVER_SUBNET). Read the prefix from the
# live network so this can never drift from it; override with BROWSER_NET=a.b.255 if the network is down.
if [ -z "${BROWSER_NET:-}" ]; then
    SUBNET=$(docker network inspect homeserver --format '{{range .IPAM.Config}}{{.Subnet}}{{end}}' 2>/dev/null || true)
    [ -n "$SUBNET" ] || { echo "Network 'homeserver' not found; start the stack first or set BROWSER_NET=a.b.255" >&2; exit 1; }
    BROWSER_NET=$(echo "$SUBNET" | awk -F'[./]' '{print $1"."$2".255"}')
fi
BROWSER_IPS=(
    "$BROWSER_NET.240" # firefox
    "$BROWSER_NET.241" # chromium
    "$BROWSER_NET.243" # brave
    "$BROWSER_NET.244" # mullvad-browser
    "$BROWSER_NET.245" # librewolf
    "$BROWSER_NET.246" # zen
    "$BROWSER_NET.247" # helium
    "$BROWSER_NET.248" # chrome
    "$BROWSER_NET.249" # edge
    "$BROWSER_NET.250" # vivaldi
)

apply() {
    for ip in "${BROWSER_IPS[@]}"; do
        if ! iptables -C DOCKER-USER -s "$ip" -m conntrack --ctorigdst "$LAN_SUBNET" -j DROP 2>/dev/null; then
            iptables -I DOCKER-USER -s "$ip" -m conntrack --ctorigdst "$LAN_SUBNET" -j DROP
            echo "Added: DOCKER-USER block $ip -> $LAN_SUBNET (orig-dst match)"
        else
            echo "Already present: DOCKER-USER block $ip -> $LAN_SUBNET"
        fi
    done
    fw_lanblock apply "$HOST_LAN_IP" "${BROWSER_IPS[@]}"
    echo "LAN isolation active"
}

undo() {
    for ip in "${BROWSER_IPS[@]}"; do
        if iptables -C DOCKER-USER -s "$ip" -m conntrack --ctorigdst "$LAN_SUBNET" -j DROP 2>/dev/null; then
            iptables -D DOCKER-USER -s "$ip" -m conntrack --ctorigdst "$LAN_SUBNET" -j DROP
            echo "Removed: DOCKER-USER block $ip -> $LAN_SUBNET"
        else
            echo "Not present (nothing to remove): DOCKER-USER block $ip -> $LAN_SUBNET"
        fi
    done
    fw_lanblock undo "$HOST_LAN_IP" "${BROWSER_IPS[@]}"
    echo "LAN isolation removed, browsers can reach the LAN again"
}

case "$MODE" in
    apply) apply ;;
    undo) undo ;;
    *)
        echo "Usage: $0 [apply|undo]" >&2
        exit 1
        ;;
esac
