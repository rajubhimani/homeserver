#!/usr/bin/env bash
# One-time host setup (needs root) that makes a reboot safe for this stack.
# Idempotent — safe to re-run. See docs/08-maintenance.md "Boot safety".
#
#   sudo bash docker/host-boot-safety.sh                       # install every item below
#   sudo bash docker/host-boot-safety.sh --only firewall,dns   # just these items (names: --list)
#   bash docker/host-boot-safety.sh --list                     # item names, no root needed
#   bash docker/host-boot-safety.sh --check                    # which items are applied, no root needed
#   sudo bash docker/host-boot-safety.sh --revert firewall     # put an item back exactly as it was
#   sudo bash docker/host-boot-safety.sh --revert all          # every item (--remove is the same)
#   bash docker/host-boot-safety.sh --saved                    # which items have their original state saved
#
# All items (no --only, or --revert all): asks yes/no per item on a terminal, showing its current state.
# --yes skips the questions and takes every item; without a terminal and without --yes it refuses.
#
# Revert: the first time an item changes anything, the files it writes, the firewalld zone files it edits
# and the values it changes (sysctl, SELinux boolean, masked units, tuned profile, ...) are saved under
# $STATE_DIR (/var/lib/homeserver-host/original/<item>/). Later runs never overwrite that copy, so --revert
# always returns to the state from before homeserver first touched the item. An item applied before this
# existed (no saved copy) is reverted by removing what the script installed.
#
# `make host-setup` runs it with the settings from the root .env (HOST_DATA_MOUNTS, HOST_MEDIA_MOUNTS);
# `make host-<item>` runs one item. Overrides come in as environment variables, see "Settings" below.
#
# 1. docker.service waits for the data drives. Both are 'nofail' in fstab, so
#    the host boots without them, and Docker used to start ~9s before
#    /mnt/mydata finished mounting -- containers then bind-mounted the empty
#    directory *under* the mountpoint on the root disk.
#    - REQUIRED_MOUNTS (repo + service_data): hard requirement -- Docker does
#      not start at all if it's missing. Better than writing to the wrong disk.
#    - MEDIA_MOUNTS (media drive): also a hard requirement for Docker, since
#      Jellyfin/Nextcloud/Immich bind paths on it and dockerd's own autostart
#      bypasses homeserver.py's mount check. Trade-off: a dead media disk
#      keeps the whole stack down until it is fixed or the drop-in removed.
# 2. net.ipv4.ip_nonlocal_bind=1 -- every prod service also publishes on
#    10.8.0.1, which only exists once the wg-easy *container* has brought up
#    wg0. Without this, anything Docker autostarts before wg-easy fails with
#    "cannot assign requested address" and is never retried.
# 3. homeserver-mount-watch.timer -- every 5 min, alerts via ntfy if a data
#    drive is unmounted or read-only (NTFS falls back to read-only after a
#    Windows Fast Startup/hibernate; Immich then fails every upload silently).
#    Installed outside the repo so it still runs if /mnt/mydata is missing.
# 4. homeserver-docker-forward.service -- Docker sets the host's iptables
#    FORWARD policy to DROP and only whitelists its own bridges, which
#    silently kills forwarding for everything else on the host: libvirt VMs
#    on virbr0 (VM gets a DHCP lease but no internet) and wg-easy
#    full-tunnel clients on wg0. This re-allows those interfaces in
#    DOCKER-USER (the one chain Docker never rewrites) every time Docker
#    starts -- but traffic from them *to* Docker's bridges is RETURNed to
#    Docker's own rules first, so VMs/VPN clients still can't reach
#    unpublished container ports directly. See docs/09-firewall.md
#    "Docker vs. VMs and the VPN".
# 5. SATA link power management kept at max_performance. With power saving
#    on (Fedora's tuned 'balanced' profile sets alpm=med_power_with_dipm, and
#    overrides the kernel's ahci.mobile_lpm_policy), the system SSD (WD Green)
#    failed to wake its link: 98 'SError: { PHYRdyChg CommWake }' / 'hard
#    resetting link' errors in a day, then the OS disk dropped and the host
#    froze (2026-10-02). SMART was clean. A tuned child profile keeps tuned
#    from re-enabling it; a udev rule covers hosts without tuned. See
#    docs/08-maintenance.md "System freezes / SSD drops off the bus".
# 6. The host never sleeps. GNOME's default suspends an idle desktop after 15
#    minutes, even on mains power: on 2026-10-05 the machine slept (S3) from
#    10:19 to 16:07, every container froze, the Cloudflare tunnel's connections
#    were dead on wake-up and every public site answered 530. Masking the sleep
#    targets makes suspend/hibernate impossible for every user and the login
#    screen. See docs/08-maintenance.md "The host went to sleep".
# 7. Nightly backup at 03:00: `homeserver.py prod backup running` stops each running service for a few
#    seconds, snapshots it onto the HDD (service_data/backup, newest BACKUP_RETENTION kept) and starts it
#    again, so after an SSD wipe or a bad day at most yesterday's data is lost (after the 2026-10-05
#    reinstall Docker's volumes were gone and only the three-day-old snapshots remained). Persistent: a
#    night the machine was off runs at the next boot. A failure alerts through the same ntfy path as item 3.
# 8. SELinux boolean virt_use_fusefs=on. /mnt/media is NTFS via ntfs-3g (fuseblk), which SELinux labels
#    fusefs_t; without the boolean QEMU/libvirt VMs get "Permission denied" opening an ISO there even though
#    the file is rwxrwxrwx (hit 2026-10-06, virt-manager Win11 install). FUSE can't be relabelled, so the
#    boolean is the fix. No-op on hosts without SELinux.
# 9. Host firewall default-deny inbound (firewalld). The zone on the default-route interface must not
#    allow a broad port range: with a real public IPv6 address (this host has one) every allowed port is
#    internet-reachable, and GNOME Remote Desktop's RDP (3389) + dev-mode Docker ports were exposed that way
#    (2026-09-04, docs/09-firewall.md). The fix was done by hand and lost in the 2026-10-04 reinstall, so it
#    lives here now: remove the 1025-65535 tcp/udp allows, keep only WireGuard's port, and enable
#    masquerade (wg-easy full-tunnel clients need it). Guacamole is unaffected: guacd reaches the host over
#    the Docker bridges, which are in firewalld's 'docker' zone (target ACCEPT). --remove deliberately does
#    NOT reopen the range. No-op on hosts without firewalld.
# 10. wg-easy host prerequisites (docs/services/wg-easy.md, "Prerequisites" 2-3): the iptable_nat/ip6table_nat
#    modules (without them wg-quick fails: "can't initialize iptables table 'nat'") and IPv6 forwarding. wg-easy
#    runs network_mode: host, so none of this can be set from the container. Both persist across reboots.
# 11. Public DNS servers next to the router's. The host resolves only through the router (192.168.1.1) and
#    two ISP IPv6 servers; on 2026-10-06 those timed out (cloudflared: "lookup region1.v2.argotunnel.com: i/o
#    timeout" at 10:30/11:00/12:26 IST, the watchdog's "Could not resolve host" later) and the public sites
#    degraded for hours. systemd-resolved's DNS= adds global servers that are tried together with the per-link
#    ones and fail over on timeout (man resolved.conf). NOT FallbackDNS=: that is only used when no other
#    server is known, so it never helps against a flaky one. Docker containers inherit it through
#    /run/systemd/resolve/resolv.conf when they are (re)created. Trade-off: some lookups leave via
#    Cloudflare/Quad9 instead of the ISP resolver.
# 12. inotify limits. Every container's containerd-shim holds inotify instances; Linux's default of 128
#    per user ran out with the whole stack up ("failed to create inotify fd: too many open files",
#    containers crash-looping, systemd itself "Too many open files"). Raised to 1024 instances / 524288
#    watches. Not undone by --remove: lowering it again only brings the failure back.
#    See docs/08-maintenance.md "Host inotify limits".
# 13. wg0 in firewalld's 'trusted' zone. firewalld doesn't zone wg0 by itself, so tunnel traffic to
#    10.8.0.1:<port> fell through to the locked-down default zone (item 9) and was dropped silently:
#    services tested fine from the host while a connected VPN client got nothing. docs/09-firewall.md
#    "Restoring fast direct access, safely".
# 14. browser-lan-block.service: the remote-browser containers (Browser Hub) can reach the internet but
#    not the LAN or this host's LAN IP. It doesn't travel with a clone or a reinstall: on 2026-09-26 the
#    host had been running without it. Needs the 'homeserver' Docker network to exist (start the stack
#    once first). docs/services/browser-hub.md.
set -euo pipefail

