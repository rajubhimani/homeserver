#!/usr/bin/env bash
# The host firewall, whichever one this machine runs: firewalld (Fedora/RHEL), ufw (Ubuntu/Debian, many
# Arch-based desktops) or plain nftables (anything else with `nft`). One set of operations for all three, so
# docker/host-boot-safety.sh (items 'firewall' and 'wg0-zone'), services/nginx-plain/browser-lan-block.sh and
# the Makefile's firewall-* targets behave the same on every distro.
#
#   bash docker/firewall.sh backend              which one is used here: firewalld | ufw | nftables | none
#   bash docker/firewall.sh status               the inbound rules
#   sudo bash docker/firewall.sh open 8096/tcp   allow a port inbound   (close: the opposite)
#   sudo bash docker/firewall.sh allow-lan 192.168.1.0/24   trust the LAN (direct access without the VPN)
#
# Sourced by the scripts above for fw_* functions. Settings (environment; `make` passes them from the root .env):
#   HOST_FIREWALL        auto (default) | firewalld | ufw | nftables | off
#                        auto = firewalld if it is running, else ufw if it is enabled, else nftables if `nft` exists
#   HOST_FIREWALL_ALLOW  ports always open inbound besides WireGuard, default "22/tcp" (SSH: a headless server
#                        must stay reachable). Space-separated <port>[/tcp|udp], ranges as 6000-6010/tcp.
#
# What 'lockdown' means on each backend (the incident behind it: docs/09-firewall.md, 2026-09-04 — with a public
# IPv6 address every allowed port is internet-reachable):
#   firewalld  the zone on the default-route interface loses any 1025-65535 allow, keeps its own services
#              (ssh, ...), gets WireGuard's port and masquerade. Docker bridges stay in the 'docker' zone (ACCEPT).
#   ufw        default deny incoming, HOST_FIREWALL_ALLOW + WireGuard allowed, Docker's address pool
#              (172.16.0.0/12) allowed so containers still reach the host, any 1025:65535 allow removed, enabled.
#   nftables   own table 'inet homeserver_fw' (left alone by Docker, which uses iptables-nft tables): input policy
#              drop; established, loopback, ICMP/ICMPv6, DHCPv6, Docker bridges, VM bridges (HOST_FORWARD_IFACES
#              minus wg0), HOST_FORWARD_IFACES + WireGuard + HOST_FIREWALL_ALLOW accepted. Loaded at boot by
#              homeserver-firewall.service from /etc/homeserver/firewall.nft (+ firewall.d/*.nft).

FW_NFT_DIR="${FW_NFT_DIR:-/etc/homeserver}"
# A backend picked explicitly at setup (HOST_FIREWALL=...) is remembered here, so boot-time units
# (browser-lan-block.service) use the same one without the root .env.
FW_ENV_FILE=$FW_NFT_DIR/firewall.env
if [ -z "${HOST_FIREWALL:-}" ] && [ -r "$FW_ENV_FILE" ]; then  # read, not sourced: only this one value
  HOST_FIREWALL=$(sed -n 's/^HOST_FIREWALL=\([a-z]*\)$/\1/p' "$FW_ENV_FILE" | tail -n1)
fi
FW_WG_PORT="${FW_WG_PORT:-51820}"
FW_ALLOW="${HOST_FIREWALL_ALLOW:-22/tcp}"
FW_DOCKER_POOL=172.16.0.0/12
FW_NFT_MAIN=$FW_NFT_DIR/firewall.nft
FW_NFT_PARTS=$FW_NFT_DIR/firewall.d
FW_NFT_UNIT=/etc/systemd/system/homeserver-firewall.service
FW_NFT_TABLE=homeserver_fw
FW_NFT_LANBLOCK=homeserver_lanblock

fw_backend() {
  local want="${HOST_FIREWALL:-auto}"
  case $want in
    firewalld|ufw|nftables|off) echo "${want/off/none}"; return ;;
  esac
  if command -v firewall-cmd >/dev/null && systemctl is-active --quiet firewalld 2>/dev/null; then echo firewalld
  elif command -v ufw >/dev/null && grep -qs '^ENABLED=yes' /etc/ufw/ufw.conf; then echo ufw
  elif command -v nft >/dev/null; then echo nftables
  else echo none; fi
}

