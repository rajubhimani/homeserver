# Makefile: short, single-purpose commands for installing and running the homeserver.
#
# A thin wrapper only. Every target calls homeserver.py, a script in docker/, or a plain
# docker/firewall command; no stack logic lives here, so homeserver.py stays the one place
# behaviour is defined (AGENTS.md). Run `make` or `make help` for the list.
#
#   make install                  set up a fresh clone (uv, .env, git hooks, network)
#   make host-check               which host fixes are applied
#   make host-setup               apply every host fix (asks for your sudo password once)
#   make host-firewall            ...or just one of them
#   make up-core                  start a tier            (ENV=prod to override HOMESERVER_ENV)
#   make up s="nextcloud immich"  start services          (g=notes for a group)
#   make models-pull              download the Ollama models listed in services/ollama/.env

SHELL := bash
.DEFAULT_GOAL := help
MAKEFLAGS += --no-print-directory

# ── Settings ────────────────────────────────────────────────────────────────
# Read KEY from an env file (last assignment wins), without sourcing it.
# A .env value the way Docker Compose (and homeserver.py's env_value) reads it: the last KEY= line, inside the
# quotes when quoted, else up to a " #" comment. HASH: a bare # would start a make comment.
HASH := \#
envget = $(shell sed -nE 's/^[[:space:]]*$(1)[[:space:]]*=[[:space:]]*//p' $(2) 2>/dev/null | tail -n1 \
  | sed -E -e 's/^"([^"]*)".*/\1/;t' -e "s/^'([^']*)'.*/\1/;t" -e 's/[[:space:]]+$(HASH).*//' -e 's/[[:space:]]+$$//')

ENV               ?= $(or $(call envget,HOMESERVER_ENV,.env),dev)
# The fstab drives DATA_DIR / MEDIA_DIR (root .env) live on, for the host fixes. Override on the command line.
HOST_DATA_MOUNTS  ?= $(shell $(HS) paths --mounts data 2>/dev/null)
HOST_MEDIA_MOUNTS ?= $(shell $(HS) paths --mounts media 2>/dev/null)
HOST_FORWARD_IFACES ?= $(call envget,HOST_FORWARD_IFACES,.env)
HOST_FIREWALL       ?= $(call envget,HOST_FIREWALL,.env)
HOST_FIREWALL_ALLOW ?= $(call envget,HOST_FIREWALL_ALLOW,.env)
# Settings both host scripts and docker/firewall.sh read (root .env), passed through sudo.
FW_ENV = $(if $(HOST_FORWARD_IFACES),HOST_FORWARD_IFACES="$(HOST_FORWARD_IFACES)") \
         $(if $(HOST_FIREWALL),HOST_FIREWALL="$(HOST_FIREWALL)") \
         $(if $(HOST_FIREWALL_ALLOW),HOST_FIREWALL_ALLOW="$(HOST_FIREWALL_ALLOW)")
FW     = sudo env $(FW_ENV) bash docker/firewall.sh
SUBNET            := $(or $(call envget,HOMESERVER_SUBNET,.env),172.19.0.0/16)
WG_PORT           ?= 51820

HAS_UV := $(shell command -v uv 2>/dev/null)
comma  := ,
PY     := $(if $(HAS_UV),uv run,python3)
HS     := $(PY) homeserver.py

# What to act on: s="svc1 svc2" | g=<group> | t=<tier>. ARGS passes extra flags (--no-backup, --yes, ...).
TARGET      = $(strip $(s) $(if $(g),group:$(g)) $(t))
need_target = $(if $(TARGET),,$(error Say what to act on: s="nextcloud immich", g=notes or t=core))

TIERS := min core monitoring daily browser office automation-ai extra all

# Every update snapshots first, so `make rollback` has the pre-update data to go back to.
PRE_SNAPSHOT = $(if $(NO_SNAPSHOT),,$(HS) $(ENV) backup $(TARGET) $(ARGS) && )