# ── Settings (environment overrides; `make` passes them from the root .env) ──
# Data drives Docker must wait for. Paths that aren't an /etc/fstab mount point are dropped (a fresh
# machine without them would otherwise get a Docker that refuses to start).
REQUIRED_MOUNTS="${HOST_DATA_MOUNTS-/mnt/mydata}"
MEDIA_MOUNTS="${HOST_MEDIA_MOUNTS-/mnt/media}"
INOTIFY_INSTANCES="${INOTIFY_INSTANCES:-1024}"
INOTIFY_WATCHES="${INOTIFY_WATCHES:-524288}"

ITEMS="mounts nonlocal-bind mount-watch docker-forward sata-power no-sleep nightly-backup selinux firewall wireguard dns inotify wg0-zone browser-lan-block"
MODE=apply ONLY="" ASSUME_YES=0
while [ $# -gt 0 ]; do
  case "$1" in
    --remove) MODE=revert ;;                # = --revert with every item
    --revert) MODE=revert; ONLY="${2:-}"; [ "$ONLY" = all ] && ONLY=""; shift ;;
    --revert=*) MODE=revert; ONLY="${1#--revert=}"; [ "$ONLY" = all ] && ONLY="" ;;
    --saved) MODE=saved ;;
    --only) ONLY="${2:-}"; shift ;;
    --only=*) ONLY="${1#--only=}" ;;
    --list) echo "$ITEMS" | tr ' ' '\n'; exit 0 ;;
    --check) MODE=check ;;
    --yes|-y) ASSUME_YES=1 ;;
    *) echo "Unknown argument: $1 (use --only <item,...>, --revert <item,...|all>, --saved, --check, --list)" >&2; exit 1 ;;
  esac
  shift
done
for i in ${ONLY//,/ }; do
  case " $ITEMS " in *" $i "*) ;; *) echo "Unknown item '$i'. Items: $ITEMS" >&2; exit 1 ;; esac
done
want() { [ -z "$ONLY" ] || case ",$ONLY," in *",$1,"*) true ;; *) false ;; esac; }

fstab_mounts() {  # keep only the paths that are mount points in /etc/fstab
  local keep="" m
  for m in $1; do
    if findmnt --fstab -n "$m" >/dev/null 2>&1; then keep="$keep $m"
    else echo "- $m is not an /etc/fstab mount point here: left out" >&2; fi
  done
  echo "${keep# }"
}
REQUIRED_MOUNTS=$(fstab_mounts "$REQUIRED_MOUNTS")
MEDIA_MOUNTS=$(fstab_mounts "$MEDIA_MOUNTS")
WATCH_MOUNTS="$REQUIRED_MOUNTS${MEDIA_MOUNTS:+ $MEDIA_MOUNTS}"

REPO_ROOT="$(cd "$(dirname "$0")/.." && pwd)"
DROPIN=/etc/systemd/system/docker.service.d/wait-for-data-mounts.conf
SYSCTL=/etc/sysctl.d/90-homeserver-nonlocal-bind.conf
DNS_DROPIN=/etc/systemd/resolved.conf.d/90-homeserver-dns.conf
PUBLIC_DNS="1.1.1.1 9.9.9.9"
WG_MODULES=/etc/modules-load.d/wg-easy.conf
WG_SYSCTL=/etc/sysctl.d/99-wg-easy.conf
WATCH_BIN=/usr/local/bin/homeserver-mount-watch
WATCH_ENV=/etc/homeserver-mount-watch.env
WATCH_UNIT=/etc/systemd/system/homeserver-mount-watch
BACKUP_BIN=/usr/local/bin/homeserver-nightly-backup
BACKUP_UNIT=/etc/systemd/system/homeserver-nightly-backup
FWD_BIN=/usr/local/bin/homeserver-docker-forward
FWD_UNIT=/etc/systemd/system/homeserver-docker-forward.service
# Non-Docker interfaces that must keep forwarding through Docker's DROP policy.
# Missing interfaces are fine (rules match by name, no error) -- e.g. no VMs yet.
# '+' is iptables' interface wildcard: virbr+ = every libvirt network (virt-manager, GNOME Boxes system
# session), vboxnet+ = VirtualBox host-only, vmnet+ = VMware, lxdbr+/incusbr+ = LXD/Incus, wg0 = wg-easy.
# Override with HOST_FORWARD_IFACES in the root .env. (VirtualBox/QEMU user-mode NAT needs nothing: it
# uses ordinary host sockets, not forwarding.)
FORWARD_ALLOW_IFACES="${HOST_FORWARD_IFACES:-virbr+ vboxnet+ vmnet+ lxdbr+ incusbr+ wg0}"
WG_PORT=51820   # wg-easy's WireGuard UDP port (set in wg-easy's admin UI, default 51820)
ALPM_RULE=/etc/udev/rules.d/90-homeserver-sata-alpm.rules
TUNED_PROFILE=balanced-nolpm
PPD_CONF=/etc/tuned/ppd.conf
# Newer tuned (2.23+) reads custom profiles from /etc/tuned/profiles/, older from /etc/tuned/.
if [ -d /etc/tuned/profiles ]; then TUNED_DIR=/etc/tuned/profiles/$TUNED_PROFILE; else TUNED_DIR=/etc/tuned/$TUNED_PROFILE; fi
INOTIFY_SYSCTL=/etc/sysctl.d/90-homeserver-inotify.conf
LANBLOCK_BIN=/usr/local/bin/browser-lan-block.sh
LANBLOCK_UNIT=/etc/systemd/system/browser-lan-block.service