fw_wan_if() { ip route show default | awk '/^default/ {print $5; exit}'; }
fw_zone() {  # firewalld: the zone of the default-route interface
  local z; z=$(firewall-cmd --get-zone-of-interface="$(fw_wan_if)" 2>/dev/null || true)
  [ -n "$z" ] && echo "$z" || firewall-cmd --get-default-zone
}
fw_port_ok() { [[ $1 =~ ^[0-9]+(-[0-9]+)?(/(tcp|udp))?$ ]] || { echo "bad port '$1': use <n>[/tcp|udp] or <a>-<b>/<proto>" >&2; return 1; }; }

# ── nftables helpers ──
fw_nft_ifaces() {  # VM/container bridges to accept: HOST_FORWARD_IFACES minus wg0 (that one is the wg0-zone item)
  local i; for i in ${HOST_FORWARD_IFACES:-virbr+ vboxnet+ vmnet+ lxdbr+ incusbr+}; do
    [ "$i" = wg0 ] || echo "${i//+/*}"; done
}
fw_nft_port_rule() {  # 22/tcp -> "tcp dport 22 accept"; 6000-6010/udp -> "udp dport 6000-6010 accept"
  local p=${1%/*} proto=tcp; [[ $1 == */* ]] && proto=${1#*/}
  echo "$proto dport $p accept"
}
fw_nft_write_main() {
  mkdir -p "$FW_NFT_PARTS"
  {
    echo "# Installed by homeserver docker/firewall.sh -- the host firewall (nftables backend). Edit firewall.d/, not this."
    echo "table inet $FW_NFT_TABLE"
    echo "delete table inet $FW_NFT_TABLE"
    echo "table inet $FW_NFT_TABLE {"
    echo "  chain input {"
    echo "    type filter hook input priority filter; policy drop;"
    echo "    ct state established,related accept"
    echo "    ct state invalid drop"
    echo "    iif \"lo\" accept"
    echo "    meta l4proto { icmp, ipv6-icmp } accept"
    echo "    ip6 saddr fe80::/10 udp sport 547 udp dport 546 accept"
    echo "    iifname \"docker0\" accept"
    echo "    iifname \"br-*\" accept"
    local i; for i in $(fw_nft_ifaces); do echo "    iifname \"$i\" accept"; done
    echo "    include \"$FW_NFT_PARTS/*.nft\""
    echo "  }"
    echo "}"
  } >"$FW_NFT_MAIN"
  local p; { for p in $FW_ALLOW "$FW_WG_PORT/udp"; do fw_nft_port_rule "$p"; done; } >"$FW_NFT_PARTS/10-ports.nft"
}
fw_nft_install_unit() {
  local nft; nft=$(command -v nft)
  cat >"$FW_NFT_UNIT" <<EOF
[Unit]
Description=Homeserver host firewall (nftables table inet $FW_NFT_TABLE)
Wants=network-pre.target
Before=network-pre.target
[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart=$nft -f $FW_NFT_MAIN
ExecReload=$nft -f $FW_NFT_MAIN
ExecStop=-$nft delete table inet $FW_NFT_TABLE
[Install]
WantedBy=multi-user.target
EOF
  systemctl daemon-reload
  systemctl enable homeserver-firewall.service >/dev/null 2>&1
}
fw_nft_load() {  # (re)load the table from the files; drop it when the main file is gone
  if [ -f "$FW_NFT_MAIN" ]; then nft -f "$FW_NFT_MAIN"
  else nft delete table inet "$FW_NFT_TABLE" 2>/dev/null || true; fi
}

# ── files each item changes (host-boot-safety.sh saves them before the first change, for --revert) ──
fw_lockdown_files() {
  case $(fw_backend) in
    firewalld) echo "/etc/firewalld/zones/$(fw_zone).xml" "$FW_ENV_FILE" ;;
    ufw) echo /etc/ufw/user.rules /etc/ufw/user6.rules /etc/default/ufw /etc/ufw/ufw.conf "$FW_ENV_FILE" ;;
    nftables) echo "$FW_NFT_MAIN" "$FW_NFT_PARTS/10-ports.nft" "$FW_NFT_UNIT" "$FW_ENV_FILE" ;;
  esac
}
fw_wg0_files() {
  case $(fw_backend) in
    firewalld) local cur; cur=$(firewall-cmd --permanent --get-zone-of-interface=wg0 2>/dev/null || true)
               echo /etc/firewalld/zones/trusted.xml ${cur:+"/etc/firewalld/zones/$cur.xml"} ;;
    ufw) echo /etc/ufw/user.rules /etc/ufw/user6.rules ;;
    nftables) echo "$FW_NFT_PARTS/20-wg0.nft" ;;
  esac
}