HOST_SCRIPT = sudo env HOST_DATA_MOUNTS="$(HOST_DATA_MOUNTS)" HOST_MEDIA_MOUNTS="$(HOST_MEDIA_MOUNTS)" $(FW_ENV) \
              bash docker/host-boot-safety.sh
host_item   = $(HOST_SCRIPT) --only $(1)

OLLAMA_MODELS ?= $(call envget,OLLAMA_PULL_MODELS,services/ollama/.env)
OLLAMA        := docker exec ollama ollama

# ── Help ────────────────────────────────────────────────────────────────────
##@ Help
.PHONY: help
help: ## List every command with what it does
	@awk 'BEGIN {FS = ":.*## "} \
	  /^##@/ {printf "\n\033[1m%s\033[0m\n", substr($$0, 5)} \
	  /^[a-zA-Z0-9_-]+:.*## / {printf "  \033[36m%-24s\033[0m %s\n", $$1, $$2} \
	  /^#: / {n = $$0; sub(/^#: /, "", n); sub(/ ##.*/, "", n); printf "  \033[36m%-24s\033[0m %s\n", n, $$2}' $(MAKEFILE_LIST)
	@printf '\n  Variables: ENV=dev|prod (now: %s)  s="svc ..."  g=<group>  t=<tier>  ARGS="--yes ..."\n' "$(ENV)"
	@printf '  Tier targets: up-|down-|restart-|update-|backup-|precreate-  + %s\n\n' "$(TIERS)"

# ── Install ─────────────────────────────────────────────────────────────────
##@ Install (fresh clone)
.PHONY: install prereqs tools-docker tools-uv env env-all env-check check-config git-hooks network paths
install: prereqs ## Set up a fresh clone: Python env, root .env, git hooks, Docker network
	$(if $(HAS_UV),uv sync,@echo "uv not found: using python3 directly (make tools-uv to install it)")
	@$(MAKE) env git-hooks network
	@echo
	@echo "Next:"
	@echo "  1. edit .env (DOMAIN, HOMESERVER_ENV, DATA_DIR/MEDIA_DIR/BACKUP_ROOT: required)   see INSTALL.md"
	@echo "  2. make host-check, then make host-setup (or single host-* targets)"
	@echo "  3. make env s=<service> for each service you start, fill in its .env"
	@echo "  4. make up-min, then make up-core"

prereqs: ## Check that docker, docker compose, git and python/uv are installed
	@ok=1; \
	for c in docker git; do command -v $$c >/dev/null && echo "✔ $$c" || { echo "✖ $$c missing"; ok=0; }; done; \
	docker compose version >/dev/null 2>&1 && echo "✔ docker compose" || { echo "✖ docker compose plugin missing"; ok=0; }; \
	docker info >/dev/null 2>&1 && echo "✔ docker daemon reachable as $$USER" || { echo "✖ can't talk to Docker (running? user in the docker group?)"; ok=0; }; \
	if command -v uv >/dev/null; then echo "✔ uv"; elif command -v python3 >/dev/null; then echo "✔ python3 (uv recommended)"; else echo "✖ neither uv nor python3"; ok=0; fi; \
	[ $$ok = 1 ] || { echo "Install what's missing: make tools-docker / make tools-uv"; exit 1; }

tools-docker: ## Install Docker Engine + compose (get.docker.com), add you to the docker group
	@if command -v docker >/dev/null; then echo "Docker already installed: $$(docker --version)"; else \
	  curl -fsSL https://get.docker.com | sudo sh; fi
	sudo usermod -aG docker "$$USER"
	sudo systemctl enable --now docker
	@echo "Log out and back in (or run: newgrp docker) so the group change applies."

tools-uv: ## Install uv (Python runner used by homeserver.py)
	@command -v uv >/dev/null && echo "uv already installed: $$(uv --version)" || curl -LsSf https://astral.sh/uv/install.sh | sh