# ── --check: report each item's state, read-only, no root needed ──
# ── Item status: calls ok/bad/na <item> <message>; the caller decides what they do ──
fwd() { command -v firewall-cmd >/dev/null && systemctl is-active --quiet firewalld; }
check_item() {
  local item=$1
  case $item in
    mounts)
      if [ -z "$WATCH_MOUNTS" ]; then na mounts "no data-drive mount points configured"
      elif [ -f "$DROPIN" ] && grep -q "RequiresMountsFor=$WATCH_MOUNTS\$" "$DROPIN"; then ok mounts "Docker waits for $WATCH_MOUNTS"
      else bad mounts "Docker doesn't wait for $WATCH_MOUNTS at boot"; fi ;;
    nonlocal-bind)
      [ "$(sysctl -n net.ipv4.ip_nonlocal_bind)" = 1 ] && ok nonlocal-bind "net.ipv4.ip_nonlocal_bind=1" || bad nonlocal-bind "10.8.0.1 binds fail until wg-easy is up" ;;
    mount-watch)
      systemctl is-enabled --quiet homeserver-mount-watch.timer 2>/dev/null && ok mount-watch "timer enabled" || bad mount-watch "no alert when a data drive drops" ;;
    docker-forward)
      systemctl is-enabled --quiet homeserver-docker-forward.service 2>/dev/null && ok docker-forward "VMs/VPN clients forward past Docker" || bad docker-forward "VMs and full-tunnel VPN clients get no internet" ;;
    sata-power)
      pol=$(cat /sys/class/scsi_host/host*/link_power_management_policy 2>/dev/null | sort -u | tr '\n' ' ')
      if [ -z "$pol" ]; then na sata-power "no SATA hosts"
      elif [ "$pol" = "max_performance " ]; then ok sata-power "max_performance"
      else bad sata-power "link power saving on ($pol)"; fi ;;
    no-sleep)
      [ "$(systemctl is-enabled suspend.target 2>/dev/null)" = masked ] && ok no-sleep "suspend masked" || bad no-sleep "the host can suspend" ;;
    nightly-backup)
      systemctl is-enabled --quiet homeserver-nightly-backup.timer 2>/dev/null && ok nightly-backup "03:00 timer enabled" || bad nightly-backup "no nightly snapshots" ;;
    selinux)
      if command -v getsebool >/dev/null && getsebool virt_use_fusefs >/dev/null 2>&1; then
        getsebool virt_use_fusefs | grep -q 'on$' && ok selinux "virt_use_fusefs on" || bad selinux "VMs can't open ISOs on FUSE/NTFS"
      else na selinux "no SELinux"; fi ;;
    firewall)
      if fwd; then
        wan_if=$(ip route show default | awk '/^default/ {print $5; exit}')
        zone=$(firewall-cmd --get-zone-of-interface="$wan_if" 2>/dev/null || firewall-cmd --get-default-zone)
        ports=$(firewall-cmd --permanent --zone="$zone" --list-ports 2>/dev/null)
        case " $ports " in *1025-65535*) bad firewall "zone $zone opens 1025-65535 ($ports)" ;; *) ok firewall "zone $zone ports: ${ports:-none}" ;; esac
      else na firewall "firewalld not active"; fi ;;
    wireguard)
      lsmod | grep -q '^ip6table_nat' && [ "$(sysctl -n net.ipv6.conf.all.forwarding)" = 1 ] && ok wireguard "NAT modules + IPv6 forwarding" || bad wireguard "wg-easy can't NAT/forward" ;;
    dns)
      [ -f "$DNS_DROPIN" ] && ok dns "public DNS next to the router's" || bad dns "only the router/ISP resolvers" ;;
    inotify)
      i=$(sysctl -n fs.inotify.max_user_instances); w=$(sysctl -n fs.inotify.max_user_watches)
      [ "$i" -ge "$INOTIFY_INSTANCES" ] && [ "$w" -ge "$INOTIFY_WATCHES" ] && ok inotify "instances=$i watches=$w" || bad inotify "instances=$i watches=$w (need $INOTIFY_INSTANCES/$INOTIFY_WATCHES)" ;;
    wg0-zone)
      if fwd; then
        z=$(firewall-cmd --permanent --get-zone-of-interface=wg0 2>/dev/null || true)
        [ "$z" = trusted ] && ok wg0-zone "wg0 trusted" || bad wg0-zone "wg0 zone: ${z:-none} (VPN clients can't reach 10.8.0.1)"
      else na wg0-zone "firewalld not active"; fi ;;
    browser-lan-block)
      systemctl is-enabled --quiet browser-lan-block.service 2>/dev/null && ok browser-lan-block "enabled" || bad browser-lan-block "remote browsers can reach the LAN" ;;
  esac
}
describe() {  # one line: what the item does
  case $1 in
    mounts) echo "Docker waits for the data drives at boot ($WATCH_MOUNTS)" ;;
    nonlocal-bind) echo 'allow binding 10.8.0.1 before wg-easy is up' ;;
    mount-watch) echo 'ntfy alert every 5 min while a data drive is unmounted/read-only' ;;
    docker-forward) echo 'VMs (libvirt, VirtualBox, VMware, LXD, Incus) and VPN clients keep internet next to Docker' ;;
    sata-power) echo 'keep SATA links at max_performance (SSD dropping off the bus froze the host)' ;;
    no-sleep) echo 'never suspend/hibernate (masks the sleep targets)' ;;
    nightly-backup) echo 'snapshot every running service at 03:00' ;;
    selinux) echo 'SELinux virt_use_fusefs=on (VMs can open ISOs on NTFS/FUSE drives)' ;;
    firewall) echo "firewalld default-deny inbound: close 1025-65535, open only WireGuard ($WG_PORT/udp)" ;;
    wireguard) echo 'wg-easy prerequisites: NAT kernel modules + IPv6 forwarding' ;;
    dns) echo "public DNS ($PUBLIC_DNS) next to the router's resolvers" ;;
    inotify) echo "inotify limits $INOTIFY_INSTANCES instances / $INOTIFY_WATCHES watches ('too many open files')" ;;
    wg0-zone) echo "WireGuard's wg0 in firewalld's trusted zone (VPN clients reach 10.8.0.1)" ;;
    browser-lan-block) echo 'remote-browser containers cannot reach the LAN' ;;
  esac
}