# Re-read the rules after files were restored by --revert.
fw_reload() {
  case $(fw_backend) in
    firewalld) firewall-cmd --reload >/dev/null ;;
    ufw) ufw reload >/dev/null ;;
    nftables)
      fw_nft_load
      [ -f "$FW_NFT_UNIT" ] || { systemctl disable homeserver-firewall.service >/dev/null 2>&1 || true; systemctl daemon-reload; } ;;
  esac
}

# ── item 'firewall': default-deny inbound ──
fw_remember() {  # keep an explicit HOST_FIREWALL for boot-time units; auto needs no file
  case ${HOST_FIREWALL:-auto} in
    auto) rm -f "$FW_ENV_FILE" ;;
    *) mkdir -p "$FW_NFT_DIR"; echo "HOST_FIREWALL=$HOST_FIREWALL" >"$FW_ENV_FILE" ;;
  esac
}

fw_lockdown() {
  local b; b=$(fw_backend)
  fw_remember
  case $b in
    firewalld)
      local zone changed=0 proto; zone=$(fw_zone)
      for proto in tcp udp; do
        firewall-cmd --permanent --zone="$zone" --query-port="1025-65535/$proto" >/dev/null 2>&1 &&
          { firewall-cmd --permanent --zone="$zone" --remove-port="1025-65535/$proto" >/dev/null; changed=1; }
      done
      firewall-cmd --permanent --zone="$zone" --query-port="$FW_WG_PORT/udp" >/dev/null 2>&1 ||
        { firewall-cmd --permanent --zone="$zone" --add-port="$FW_WG_PORT/udp" >/dev/null; changed=1; }
      firewall-cmd --permanent --zone="$zone" --query-masquerade >/dev/null 2>&1 ||
        { firewall-cmd --permanent --zone="$zone" --add-masquerade >/dev/null; changed=1; }
      [ "$changed" = 0 ] || firewall-cmd --reload >/dev/null
      echo "✔ firewalld zone '$zone' ($(fw_wan_if)): ports=$(firewall-cmd --zone="$zone" --list-ports) masquerade=$(firewall-cmd --zone="$zone" --query-masquerade)" ;;
    ufw)
      local p proto
      for proto in tcp udp; do ufw --force delete allow "1025:65535/$proto" >/dev/null 2>&1 || true; done
      ufw default deny incoming >/dev/null
      for p in $FW_ALLOW "$FW_WG_PORT/udp"; do ufw allow "${p/-/:}" >/dev/null; done
      ufw allow from "$FW_DOCKER_POOL" comment 'homeserver: Docker bridges reach the host' >/dev/null
      ufw --force enable >/dev/null
      echo "✔ ufw: default deny incoming; allowed: $FW_ALLOW $FW_WG_PORT/udp, from $FW_DOCKER_POOL (Docker)" ;;
    nftables)
      fw_nft_write_main
      fw_nft_install_unit
      fw_nft_load
      echo "✔ nftables table inet $FW_NFT_TABLE: input policy drop; allowed: $FW_ALLOW $FW_WG_PORT/udp, Docker/VM bridges ($FW_NFT_MAIN)" ;;
    none) echo "⚠ no firewall found (firewalld, ufw or nft): host firewall step skipped. Install nftables, then: make host-firewall" ;;
  esac
}

# Status for --check. Prints "ok <msg>", "bad <msg>" or "na <msg>". No root needed where the backend allows it.
fw_lockdown_check() {
  case $(fw_backend) in
    firewalld)
      local zone ports; zone=$(fw_zone); ports=$(firewall-cmd --permanent --zone="$zone" --list-ports 2>/dev/null)
      case " $ports " in *1025-65535*) echo "bad firewalld zone $zone opens 1025-65535 ($ports)" ;; *) echo "ok firewalld zone $zone ports: ${ports:-none}" ;; esac ;;
    ufw)
      if ! grep -qs '^ENABLED=yes' /etc/ufw/ufw.conf; then echo "bad ufw is installed but not enabled"
      elif ! grep -qs '^DEFAULT_INPUT_POLICY="DROP"' /etc/default/ufw; then echo "bad ufw allows incoming by default"
      elif [ -r /etc/ufw/user.rules ] && grep -qE -- '--dport 1025:65535' /etc/ufw/user.rules /etc/ufw/user6.rules 2>/dev/null; then echo "bad ufw allows 1025:65535"
      elif [ -r /etc/ufw/user.rules ] && ! grep -qF -- "--dport $FW_WG_PORT" /etc/ufw/user.rules; then echo "bad ufw doesn't allow WireGuard ($FW_WG_PORT/udp)"
      else echo "ok ufw: default deny incoming"; fi ;;
    nftables)
      if [ -f "$FW_NFT_MAIN" ] && systemctl is-enabled --quiet homeserver-firewall.service 2>/dev/null; then echo "ok nftables table inet $FW_NFT_TABLE (input policy drop)"
      else echo "bad no inbound firewall (nftables available: make host-firewall)"; fi ;;
    none) echo "bad no firewall installed (firewalld, ufw or nftables)" ;;
  esac
}