env: ## Create the root .env (and s="svc ..." service .env files: passwords generated, existing values kept)
	@if [ ! -f .env ]; then cp .env.example .env && chmod 600 .env && echo "created .env: edit DOMAIN etc. (or run make setup)"; else echo "✔ .env exists"; fi
	@[ -z "$(s)" ] || $(HS) env $(s)
	@[ -n "$(s)" ] || $(MAKE) env-check

env-all: ## Write every missing service .env (passwords generated) and add keys new in each .env.example
	@$(HS) env $(notdir $(patsubst %/.env.example,%,$(wildcard services/*/.env.example)))

env-check: ## List services that have no .env yet, and fix .env permissions (600)
	@chmod 600 .env services/*/.env 2>/dev/null || true
	@missing=$$(for ex in services/*/.env.example; do d=$${ex%/.env.example}; [ -f $$d/.env ] || basename $$d; done | tr '\n' ' '); \
	  [ -z "$$missing" ] && echo "✔ every service has a .env" || echo "No .env yet (make env s=<name> before starting): $$missing"

check-config: ## Check .env files against their .env.example without starting anything [s=<service>] (default: every service with a .env)
	@$(HS) check-config --env $(ENV) $(s)

paths: ## Where data, media and backups go (DATA_DIR/MEDIA_DIR/BACKUP_ROOT in .env) and which drives they're on
	@$(HS) paths

git-hooks: ## Use the repo's git hooks (.githooks: checks kubernetes/generated is in sync)
	git config core.hooksPath .githooks
	@chmod +x .githooks/* 2>/dev/null || true

network: ## Create the shared 'homeserver' Docker network (HOMESERVER_SUBNET) if missing
	@docker network inspect homeserver >/dev/null 2>&1 \
	  && echo "✔ network homeserver: $$(docker network inspect homeserver --format '{{range .IPAM.Config}}{{.Subnet}}{{end}}')" \
	  || { docker network create --subnet "$(SUBNET)" homeserver >/dev/null && echo "created network homeserver ($(SUBNET))"; }

# ── Host setup (sudo) ───────────────────────────────────────────────────────
##@ Host setup: every fix the stack needed, one target each (asks for your sudo password)
.PHONY: host-check host-setup host-revert host-saved host-mounts host-nonlocal-bind host-mount-watch host-docker-forward \
        host-sata-power host-no-sleep host-nightly-backup host-selinux host-firewall host-wireguard host-dns \
        host-inotify host-wg0-zone host-browser-lan-block

host-check: ## Show which host fixes are applied (read-only, no sudo)
	@env HOST_DATA_MOUNTS="$(HOST_DATA_MOUNTS)" HOST_MEDIA_MOUNTS="$(HOST_MEDIA_MOUNTS)" $(FW_ENV) bash docker/host-boot-safety.sh --check || true

host-setup: ## Go through ALL host fixes, yes/no for each (YES=1: apply all, no questions)
	$(HOST_SCRIPT) $(if $(YES),--yes)
	@-gsettings set org.gnome.settings-daemon.plugins.power sleep-inactive-ac-type 'nothing' 2>/dev/null || true

host-revert: ## Go through ALL host fixes, yes/no to put each back as it was (YES=1: all)
	$(HOST_SCRIPT) --revert all $(if $(YES),--yes)

#: host-revert-<item> ## Put one fix back exactly as it was, e.g. host-revert-firewall, host-revert-dns
host-revert-%:
	$(HOST_SCRIPT) --revert $*

host-saved: ## Which host fixes have their original state saved (what a revert goes back to)
	@bash docker/host-boot-safety.sh --saved

host-inotify: ## Raise inotify limits to 1024 instances / 524288 watches ("too many open files")
	$(call host_item,inotify)

host-firewall: ## Firewall default-deny (only WireGuard open) + VMs/VPN keep internet next to Docker
	$(call host_item,firewall$(comma)docker-forward)

host-wg0-zone: ## Put WireGuard's wg0 in firewalld's trusted zone (VPN clients reach 10.8.0.1)
	$(call host_item,wg0-zone)

host-browser-lan-block: ## Block the remote-browser containers from reaching the LAN
	$(call host_item,browser-lan-block)

host-docker-forward: ## Only the VM/VPN internet part of host-firewall (libvirt, VirtualBox, VMware, LXD, Incus)
	$(call host_item,docker-forward)

host-mounts: ## Docker waits for the drives DATA_DIR/MEDIA_DIR are on at boot
	$(call host_item,mounts)

host-mount-watch: ## Alert via ntfy every 5 min while a data drive is unmounted/read-only
	$(call host_item,mount-watch)

host-nonlocal-bind: ## Allow binding 10.8.0.1 before wg-easy is up (net.ipv4.ip_nonlocal_bind)
	$(call host_item,nonlocal-bind)

host-wireguard: ## wg-easy prerequisites: NAT kernel modules + IPv6 forwarding
	$(call host_item,wireguard)

host-dns: ## Add public DNS (1.1.1.1, 9.9.9.9) next to the router's resolvers
	$(call host_item,dns)

host-no-sleep: ## Never suspend/hibernate (masks sleep targets, GNOME idle suspend off)
	$(call host_item,no-sleep)
	@-gsettings set org.gnome.settings-daemon.plugins.power sleep-inactive-ac-type 'nothing' 2>/dev/null || true

host-sata-power: ## Keep SATA links at max_performance (SSD dropping off the bus froze the host)
	$(call host_item,sata-power)

host-nightly-backup: ## Snapshot every running service at 03:00 (systemd timer)
	$(call host_item,nightly-backup)

host-selinux: ## SELinux virt_use_fusefs=on (VMs can open ISOs on the NTFS media drive)
	$(call host_item,selinux)

##@ Docker engine limits (docker/.env)
.PHONY: docker-limits-check docker-limits-apply docker-limits-status
docker-limits-check: ## Show the CPU/memory/disk caps that would be applied (read-only)
	@[ -f docker/.env ] || { cp docker/.env.example docker/.env && echo "created docker/.env: edit it first"; }
	$(PY) docker/docker-limits.py check

docker-limits-apply: ## Apply CPU + memory + log-rotation caps to Docker (restarts Docker)
	$(PY) docker/docker-limits.py apply

docker-limits-status: ## Show the caps currently in effect
	$(PY) docker/docker-limits.py status

# ── Firewall ────────────────────────────────────────────────────────────────
##@ Firewall
.PHONY: firewall-status firewall-exposure firewall-open firewall-close firewall-allow-lan
firewall-status: ## Show the inbound firewall rules (firewalld, ufw or nftables: docker/firewall.sh)
	@env $(FW_ENV) bash docker/firewall.sh status

firewall-exposure: ## List container ports published beyond 127.0.0.1 and public IPv6 listeners
	@echo "Container ports bound to every interface (dev mode; public if the host has IPv6):"
	@docker ps --format '  {{.Names}} -> {{.Ports}}' | grep -E '0\.0\.0\.0|:::|\[::\]' || echo "  none"
	@echo "Global IPv6 addresses on this host:"
	@ip -6 addr show scope global | awk '/inet6/ {print "  " $$2}' | grep . || echo "  none"

firewall-open: ## Open a port inbound: make firewall-open PORT=51820/udp
	@[ -n "$(PORT)" ] || { echo "PORT=<n>/<tcp|udp> needed"; exit 1; }
	@$(FW) open $(PORT)

firewall-close: ## Close a port inbound: make firewall-close PORT=3389/tcp
	@[ -n "$(PORT)" ] || { echo "PORT=<n>/<tcp|udp> needed"; exit 1; }
	@$(FW) close $(PORT)

firewall-allow-lan: ## Trust your LAN subnet (direct access without the VPN): LAN=192.168.1.0/24
	@[ -n "$(LAN)" ] || { echo "LAN=<subnet> needed, e.g. LAN=192.168.1.0/24"; exit 1; }
	@$(FW) allow-lan $(LAN)

# ── Your stack ──────────────────────────────────────────────────────────────
##@ Your stack (stack.toml, written by setup; ENV=dev|prod, ARGS="...")
.PHONY: setup plan why start stop add remove
setup: ## Guided setup: five questions, then every .env written and the apps started [ARGS="--answers stack.toml"]
	$(HS) setup $(ARGS)
plan: ## What would start and why, memory against RAM [s="apps" or a quick start: me|family|company|developer]
	$(HS) plan $(s) $(ARGS)
why: ## Why an app runs (or would): in your stack, the base, needed by or support of another app, e.g. make why s=clamav
	$(HS) why $(s)
start: ## Start everything in your stack, in order (what is running is left alone)
	$(HS) start --env $(ENV) $(ARGS)
stop: ## Stop every app in your stack, snapshots first (the base stays up) [ARGS="--no-backup --with-dependents"]
	$(HS) stop --env $(ENV) $(ARGS)
add: ## Add apps to your stack and start them, e.g. make add s=jellyfin
	$(HS) add $(s) --env $(ENV) $(ARGS)
remove: ## Take apps out of your stack and stop them (data kept), e.g. make remove s=jellyfin
	$(HS) remove $(s) --env $(ENV) $(ARGS)

# ── Services ────────────────────────────────────────────────────────────────
##@ Services (s="svc ..." | g=<group> | t=<tier>, ENV=dev|prod, ARGS="...")
.PHONY: up down restart logs update backup restore restore-host-config rollback rollback-config snapshots reset dump precreate migrate
up: ## Start services, e.g. make up s="nextcloud immich"
	$(need_target)$(HS) $(ENV) up $(TARGET) $(ARGS)
down: ## Stop (snapshots first), e.g. make down s=nextcloud ARGS=--no-backup
	$(need_target)$(HS) $(ENV) down $(TARGET) $(ARGS)
restart: ## Restart services, e.g. make restart g=notes
	$(need_target)$(HS) $(ENV) restart $(TARGET) $(ARGS)
logs: ## Follow logs, e.g. make logs s=nextcloud
	$(need_target)$(HS) $(ENV) logs $(TARGET) $(ARGS)
update: ## Snapshot, then pull new images + recreate, e.g. make update s=immich (NO_SNAPSHOT=1 skips it)
	$(need_target)$(PRE_SNAPSHOT)$(HS) $(ENV) update $(TARGET) $(ARGS)
backup: ## Snapshot now, e.g. make backup s=vaultwarden
	$(need_target)$(HS) $(ENV) backup $(TARGET) $(ARGS)
restore: ## Restore newest snapshot, e.g. make restore s=x [SNAP=<timestamp>] [ARGS=--with-config]
	$(need_target)$(HS) $(ENV) restore $(TARGET) $(if $(SNAP),--snapshot $(SNAP)) $(ARGS)
restore-host-config: ## Put the root .env back from <BACKUP_ROOT>/_host/ [FROM=<backup folder>] [SNAP=<timestamp>] [ARGS=--with-config]
	$(HS) restore-host-config $(if $(FROM),--from $(FROM)) $(if $(SNAP),--snapshot $(SNAP)) $(ARGS)
rollback: ## Undo an update: config from git (REF=HEAD) + data from the newest snapshot (SNAP=<ts>)
	@[ -n "$(s)" ] || { echo 's=<service> needed (one or more)'; exit 1; }
	@for x in $(s); do $(PY) scripts/rollback_pins.py $$x $(or $(REF),HEAD); done; \
	read -rp "Roll back $(s) to the config above and restore $(if $(SNAP),snapshot $(SNAP),the newest snapshot)? [y/N] " a; \
	if [ "$$a" != y ]; then echo "Cancelled, nothing changed."; exit 0; fi; \
	for x in $(s); do $(PY) scripts/rollback_pins.py $$x $(or $(REF),HEAD) --apply || exit 1; done; \
	$(HS) $(ENV) restore $(s) $(if $(SNAP),--snapshot $(SNAP)) $(ARGS)
rollback-config: ## Only the config part of rollback (git REF=HEAD + .env), data untouched
	@[ -n "$(s)" ] || { echo 's=<service> needed'; exit 1; }
	@for x in $(s); do $(PY) scripts/rollback_pins.py $$x $(or $(REF),HEAD) --apply; done
snapshots: ## List snapshots, e.g. make snapshots s=vaultwarden
	$(need_target)$(HS) $(ENV) snapshots $(TARGET)
reset: ## Snapshot + wipe to fresh, e.g. make reset s=x (asks you to type 'reset')
	$(need_target)$(HS) $(ENV) reset $(TARGET) $(ARGS)
dump: ## Dump databases to DATA_DIR/db_dump, e.g. make dump s=nextcloud
	$(need_target)$(HS) $(ENV) dump $(TARGET) $(ARGS)
migrate: ## Move a service's Postgres to a new image from its latest dump, e.g. make migrate s=forgejo (ARGS="--image <tag>")
	$(need_target)$(HS) $(ENV) migrate $(TARGET) $(ARGS)
precreate: ## Create containers without starting (shows in Portainer)
	$(need_target)$(HS) $(ENV) precreate $(TARGET) $(ARGS)

##@ Web page (setup, apps and backups in the browser, on this computer only)
.PHONY: web
web: ## Open the server's web page: prints a link (ARGS="--port 9000" for another port)
	@command -v uv >/dev/null || { echo "The web page needs uv: make tools-uv"; exit 1; }
	@uv run --group web python -m web $(ARGS)

##@ Backup drive (every app on another disk: encrypted, only changes are added, photos included)
.PHONY: backups backups-setup backups-save backups-restore backups-list backups-check backups-password
backups: ## Every app, when it was last saved, and whether a reset is safe
	$(HS) backups
backups-setup: ## Choose the backup drive and make the password (or connect an existing one)
	$(HS) backups setup $(ARGS)
backups-save: ## Save everything now, or one app: make backups-save s=immich
	$(HS) backups save $(or $(s),all) $(ARGS)
backups-restore: ## Bring an app back: make backups-restore s=immich [DATE=2026-12-31] (s=all: everything)
	@[ -n "$(s)" ] || { echo "s=<app> needed (or s=all)"; exit 1; }
	$(HS) backups restore $(s) $(if $(DATE),--date $(DATE)) $(ARGS)
backups-list: ## The saved copies of one app: make backups-list s=immich
	$(HS) backups list $(s)
backups-check: ## Read part of the backups back to find damage (ARGS=--full: all of it)
	$(HS) backups check $(ARGS)
backups-password: ## Show the backup password, to write it on paper
	$(HS) backups password

##@ Tiers (each tier also starts the tiers below it; down stops only that tier)
TIER_ACTIONS := up down restart update backup precreate
$(foreach a,$(TIER_ACTIONS),$(eval .PHONY: $(addprefix $(a)-,$(TIERS))))
$(foreach a,$(TIER_ACTIONS),$(foreach t,$(TIERS),$(eval $(a)-$(t): ; $(if $(filter update,$(a)),$$(if $$(NO_SNAPSHOT),,$(HS) $$(ENV) backup $(t) $$(ARGS) && ))$(HS) $$(ENV) $(a) $(t) $$(ARGS))))
#: up-<tier> ## Start a tier and the ones below it: up-min, up-core, up-daily, ... up-all
#: down-<tier> ## Stop only that tier: down-core, ... (down-all stops everything)
#: restart-<tier> ## Restart a tier: restart-core, ...
#: update-<tier> ## Snapshot, then pull new images + recreate a tier: update-core, ...
#: backup-<tier> ## Snapshot a tier now: backup-core, ...
#: precreate-<tier> ## Create a tier's containers without starting them

.PHONY: update-running backup-running
update-running: ## Snapshot, then update only the services that are running now
	$(if $(NO_SNAPSHOT),,$(HS) $(ENV) backup running $(ARGS) && )$(HS) $(ENV) update running $(ARGS)
backup-running: ## Snapshot every running service now (what the nightly timer does)
	$(HS) $(ENV) backup running $(ARGS)

##@ Status & maintenance
.PHONY: status list-up list-down fix-network gc orphaned-volumes archive
status: ## Every service, tier by tier, marking which are running
	$(HS) status
list-up: ## Only running services
	$(HS) list up
list-down: ## Only stopped services
	$(HS) list down
fix-network: ## Reattach containers that fell off the 'homeserver' network
	$(HS) fix-network $(ARGS)
gc: ## Reclaim Docker disk space (prune; asks first)
	$(HS) gc $(ARGS)
orphaned-volumes: ## List volumes no compose.yml declares (ARGS=--yes removes them)
	$(HS) orphaned-volumes $(or $(s),all) $(ARGS)
archive: ## Off-machine copy of secrets + service_data: make archive DEST=/run/media/...
	@[ -n "$(DEST)" ] || { echo "DEST=<folder> needed"; exit 1; }
	$(HS) archive "$(DEST)"

# ── Ollama models ───────────────────────────────────────────────────────────
##@ Ollama models (container 'ollama' must be running: make up s=ollama)
.PHONY: models-list models-ps models-pull models-rm models-rm-all models-update
models-list: ## Installed models
	$(OLLAMA) list
models-ps: ## Models loaded in memory right now
	$(OLLAMA) ps
models-pull: ## Download m="a b" or else OLLAMA_PULL_MODELS from services/ollama/.env
	@list="$(or $(m),$(OLLAMA_MODELS))"; [ -n "$$list" ] || { echo "No models: pass m=\"tag ...\" or set OLLAMA_PULL_MODELS"; exit 1; }; \
	for x in $$list; do echo "── $$x"; $(OLLAMA) pull $$x || exit 1; done
models-rm: ## Delete models: make models-rm m="qwen3:14b gemma3:4b"
	@[ -n "$(m)" ] || { echo "m=\"tag ...\" needed"; exit 1; }
	@for x in $(m); do $(OLLAMA) rm $$x; done
models-rm-all: ## Delete EVERY installed model (asks first)
	@list=$$($(OLLAMA) list | awk 'NR>1 {print $$1}'); [ -n "$$list" ] || { echo "No models installed"; exit 0; }; \
	echo "$$list"; read -rp "Delete all of the above? [y/N] " a; [ "$$a" = y ] || exit 1; \
	for x in $$list; do $(OLLAMA) rm $$x; done
models-update: ## Re-pull every installed model (gets new versions of the same tag)
	@for x in $$($(OLLAMA) list | awk 'NR>1 && $$3 != "-" {print $$1}'); do echo "── $$x"; $(OLLAMA) pull $$x; done

# ── Development ─────────────────────────────────────────────────────────────
##@ Development
.PHONY: test lint check-env-sections check doctor
test: ## Run the test suite
	uv run pytest -q $(ARGS)
lint: ## pyflakes over the Python code
	uv run pyflakes homeserver.py tests scripts docker
check-env-sections: ## .env/.env.example files are in their Common/Docker/Kubernetes sections
	uv run scripts/env_sections.py --check --real
check: lint check-env-sections test ## lint + env layout + tests
doctor: prereqs network env-check paths host-check check-config ## Everything at once: tools, network, .env files, host fixes, config check