if [ "$MODE" = check ]; then
  fails=0
  ok()   { printf '  \033[32m✔\033[0m %-18s %s\n' "$1" "$2"; }
  bad()  { printf '  \033[31m✖\033[0m %-18s %s  ->  make host-%s\n' "$1" "$2" "$1"; fails=$((fails + 1)); }
  na()   { printf '  - %-18s %s\n' "$1" "$2"; }
  for item in $ITEMS; do
    want "$item" && check_item "$item"
  done
  [ "$fails" = 0 ] && echo "All checked items are applied." || echo "$fails item(s) not applied. Fix one with the make target shown, or all with: make host-setup"
  exit $((fails > 0))
fi

if [ "$MODE" = saved ]; then
  for it in $ITEMS; do
    if [ -e "/var/lib/homeserver-host/original/$it/.saved" ]; then echo "  $it: original saved $(cat "/var/lib/homeserver-host/original/$it/.saved")"
    else echo "  $it: -"; fi
  done
  exit 0
fi

[ "$(id -u)" -eq 0 ] || { echo "Run as root: sudo $0 $*" >&2; exit 1; }

# ── Original-state capture (first apply of each item only) and revert ──
STATE_DIR=/var/lib/homeserver-host/original
CAP=""
capture()  { CAP="$STATE_DIR/$1"; if [ -e "$CAP/.saved" ]; then CAP=""; else rm -rf "$CAP"; mkdir -p "$CAP/files" "$CAP/vals"; fi; }
cap_files() { [ -n "$CAP" ] || return 0; local f; for f in "$@"; do
  if [ -e "$f" ]; then mkdir -p "$CAP/files$(dirname "$f")"; cp -a "$f" "$CAP/files$f"; else echo "$f" >>"$CAP/absent"; fi; done; }
cap_val()  { [ -n "$CAP" ] || return 0; local k=$1; shift; "$@" >"$CAP/vals/$k" 2>/dev/null || true; }
cap_done() { [ -n "$CAP" ] && { date -Is >"$CAP/.saved"; echo "  (original state saved: $CAP)"; }; CAP=""; }
saved()    { [ -e "$STATE_DIR/$1/.saved" ]; }
val()      { cat "$STATE_DIR/$1/vals/$2" 2>/dev/null; }
restore_files() {  # put every captured file back, delete the ones that didn't exist before
  local d="$STATE_DIR/$1" f
  [ -d "$d/files" ] && (cd "$d/files" && find . -mindepth 1 -maxdepth 64 \( -type f -o -type l \) -print) | while read -r f; do
    f=${f#.}; rm -rf "$f"; mkdir -p "$(dirname "$f")"; cp -a "$d/files$f" "$f"; done
  [ -f "$d/absent" ] && while read -r f; do rm -rf "$f"; done <"$d/absent"
  return 0
}
fw_on() { command -v firewall-cmd >/dev/null && systemctl is-active --quiet firewalld; }
drop_watch_env() {  # shared by mount-watch and nightly-backup: remove only when neither timer is left
  systemctl is-enabled --quiet homeserver-mount-watch.timer 2>/dev/null || systemctl is-enabled --quiet homeserver-nightly-backup.timer 2>/dev/null || rm -f "$WATCH_ENV"
}

revert_item() {
  local it=$1 how="restored the saved original"
  saved "$it" || how="no saved original (applied before revert existed): removed what this script installed"
  case $it in
    mounts) saved "$it" && restore_files "$it" || rm -f "$DROPIN"; systemctl daemon-reload ;;
    nonlocal-bind)
      saved "$it" && restore_files "$it" || rm -f "$SYSCTL"
      sysctl -qw net.ipv4.ip_nonlocal_bind="$(val "$it" v || echo 0)" ;;
    mount-watch)
      systemctl disable --now homeserver-mount-watch.timer 2>/dev/null || true
      saved "$it" && restore_files "$it" || rm -f "$WATCH_BIN" "$WATCH_UNIT.service" "$WATCH_UNIT.timer"
      systemctl daemon-reload; drop_watch_env ;;
    docker-forward)
      [ -x "$FWD_BIN" ] && "$FWD_BIN" undo || true
      systemctl disable homeserver-docker-forward.service 2>/dev/null || true
      saved "$it" && restore_files "$it" || rm -f "$FWD_BIN" "$FWD_UNIT"
      systemctl daemon-reload ;;
    sata-power)
      if saved "$it"; then
        restore_files "$it"
        [ -n "$(val "$it" tuned)" ] && command -v tuned-adm >/dev/null && tuned-adm profile "$(val "$it" tuned)" || true
        val "$it" policies | while read -r f v; do [ -e "$f" ] && echo "$v" >"$f" 2>/dev/null || true; done
      else
        rm -f "$ALPM_RULE"
        if command -v tuned-adm >/dev/null; then
          if [ -f "$PPD_CONF" ] && grep -q "^balanced=$TUNED_PROFILE$" "$PPD_CONF"; then sed -i "s/^balanced=$TUNED_PROFILE$/balanced=balanced/" "$PPD_CONF"
          elif tuned-adm active 2>/dev/null | grep -q ": $TUNED_PROFILE$"; then tuned-adm profile balanced; fi
        fi
      fi
      rm -rf "$TUNED_DIR" 2>/dev/null; saved "$it" && restore_files "$it"
      systemctl try-restart tuned-ppd tuned 2>/dev/null || true ;;
    no-sleep)
      if saved "$it"; then
        val "$it" masked | while read -r t st; do [ "$st" = masked ] || systemctl unmask "$t" >/dev/null 2>&1 || true; done
      else systemctl unmask sleep.target suspend.target hibernate.target hybrid-sleep.target >/dev/null 2>&1 || true; fi ;;
    nightly-backup)
      systemctl disable --now homeserver-nightly-backup.timer 2>/dev/null || true
      saved "$it" && restore_files "$it" || rm -f "$BACKUP_BIN" "$BACKUP_UNIT.service" "$BACKUP_UNIT.timer"
      systemctl daemon-reload; drop_watch_env ;;
    selinux)
      if command -v setsebool >/dev/null && getsebool virt_use_fusefs >/dev/null 2>&1; then
        setsebool -P virt_use_fusefs "$(val "$it" sebool || echo off)"; fi ;;
    firewall)
      if ! saved "$it"; then echo "  ! firewall: no saved original. Re-open ports by hand if you really want to: make firewall-open PORT=<n>/<proto>"; return 0; fi
      echo "  ! firewall: restoring the zone as it was before the lockdown. If that allowed 1025-65535, every dev port is public again on IPv6."
      restore_files "$it"; fw_on && firewall-cmd --reload >/dev/null ;;
    wireguard)
      saved "$it" && restore_files "$it" || rm -f "$WG_MODULES" "$WG_SYSCTL"
      read -r a d < <(val "$it" fwd | tr '\n' ' ') || true
      sysctl -qw net.ipv6.conf.all.forwarding="${a:-0}" net.ipv6.conf.default.forwarding="${d:-0}"
      echo "  (the NAT kernel modules stay loaded until the next reboot)" ;;
    dns) saved "$it" && restore_files "$it" || rm -f "$DNS_DROPIN"; systemctl try-restart systemd-resolved 2>/dev/null || true ;;
    inotify)
      if saved "$it"; then restore_files "$it"; sysctl -qw fs.inotify.max_user_instances="$(val "$it" inst)" fs.inotify.max_user_watches="$(val "$it" watches)"
      else rm -f "$INOTIFY_SYSCTL"; sysctl -q --system; fi ;;
    wg0-zone)
      if saved "$it"; then restore_files "$it"
      elif fw_on && [ "$(firewall-cmd --permanent --get-zone-of-interface=wg0 2>/dev/null || true)" = trusted ]; then
        firewall-cmd --permanent --zone=trusted --remove-interface=wg0 >/dev/null; fi
      fw_on && firewall-cmd --reload >/dev/null ;;
    browser-lan-block)
      [ -x "$LANBLOCK_BIN" ] && "$LANBLOCK_BIN" undo || true
      systemctl disable browser-lan-block.service 2>/dev/null || true
      saved "$it" && restore_files "$it" || rm -f "$LANBLOCK_BIN" "$LANBLOCK_UNIT"
      systemctl daemon-reload ;;
  esac
  rm -rf "${STATE_DIR:?}/$it"   # reverted: the next apply saves a fresh original
  echo "✔ reverted $it ($how)"
}