# ── item 'wg0-zone': VPN clients reach 10.8.0.1:<port> ──
fw_wg0() {
  case $(fw_backend) in
    firewalld)
      local cur; cur=$(firewall-cmd --permanent --get-zone-of-interface=wg0 2>/dev/null || true)
      if [ "$cur" != trusted ]; then
        [ -z "$cur" ] || firewall-cmd --permanent --zone="$cur" --remove-interface=wg0 >/dev/null
        firewall-cmd --permanent --zone=trusted --add-interface=wg0 >/dev/null
        firewall-cmd --reload >/dev/null
      fi
      echo "✔ wg0 in firewalld zone: $(firewall-cmd --permanent --get-zone-of-interface=wg0)" ;;
    ufw) ufw allow in on wg0 comment 'homeserver: WireGuard clients' >/dev/null; echo "✔ ufw: allow in on wg0" ;;
    nftables)
      mkdir -p "$FW_NFT_PARTS"; echo 'iifname "wg0" accept' >"$FW_NFT_PARTS/20-wg0.nft"
      if [ -f "$FW_NFT_MAIN" ]; then fw_nft_load; echo "✔ nftables: wg0 accepted"
      else echo "✔ nftables: wg0 rule written; active once the firewall item is applied (make host-firewall)"; fi ;;
    none) echo "- no firewall: nothing blocks wg0 (wg0-zone step skipped)" ;;
  esac
}
fw_wg0_check() {
  case $(fw_backend) in
    firewalld)
      local z; z=$(firewall-cmd --permanent --get-zone-of-interface=wg0 2>/dev/null || true)
      [ "$z" = trusted ] && echo "ok wg0 trusted" || echo "bad wg0 zone: ${z:-none} (VPN clients can't reach 10.8.0.1)" ;;
    ufw)
      if [ ! -r /etc/ufw/user.rules ]; then echo "na ufw rules need root to read"
      elif grep -qE -- '-i wg0 .*-j ACCEPT|-A ufw-user-input -i wg0' /etc/ufw/user.rules; then echo "ok ufw allows in on wg0"
      else echo "bad ufw blocks wg0 (VPN clients can't reach 10.8.0.1)"; fi ;;
    nftables)
      if [ ! -f "$FW_NFT_MAIN" ]; then echo "na no homeserver nftables firewall: nothing blocks wg0"
      elif [ -f "$FW_NFT_PARTS/20-wg0.nft" ]; then echo "ok nftables accepts wg0"
      else echo "bad nftables blocks wg0 (VPN clients can't reach 10.8.0.1)"; fi ;;
    none) echo "na no firewall: nothing blocks wg0" ;;
  esac
}

# ── browser-lan-block's second half: browsers -> this host's own LAN IP (docker-proxy traffic, INPUT) ──
fw_lanblock() {  # fw_lanblock apply|undo <host-lan-ip> <ip>...
  local mode=$1 host=$2; shift 2
  local ip rule
  case $(fw_backend) in
    firewalld)
      for ip in "$@"; do
        rule="rule family=\"ipv4\" source address=\"$ip\" destination address=\"$host\" drop"
        if [ "$mode" = apply ]; then
          firewall-cmd --zone=docker --query-rich-rule="$rule" >/dev/null 2>&1 || firewall-cmd --zone=docker --permanent --add-rich-rule="$rule" >/dev/null
        else
          firewall-cmd --zone=docker --query-rich-rule="$rule" >/dev/null 2>&1 && firewall-cmd --zone=docker --permanent --remove-rich-rule="$rule" >/dev/null
        fi
      done
      firewall-cmd --reload >/dev/null
      echo "firewalld (zone docker): $mode $# rule(s) -> $host" ;;
    ufw)
      for ip in "$@"; do
        if [ "$mode" = apply ]; then ufw prepend deny from "$ip" to "$host" >/dev/null 2>&1 || ufw insert 1 deny from "$ip" to "$host" >/dev/null
        else ufw --force delete deny from "$ip" to "$host" >/dev/null 2>&1 || true; fi
      done
      echo "ufw: $mode $# rule(s) -> $host" ;;
    nftables)
      # A separate table: a drop in any input chain is final, so this works next to homeserver_fw or none.
      if [ "$mode" = apply ]; then
        local set; set=$(IFS=,; echo "$*")
        nft -f - <<EOF
