# 19 — Web page

> Part of [Homeserver Setup](../setup.md). The same commands as the terminal, as buttons.

---

```bash
make web        # prints a link; Ctrl+C stops it
```

Open the link in a browser on the same computer. It needs [uv](https://docs.astral.sh/uv/) (`make tools-uv`).

| Page | What you can do |
| --- | --- |
| **Apps** | See what runs, open, start, stop, restart or remove an app. Before a start you see what comes along, the memory it takes and any value it still needs from you |
| **Backups** | Connect a backup drive, back up one app or all, restore any saved copy, check the drive for damage |
| **Activity** | The live output of what runs now, and of the last 30 actions |
| **Setup** | Docker or Podman, then the five questions of [guided setup](18-guided-setup.md), with the plan shown before anything starts. On a new computer it can bring everything back from a backup drive |

**Every button runs a `homeserver.py` command**, so the page and the terminal can be used side by side. One action runs at a time. Closing the page or pressing Ctrl+C doesn't interrupt an action: it finishes, and the page shows its result the next time.

**Only in the terminal:** updates, full logs of an app, wiping an app (`reset`), showing the backup password (`make backups-password`) and the host fixes (`make host-setup`).

## Who can use it

Whoever controls this page controls Docker, which is as powerful as root. So it answers on `127.0.0.1` only, and the link holds a key that changes at every start. Don't share the link, and don't put the page behind the proxy or the tunnel.

**A server without a screen:** run `make web` there, and on your computer `ssh -L 8190:127.0.0.1:8190 <server>`. Then open the link on your computer.

**Port 8190 in use?** `make web ARGS="--port 9000"`.

## How it is built

| File | Does |
| --- | --- |
| `web/server.py` | FastAPI: the key, the page and a few JSON addresses |
| `web/facts.py` | Answers the page's questions and turns a button into `homeserver.py` commands. Runs as a fresh process each time, because `homeserver.py` reads the root `.env` when it starts |
| `web/jobs.py`, `web/runner.py` | Run those commands apart from the server. Output is kept in `~/.local/state/homeserver-web/` |
| `web/static/` | The page: plain HTML, CSS and JavaScript, nothing to build and nothing loaded from the internet |

`homeserver.py` itself still uses only Python's standard library.