# ── All items: ask per item (yes/no) unless --yes ──
choose_items() {  # $1 = apply|revert. Leaves ONLY as the chosen items.
  [ -z "$ONLY" ] || return 0              # items named explicitly: no questions
  [ "$ASSUME_YES" = 1 ] && return 0
  if [ ! -t 0 ]; then
    echo "No terminal to ask on: pass --yes (make ... YES=1) to $1 every item, or name them (--only/--revert <item,...>)" >&2; exit 1
  fi
  local picked="" item def ans q
  ok() { ST=ok; MSG=$2; }; bad() { ST=bad; MSG=$2; }; na() { ST=na; MSG=$2; }
  echo "Answer y or n for each item (Enter = the capital letter):"
  for item in $ITEMS; do
    ST=""; MSG=""; check_item "$item"
    if [ "$1" = apply ]; then
      if [ "$ST" = na ]; then printf '  - %-18s not applicable here (%s)\n' "$item" "$MSG"; continue; fi
      if [ "$ST" = ok ]; then def=n q="re-apply"; else def=y q="apply"; fi
    else
      if ! saved "$item" && [ "$ST" != ok ]; then continue; fi   # nothing of ours to revert
      def=n q="revert"
      saved "$item" && q="revert to the saved original" || q="revert (no saved original: remove what was installed)"
    fi
    printf '\n  %s: %s\n    now: %s %s\n    %s? [%s] ' "$item" "$(describe "$item")" "$(case $ST in ok) echo applied: ;; *) echo 'not applied:' ;; esac)" "$MSG" "$q" "$([ $def = y ] && echo Y/n || echo y/N)"
    read -r ans </dev/tty || ans=""
    case "${ans:-$def}" in y|Y|yes|YES) picked="$picked,$item" ;; esac
  done
  ONLY=${picked#,}
  echo
  [ -n "$ONLY" ] || { echo "Nothing selected, nothing changed."; exit 0; }
  echo "Going to $1: $ONLY"
}

if [ "$MODE" = revert ]; then
  choose_items revert
  for it in $ITEMS; do want "$it" && revert_item "$it"; done
  exit 0
fi

choose_items apply

# ── 1. Docker waits for data mounts ──
if want mounts; then
capture mounts; cap_files "$DROPIN"; cap_done
if [ -z "$REQUIRED_MOUNTS$MEDIA_MOUNTS" ]; then
  rm -f "$DROPIN"
  echo "- no data-drive mount points (HOST_DATA_MOUNTS/HOST_MEDIA_MOUNTS) in /etc/fstab: Docker start ordering skipped"
else
mkdir -p "$(dirname "$DROPIN")"
cat >"$DROPIN" <<EOF
# Installed by homeserver docker/host-boot-safety.sh -- see that script.
[Unit]
RequiresMountsFor=$WATCH_MOUNTS
EOF
echo "✔ $DROPIN (RequiresMountsFor=$WATCH_MOUNTS)"
fi
fi

# ── 2. Allow binding 10.8.0.1 before wg0 exists ──
if want nonlocal-bind; then
capture nonlocal-bind; cap_files "$SYSCTL"; cap_val v sysctl -n net.ipv4.ip_nonlocal_bind; cap_done
echo "net.ipv4.ip_nonlocal_bind = 1" >"$SYSCTL"
sysctl -q -p "$SYSCTL"
echo "✔ $SYSCTL (net.ipv4.ip_nonlocal_bind=$(sysctl -n net.ipv4.ip_nonlocal_bind))"
fi

# ── Shared: ntfy settings used by items 3 and 7 ──
if want mount-watch || want nightly-backup; then
# Uses the stack's ntfy alert token/topic (services/ntfy/.env). Its URL points at the container name
# (http://ntfy/...), which the host can't resolve -- use ntfy's published port.
token=$(sed -n 's/^NTFY_ALERT_TOKEN=//p' "$REPO_ROOT/services/ntfy/.env" 2>/dev/null || true)
topic=$(sed -n 's|^NTFY_ALERT_URL=.*/||p' "$REPO_ROOT/services/ntfy/.env" 2>/dev/null || true)
cat >"$WATCH_ENV" <<EOF
WATCH_MOUNTS="$WATCH_MOUNTS"
NTFY_URL=http://127.0.0.1:8118/${topic:-homeserver-alerts}
NTFY_TOKEN=$token
EOF
chmod 600 "$WATCH_ENV"
[ -n "$token" ] || echo "⚠ No NTFY_ALERT_TOKEN in services/ntfy/.env -- edit $WATCH_ENV, alerts will only go to the journal"
fi