table ip $FW_NFT_LANBLOCK
delete table ip $FW_NFT_LANBLOCK
table ip $FW_NFT_LANBLOCK {
  chain input {
    type filter hook input priority filter - 1; policy accept;
    ip saddr { $set } ip daddr $host drop
  }
}
EOF
      else nft delete table ip "$FW_NFT_LANBLOCK" 2>/dev/null || true; fi
      echo "nftables (table ip $FW_NFT_LANBLOCK): $mode $# rule(s) -> $host" ;;
    none) echo "no firewall: only the DOCKER-USER half applies (browsers can still reach $host's own ports)" ;;
  esac
}

# ── Makefile firewall-* targets ──
fw_status() {
  local b; b=$(fw_backend); echo "Firewall: $b"
  case $b in
    firewalld) local z; z=$(fw_zone); echo "Zone on the default-route interface: $z"; firewall-cmd --zone="$z" --list-all
               echo "wg0 zone: $(firewall-cmd --permanent --get-zone-of-interface=wg0 2>/dev/null || echo none)" ;;
    ufw) sudo ufw status verbose ;;
    nftables) sudo nft list table inet "$FW_NFT_TABLE" 2>/dev/null || echo "table inet $FW_NFT_TABLE not loaded (make host-firewall)" ;;
    none) echo "No firewall found (firewalld, ufw or nftables)" ;;
  esac
}
fw_open() {  # fw_open open|close <port>[/proto]
  local mode=$1 p=$2; fw_port_ok "$p" || return 1
  case $(fw_backend) in
    firewalld) local z; z=$(fw_zone)
      firewall-cmd --permanent --zone="$z" "--$( [ "$mode" = open ] && echo add || echo remove )-port=$p" && firewall-cmd --reload ;;
    ufw) if [ "$mode" = open ]; then ufw allow "${p/-/:}"; else ufw delete allow "${p/-/:}"; fi ;;
    nftables)
      [ -f "$FW_NFT_MAIN" ] || { echo "the homeserver nftables firewall isn't installed: make host-firewall first" >&2; return 1; }
      local f="$FW_NFT_PARTS/30-open.nft" line; line=$(fw_nft_port_rule "$p"); touch "$f"
      if [ "$mode" = open ]; then grep -qxF "$line" "$f" || echo "$line" >>"$f"
      else grep -vxF "$line" "$f" >"$f.tmp" || true; mv "$f.tmp" "$f"; fi
      fw_nft_load && echo "nftables: $mode $p" ;;
    none) echo "no firewall found" >&2; return 1 ;;
  esac
}
fw_allow_lan() {
  local lan=$1; [[ $lan =~ ^[0-9.]+/[0-9]+$ ]] || { echo "LAN=<subnet> needed, e.g. 192.168.1.0/24" >&2; return 1; }
  case $(fw_backend) in
    firewalld)
      firewall-cmd --permanent --new-zone=lan 2>/dev/null || true
      firewall-cmd --permanent --zone=lan --add-source="$lan"
      firewall-cmd --permanent --zone=lan --set-target=ACCEPT
      firewall-cmd --reload && firewall-cmd --zone=lan --list-all ;;
    ufw) ufw allow from "$lan" ;;
    nftables)
      [ -f "$FW_NFT_MAIN" ] || { echo "the homeserver nftables firewall isn't installed: make host-firewall first" >&2; return 1; }
      local f="$FW_NFT_PARTS/40-lan.nft" line="ip saddr $lan accept"; touch "$f"
      grep -qxF "$line" "$f" || echo "$line" >>"$f"; fw_nft_load && echo "nftables: trusting $lan" ;;
    none) echo "no firewall found" >&2; return 1 ;;
  esac
}

# Run as a command (not sourced).
if [ "${BASH_SOURCE[0]}" = "$0" ]; then
  set -euo pipefail
  cmd=${1:-}; shift || true
  case $cmd in
    backend) fw_backend ;;
    status) fw_status ;;
    open|close) [ -n "${1:-}" ] || { echo "usage: $0 $cmd <port>[/tcp|udp]" >&2; exit 1; }; fw_open "$cmd" "$1" ;;
    allow-lan) fw_allow_lan "${1:-}" ;;
    *) echo "usage: $0 backend|status|open <port>|close <port>|allow-lan <subnet>" >&2; exit 1 ;;
  esac
fi
