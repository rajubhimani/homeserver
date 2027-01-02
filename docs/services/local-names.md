# local-names

[← Services Reference](../11-services-reference.md) | [Home](../../setup.md)

---

**Purpose:** lets phones and laptops on your home network open `http://immich.local` without a domain or any DNS setup. **Port:** 5353/udp on the host's network | **Tier:** expose, runs with `ACCESS=home` and `DOMAIN=local` ([03](../03-access.md))

## How it works

- Devices ask the whole home network "who is immich.local?" (multicast DNS, the way printers are found). `respond.py` answers with this machine's address, and looks the address up again every 15 seconds in case the router changed it.
- It answers for every app on the landing page (`services.json`), for `status.local` and for `homeserver.local`, which opens the landing page. All other names are ignored.
- It runs next to Avahi, which many Linux desktops have, on the same port.
- It is a small Python script with no other packages, as an unprivileged user with a read-only file system.

## Check it

```bash
docker logs local-names                # or: podman logs local-names
avahi-resolve -4 -n homeserver.local   # from a Linux device
```

## On the server itself

systemd-resolved, which most Linux systems use, ignores answers from its own machine, so `immich.local` opens on your phone but not in a browser on the server. Setup tells you when that is the case. Add the names once:

```bash
uv run homeserver.py local-hosts | sudo tee -a /etc/hosts
```

## If a device can't find the names

- **Firewall on the server:** it must let in UDP 5353 and the proxy's port from your home network. Setup shows the command for the proxy's port.
- **Guest Wi-Fi** often keeps devices apart. Use the main network.
- **Android** finds `.local` names in browsers from Android 12 on. On an older phone, use a domain.
- **Two servers** on one network would both answer. Run only one this way.