# ── 3. Mount watchdog → ntfy ──
if want mount-watch; then
capture mount-watch; cap_files "$WATCH_BIN" "$WATCH_UNIT.service" "$WATCH_UNIT.timer"; cap_done
cat >"$WATCH_BIN" <<'EOF'
#!/usr/bin/env bash
# Alerts (ntfy + journal) if a homeserver data drive is unmounted or read-only.
# Installed by docker/host-boot-safety.sh. Re-alerts at most every 6h per problem.
. /etc/homeserver-mount-watch.env
state=/run/homeserver-mount-watch; mkdir -p "$state"
for m in $WATCH_MOUNTS; do
  if ! mountpoint -q "$m"; then problem="not mounted"
  elif findmnt -no OPTIONS "$m" | tr ',' '\n' | grep -qx ro; then problem="mounted read-only"
  else rm -f "$state/${m//\//_}"; continue; fi
  msg="$m is $problem -- services using it are failing or writing to the wrong disk. See docs/08-maintenance.md 'Boot safety'."
  echo "$msg"
  stamp="$state/${m//\//_}"
  if [ -f "$stamp" ] && [ $(( $(date +%s) - $(stat -c %Y "$stamp") )) -lt 21600 ]; then continue; fi
  if [ -n "$NTFY_TOKEN" ] && curl -fsS -m 10 -H "Authorization: Bearer $NTFY_TOKEN" \
      -H "Title: Homeserver data drive problem" -H "Priority: high" -H "Tags: warning,floppy_disk" \
      -d "$msg" "$NTFY_URL" >/dev/null; then
    touch "$stamp"
  fi
done
EOF
chmod 755 "$WATCH_BIN"

cat >"$WATCH_UNIT.service" <<EOF
[Unit]
Description=Homeserver data-drive mount check (alerts via ntfy)
[Service]
Type=oneshot
ExecStart=$WATCH_BIN
EOF
cat >"$WATCH_UNIT.timer" <<EOF
[Unit]
Description=Run homeserver data-drive mount check every 5 minutes
[Timer]
OnBootSec=3min
OnUnitActiveSec=5min
[Install]
WantedBy=timers.target
EOF
systemctl daemon-reload
systemctl enable --now homeserver-mount-watch.timer >/dev/null
echo "✔ homeserver-mount-watch.timer enabled (watching: $WATCH_MOUNTS)"

systemctl start homeserver-mount-watch.service
fi

# ── 4. Let VMs (libvirt/VirtualBox/VMware/LXD/Incus bridges) and VPN clients (wg0) forward despite Docker's DROP ──
if want docker-forward; then
capture docker-forward; cap_files "$FWD_BIN" "$FWD_UNIT"; cap_done
cat >"$FWD_BIN" <<EOF
#!/usr/bin/env bash
# Installed by homeserver docker/host-boot-safety.sh -- see that script, item 4.
#   homeserver-docker-forward apply|undo   (idempotent)
set -uo pipefail
IFACES="$FORWARD_ALLOW_IFACES"
EOF
cat >>"$FWD_BIN" <<'EOF'
rules() {  # one rule per line, in the order they must sit in DOCKER-USER
  for i in $IFACES; do
    echo "-i $i -o docker0 -j RETURN"   # to containers: Docker's own rules decide
    echo "-i $i -o br-+ -j RETURN"
    echo "-i $i -j ACCEPT"              # everything else (internet, LAN): allow
    echo "-o $i -m conntrack --ctstate RELATED,ESTABLISHED -j ACCEPT"
  done
}
case "${1:-apply}" in
  apply)
    iptables -N DOCKER-USER 2>/dev/null || true
    rules | while read -r r; do
      iptables -C DOCKER-USER $r 2>/dev/null || iptables -A DOCKER-USER $r
    done
    echo "DOCKER-USER forwarding allowed for: $IFACES" ;;
  undo)
    rules | while read -r r; do
      while iptables -C DOCKER-USER $r 2>/dev/null; do iptables -D DOCKER-USER $r; done
    done
    echo "DOCKER-USER forwarding rules removed for: $IFACES" ;;
  *) echo "Usage: $0 [apply|undo]" >&2; exit 1 ;;
esac
EOF
chmod 755 "$FWD_BIN"

# PartOf + WantedBy=docker.service: re-runs every time Docker (re)starts,
# since Docker re-asserts its FORWARD DROP policy on every start.
cat >"$FWD_UNIT" <<EOF
[Unit]
Description=Allow libvirt VMs and WireGuard clients to forward past Docker's FORWARD DROP policy
After=docker.service
PartOf=docker.service
[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart=$FWD_BIN apply
ExecStop=$FWD_BIN undo
[Install]
WantedBy=docker.service
EOF
systemctl daemon-reload
systemctl enable homeserver-docker-forward.service >/dev/null
systemctl restart homeserver-docker-forward.service
echo "✔ homeserver-docker-forward.service enabled + applied ($FORWARD_ALLOW_IFACES)"
fi

# ── 5. SATA link power management: max_performance ──
if want sata-power; then
capture sata-power; cap_files "$ALPM_RULE" "$PPD_CONF" "$TUNED_DIR/tuned.conf"
cap_val tuned sh -c "tuned-adm active 2>/dev/null | sed -n 's/^Current active profile: //p'"
cap_val policies sh -c 'for f in /sys/class/scsi_host/host*/link_power_management_policy; do [ -e "$f" ] && echo "$f $(cat "$f")"; done'
cap_done
# udev: applies to every SATA host as it appears (all hosts, tuned or not).
cat >"$ALPM_RULE" <<'EOF'
# Installed by homeserver docker/host-boot-safety.sh -- see that script, item 5.
ACTION=="add", SUBSYSTEM=="scsi_host", KERNEL=="host*", ATTR{link_power_management_policy}="max_performance"
EOF
for p in /sys/class/scsi_host/host*/link_power_management_policy; do
  [ -e "$p" ] && echo max_performance >"$p" 2>/dev/null || true
done
echo "✔ $ALPM_RULE (applied now to every SATA port)"

# tuned re-applies its profile's alpm= after udev, so it needs its own profile.
if command -v tuned-adm >/dev/null; then
  mkdir -p "$TUNED_DIR"
  cat >"$TUNED_DIR/tuned.conf" <<'EOF'
# Installed by homeserver docker/host-boot-safety.sh -- see that script, item 5.
[main]
summary=balanced, but SATA links stay at max_performance (link power saving froze the host)
include=balanced

[scsi_host]
alpm=max_performance
EOF
  if [ -f "$PPD_CONF" ]; then
    # tuned-ppd: the desktop's "Balanced" power mode maps to this profile.
    # Only the [profiles] line; [battery]'s balanced=balanced-battery is untouched.
    sed -i "s/^balanced=balanced$/balanced=$TUNED_PROFILE/" "$PPD_CONF"
    systemctl try-restart tuned-ppd tuned 2>/dev/null || true
  elif tuned-adm active 2>/dev/null | grep -q ": balanced$"; then
    tuned-adm profile "$TUNED_PROFILE"
  fi
  active=$(tuned-adm active 2>/dev/null | sed -n 's/^Current active profile: //p' || true)
  if [ "$active" = "$TUNED_PROFILE" ]; then
    echo "✔ tuned profile $TUNED_PROFILE active ($TUNED_DIR)"
  else
    echo "⚠ tuned's active profile is '$active', not $TUNED_PROFILE -- if it sets alpm= (balanced/powersave do), switch: tuned-adm profile $TUNED_PROFILE"
  fi
fi
fi

# ── 6. Never suspend ──
if want no-sleep; then
capture no-sleep
cap_val masked sh -c 'for t in sleep.target suspend.target hibernate.target hybrid-sleep.target; do echo "$t $(systemctl is-enabled $t 2>/dev/null)"; done'
cap_done
systemctl mask sleep.target suspend.target hibernate.target hybrid-sleep.target >/dev/null
echo "✔ sleep, suspend, hibernate and hybrid-sleep targets masked (the host stays up)"
fi

# ── 7. Nightly backup ──
if want nightly-backup; then
capture nightly-backup; cap_files "$BACKUP_BIN" "$BACKUP_UNIT.service" "$BACKUP_UNIT.timer"; cap_done
OWNER="${SUDO_USER:-$(stat -c %U "$REPO_ROOT")}"
cat >"$BACKUP_BIN" <<EOF
#!/usr/bin/env bash
# Nightly snapshot of every running service (docker/host-boot-safety.sh, item 7). Runs as root so it can
# read the ntfy settings; the backup itself runs as $OWNER, who owns the repo and the snapshots.
. /etc/homeserver-mount-watch.env
out=\$(runuser -u $OWNER -- bash -lc 'cd "$REPO_ROOT" && uv run homeserver.py prod backup running --no-wg' 2>&1); rc=\$?
printf '%s\n' "\$out" | sed 's/\x1b\[[0-9;]*m//g' | tail -25
if [ \$rc -ne 0 ] || printf '%s' "\$out" | grep -q -E 'FAILED|✖'; then
  msg="Nightly backup had failures (exit \$rc). Read: journalctl -u homeserver-nightly-backup"
  [ -n "\$NTFY_TOKEN" ] && curl -fsS -m 10 -H "Authorization: Bearer \$NTFY_TOKEN" -H "Title: Homeserver nightly backup failed" \\
    -H "Priority: high" -H "Tags: warning,floppy_disk" -d "\$msg" "\$NTFY_URL" >/dev/null
  exit 1
fi
EOF
chmod 755 "$BACKUP_BIN"
cat >"$BACKUP_UNIT.service" <<EOF
[Unit]
Description=Homeserver nightly backup (snapshot every running service onto the HDD)
After=docker.service
Requires=docker.service
RequiresMountsFor=$REQUIRED_MOUNTS
[Service]
Type=oneshot
ExecStart=$BACKUP_BIN
TimeoutStartSec=3h
EOF
cat >"$BACKUP_UNIT.timer" <<EOF
[Unit]
Description=Homeserver nightly backup at 03:00
[Timer]
OnCalendar=*-*-* 03:00:00
Persistent=true
[Install]
WantedBy=timers.target
EOF
systemctl daemon-reload
systemctl enable --now homeserver-nightly-backup.timer >/dev/null
echo "✔ homeserver-nightly-backup.timer enabled (03:00 daily, runs as $OWNER)"
fi

# ── 8. SELinux: let VMs read the NTFS (FUSE) media drive ──
if want selinux; then
capture selinux; cap_val sebool sh -c "getsebool virt_use_fusefs 2>/dev/null | awk '{print \$3}'"; cap_done
if command -v setsebool >/dev/null && getsebool virt_use_fusefs >/dev/null 2>&1; then
  setsebool -P virt_use_fusefs on
  echo "✔ SELinux virt_use_fusefs=$(getsebool virt_use_fusefs | awk '{print $3}') (VMs can open ISOs on /mnt/media)"
else
  echo "- SELinux virt_use_fusefs: not applicable on this host (skipped)"
fi
fi

# ── 9. Host firewall: default-deny inbound, only WireGuard open ──
if want firewall; then
if command -v firewall-cmd >/dev/null && systemctl is-active --quiet firewalld; then
  wan_if=$(ip route show default | awk '/^default/ {print $5; exit}')
  zone=$(firewall-cmd --get-zone-of-interface="$wan_if" 2>/dev/null || true)
  [ -n "$zone" ] || zone=$(firewall-cmd --get-default-zone)
  capture firewall; cap_val zone echo "$zone"; cap_files "/etc/firewalld/zones/$zone.xml"; cap_done
  changed=0
  for proto in tcp udp; do
    if firewall-cmd --permanent --zone="$zone" --query-port="1025-65535/$proto" >/dev/null 2>&1; then
      firewall-cmd --permanent --zone="$zone" --remove-port="1025-65535/$proto" >/dev/null; changed=1
    fi
  done
  if ! firewall-cmd --permanent --zone="$zone" --query-port="$WG_PORT/udp" >/dev/null 2>&1; then
    firewall-cmd --permanent --zone="$zone" --add-port="$WG_PORT/udp" >/dev/null; changed=1
  fi
  if ! firewall-cmd --permanent --zone="$zone" --query-masquerade >/dev/null 2>&1; then
    firewall-cmd --permanent --zone="$zone" --add-masquerade >/dev/null; changed=1
  fi
  [ "$changed" = 0 ] || firewall-cmd --reload >/dev/null
  echo "✔ firewalld zone '$zone' ($wan_if): ports=$(firewall-cmd --zone="$zone" --list-ports) masquerade=$(firewall-cmd --zone="$zone" --query-masquerade)"
else
  echo "- firewalld not active: host firewall step skipped"
fi
fi

# ── 10. wg-easy host prerequisites: NAT modules + IPv6 forwarding ──
if want wireguard; then
capture wireguard; cap_files "$WG_MODULES" "$WG_SYSCTL"
cap_val fwd sh -c 'sysctl -n net.ipv6.conf.all.forwarding; sysctl -n net.ipv6.conf.default.forwarding'; cap_done
printf 'iptable_nat\nip6table_nat\n' >"$WG_MODULES"
modprobe -a iptable_nat ip6table_nat
printf 'net.ipv6.conf.all.forwarding=1\nnet.ipv6.conf.default.forwarding=1\n' >"$WG_SYSCTL"
sysctl -q -p "$WG_SYSCTL"
echo "✔ $WG_MODULES + $WG_SYSCTL (ip6table_nat loaded: $(lsmod | grep -c '^ip6table_nat'), ipv6 forwarding=$(sysctl -n net.ipv6.conf.all.forwarding))"
fi

# ── 11. Public DNS next to the router's ──
if want dns; then
capture dns; cap_files "$DNS_DROPIN"; cap_done
if systemctl is-active --quiet systemd-resolved; then
  mkdir -p "$(dirname "$DNS_DROPIN")"
  printf '# Installed by homeserver docker/host-boot-safety.sh -- see item 11 there.\n[Resolve]\nDNS=%s\n' "$PUBLIC_DNS" >"$DNS_DROPIN"
  systemctl restart systemd-resolved
  echo "✔ $DNS_DROPIN (global DNS: $(resolvectl status | awk '/^Global/{g=1} g&&/DNS Servers/{sub(/.*DNS Servers: /,""); print; exit}'))"
else
  echo "- systemd-resolved not active: public DNS step skipped"
fi
fi

# ── 12. inotify limits for many containers ──
if want inotify; then
capture inotify; cap_files "$INOTIFY_SYSCTL"
cap_val inst sysctl -n fs.inotify.max_user_instances; cap_val watches sysctl -n fs.inotify.max_user_watches; cap_done
cat >"$INOTIFY_SYSCTL" <<EOF
# Installed by homeserver docker/host-boot-safety.sh -- see that script, item 12.
fs.inotify.max_user_instances = $INOTIFY_INSTANCES
fs.inotify.max_user_watches = $INOTIFY_WATCHES
EOF
sysctl -q -p "$INOTIFY_SYSCTL"
got_i=$(sysctl -n fs.inotify.max_user_instances); got_w=$(sysctl -n fs.inotify.max_user_watches)
echo "✔ $INOTIFY_SYSCTL (max_user_instances=$got_i, max_user_watches=$got_w)"
# A file sorting later in /etc/sysctl.d can set lower values again at boot: check what a full reload gives.
sysctl -q --system
[ "$(sysctl -n fs.inotify.max_user_instances)" -ge "$INOTIFY_INSTANCES" ] || echo "⚠ another sysctl file lowers fs.inotify.max_user_instances after a reload: grep -r inotify /etc/sysctl.d /etc/sysctl.conf"
fi

# ── 13. WireGuard's wg0 in firewalld's trusted zone ──
if want wg0-zone; then
if command -v firewall-cmd >/dev/null && systemctl is-active --quiet firewalld; then
  cur=$(firewall-cmd --permanent --get-zone-of-interface=wg0 2>/dev/null || true)
  capture wg0-zone; cap_files /etc/firewalld/zones/trusted.xml ${cur:+"/etc/firewalld/zones/$cur.xml"}; cap_done
  if [ "$cur" != trusted ]; then
    [ -z "$cur" ] || firewall-cmd --permanent --zone="$cur" --remove-interface=wg0 >/dev/null
    firewall-cmd --permanent --zone=trusted --add-interface=wg0 >/dev/null
    firewall-cmd --reload >/dev/null
  fi
  echo "✔ wg0 in firewalld zone: $(firewall-cmd --permanent --get-zone-of-interface=wg0)"
else
  echo "- firewalld not active: wg0 zone step skipped"
fi
fi

# ── 14. Remote browsers can't reach the LAN ──
if want browser-lan-block; then
capture browser-lan-block; cap_files "$LANBLOCK_BIN" "$LANBLOCK_UNIT"; cap_done
if ! command -v firewall-cmd >/dev/null || ! systemctl is-active --quiet firewalld; then
  echo "- firewalld not active: browser LAN block skipped (it needs firewalld's 'docker' zone)"
elif ! docker network inspect homeserver >/dev/null 2>&1; then
  echo "⚠ browser LAN block skipped: Docker network 'homeserver' not found yet. Start the stack once, then: make host-browser-lan-block"
else
  install -m 755 "$REPO_ROOT/services/nginx-plain/browser-lan-block.sh" "$LANBLOCK_BIN"
  install -m 644 "$REPO_ROOT/services/nginx-plain/browser-lan-block.service" "$LANBLOCK_UNIT"
  systemctl daemon-reload
  systemctl enable browser-lan-block.service >/dev/null
  systemctl restart browser-lan-block.service
  echo "✔ browser-lan-block.service enabled + applied ($(iptables -S DOCKER-USER | grep -c -- '--ctorigdst') DOCKER-USER rules)"
fi
fi

if [ -n "$ONLY" ]; then echo; echo "Done ($ONLY). Status of every item: make host-check"; exit 0; fi
echo
echo "Done. Docker's mount ordering applies from the next boot; check with:"
echo "  systemctl show docker -p RequiresMountsFor -p After | tr ' ' '\\n' | grep mnt"
echo "  journalctl -u homeserver-mount-watch -n 5"
echo "  sudo iptables -S DOCKER-USER     # VM/VPN forwarding rules (item 4)"
echo "  grep . /sys/class/scsi_host/host*/link_power_management_policy   # item 5: max_performance"
echo "  systemctl is-enabled suspend.target      # item 6: masked"
echo "  systemctl list-timers homeserver-nightly-backup   # item 7: next 03:00 run"
echo "  getsebool virt_use_fusefs                # item 8: on"
echo "  resolvectl status | sed -n 1,8p          # item 11: Global DNS Servers: $PUBLIC_DNS"
echo "  lsmod | grep -E 'iptable_nat|ip6table_nat'   # item 10: both loaded (wg-easy)"
echo "  firewall-cmd --list-all                  # item 9: ports = $WG_PORT/udp only, masquerade: yes"
echo "  sysctl fs.inotify.max_user_instances     # item 12: $INOTIFY_INSTANCES"
echo "  firewall-cmd --get-zone-of-interface=wg0 # item 13: trusted"
echo "  systemctl is-active browser-lan-block    # item 14: active"
