"""What the web page shows and the commands its buttons run. One question per process:

    python -m web.facts <question>     JSON in on stdin, JSON out

homeserver.py reads the root .env when it is imported, so a fresh process is what makes a setting saved a second ago
count. Nothing here starts, stops or restores an app: `command` only works out which homeserver.py commands do it, and
web/runner.py runs them. A Problem is a sentence for the user.
"""

from __future__ import annotations

import contextlib
import io
import json
import os
import re
import shutil
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import homeserver as hs
import stack as stacklib
import store as storelib
from web.jobs import ANSI

CATEGORIES = {"storage": "Photos, files and media", "productivity": "Productivity", "dev": "Developer tools",
              "system": "System"}


class Problem(Exception):
    """Something the user can act on; shown as it is."""


def _managed() -> list[dict]:
    return [s for s in hs._SERVICES_DATA["services"] if hs.is_managed_service(s)]


def _name(slug: str) -> str:
    return hs._entry(slug).get("name") or slug


def _app(body: dict) -> str:
    app = body.get("app")
    if not isinstance(app, str) or app not in {s["slug"] for s in _managed()}:
        raise Problem(f"There is no app called {app!r}.")
    return app


def _text(body: dict, key: str) -> str:
    """A one-line value that will be written to an .env file."""
    val = body.get(key) or ""
    if not isinstance(val, str) or not val.isprintable():
        raise Problem(f"{key}: use plain text on one line.")
    return val.strip()


def _runtimes() -> dict:
    """Docker and Podman with what is wrong with each, and the one to offer first."""
    root = hs.load_env_file(hs.BASE_DIR / ".env")
    return {"runtimes": [{"id": r, "label": label, "problem": hs.runtime_problem(r)} for r, label in hs.RUNTIMES.items()],
            "runtime": hs.default_runtime(root), "runtime_now": root.get("RUNTIME", "docker"), "move": hs.RUNTIME_MOVE}


def _runtime(body: dict, reach: dict[str, str]) -> dict[str, str]:
    """The root .env values for the runtime picked on the page; none picked = as it is."""
    root = hs.load_env_file(hs.BASE_DIR / ".env")
    picked = body.get("runtime")
    if picked is None:
        return {}
    if picked not in hs.RUNTIMES:
        raise Problem("Pick Docker or Podman.")
    if problem := hs.runtime_problem(picked):
        raise Problem(f"{problem}.")
    return hs.machine_env(picked, root, reach)


def _in_stack(stk: stacklib.Stack | None) -> tuple[list[str], dict[str, str]]:
    """The base, and every app of the saved stack with the reason it is there."""
    return hs.stack_base(stk), (hs.stack_plan(stk, hs.load_catalog()).reason if stk else {})


# ── Apps ──


def state(body: dict) -> dict:
    stk = hs.saved_stack()
    base, reason = _in_stack(stk)
    problem = hs.runtime_problem(hs.RUNTIME)
    running = set() if problem else set(hs.get_running_services())
    held = hs.held_hosts() if hs.DATA_DIR else set()
    apps = [{
        "slug": s["slug"], "name": _name(s["slug"]), "desc": s.get("desc", ""), "replaces": s.get("replaces", ""),
        "svg": s.get("svg", ""), "color": s.get("icon", "gray"), "category": s.get("category", "system"),
        "url": hs.app_url(s) if s.get("category") else None,
        "running": s["slug"] in running, "base": s["slug"] in base, "why": reason.get(s["slug"]),
        "idle_mb": s.get("idle_mb"), "held": f"{s.get('sub') or s['slug']}.{hs.DOMAIN}" in held,
    } for s in _managed()]
    return {"apps": apps, "categories": CATEGORIES, "has_stack": stk is not None, "missing_folders": hs.missing_paths(),
            "runtime": hs.RUNTIMES.get(hs.RUNTIME, hs.RUNTIME),
            # Before setup nothing is chosen yet: only a problem when neither works.
            "runtime_problem": problem and f"{problem}, so apps can't be started. Fix that, then reload."
            if stk or not hs.missing_paths() or all(hs.runtime_problem(r) for r in hs.RUNTIMES) else None, "access": str(hs.ACCESS), "has_store": hs.BACKUP_STORE is not None}


def _asks(services: list[str]) -> list[dict]:
    """The values only the user can give that these services don't have yet (the same ones setup asks for)."""
    found = []
    for svc in services:
        example = hs.SERVICES_DIR / svc / ".env.example"
        if not example.is_file():
            continue
        have = hs.load_env_file(hs.SERVICES_DIR / svc / ".env")
        found += [{"service": svc, "name": _name(svc), "key": key, "text": spec.ask,
                   "secret": any(w in key for w in ("TOKEN", "KEY", "SECRET", "PASSWORD"))}
                  for key, spec in hs.env_schema(example).items()
                  if spec.ask is not None and not spec.ask_later and not have.get(key)]
    return found


def _plan_view(plan: stacklib.Plan, services: list[str]) -> dict:
    try:
        running = set(hs.get_running_services())
    except OSError:  # Docker isn't installed yet: the plan can still be looked at
        running = set()
    new = [s for s in services if s not in running]
    return {"apps": [{"slug": a, "name": _name(a), "why": plan.reason[a]} for a in plan.order],
            "others": [_name(s) for s in services if s not in plan.order],
            "idle_mb": sum(hs._entry(a).get("idle_mb", 0) for a in new),
            "unmeasured": [_name(a) for a in new if "idle_mb" not in hs._entry(a)],
            "ram_mb": hs._ram_mib(), "asks": _asks(services)}


def start_preview(body: dict) -> dict:
    """What starting one app brings along, and what it still needs from the user."""
    app, stk = _app(body), hs.saved_stack()
    plan = stacklib.resolve([app], hs.APP_FACTS, base=hs.stack_base(stk), skip=stk.remove if stk else ())
    services = list(plan.order)
    for a in plan.order:
        services += [d for d in hs.shared_dependencies(a)[0] if d not in services]
    return {**_plan_view(plan, services), "joins_stack": stk is not None and app not in _in_stack(stk)[1]}


def _write_answers(body: dict, services: list[str], overrides: dict[str, dict[str, str]]) -> None:
    """Save the values typed on the page in the apps' .env files. Only keys that were asked for, never one that has
    a value already."""
    asked = {(a["service"], a["key"]) for a in _asks(services)}
    given: dict[str, dict[str, str]] = {}
    for a in body.get("answers") or []:
        if (a.get("service"), a.get("key")) not in asked:
            raise Problem(f"{a.get('key')} was not asked for.")
        if val := _text(a, "value"):
            if re.search(r"[\"'\\$]", val):
                raise Problem(f"{a['key']}: quotes, backslashes and $ can't be saved from this page. Put it in "
                              f"services/{a['service']}/.env by hand.")
            given.setdefault(a["service"], {})[a["key"]] = val
    for svc, values in given.items():
        env = hs.SERVICES_DIR / svc / ".env"
        if env.is_file():  # the key can be there, empty: write_service_env only adds missing ones
            quoted = {k: f'"{v}"' if re.search(r"[\s#]", v) else v for k, v in values.items()}
            env.write_text(storelib.set_env_values(env.read_text(encoding="utf-8"), quoted), encoding="utf-8")
        hs.write_service_env(svc, values, overrides.get(svc))


# ── Buttons ──


def command(body: dict) -> dict:
    """{"action": ..., "app": ..., "copy": ...} -> a title and the homeserver.py commands to run in order."""
    action = body.get("action")
    env = hs.HOMESERVER_ENV_DEFAULT
    stk = hs.saved_stack()
    if action != "setup" and (missing := hs.missing_paths()):
        raise Problem(f"Set up the server first: {', '.join(missing)} not chosen yet.")

    if action == "setup":
        if stk is None:
            raise Problem("Answer the setup questions first.")
        return {"title": "Setting up your server", "steps": [["setup", "--answers", str(hs.STACK_FILE), "--yes"]]}
    if action == "start-all":
        return {"title": "Starting your apps", "steps": [["start"]]}
    if action == "stop-all":
        return {"title": "Stopping your apps", "steps": [["stop"]]}
    if action == "backup-all":
        return {"title": "Backing up every app", "steps": [["backups", "save", "all"]]}
    if action == "check-backups":
        return {"title": "Checking the backup drive", "steps": [["backups", "check"]]}
    if action == "restore-everything":
        return {"title": "Bringing everything back", "steps": [["backups", "restore-server"],
                                                               ["backups", "restore", "all", "--yes"]]}

    app = _app(body)
    name = _name(app)
    base, reason = _in_stack(stk)
    if action == "start":
        if stk is None:  # a server from before setup existed: start it without a stack
            _write_answers(body, [app, *hs.shared_dependencies(app)[0]], {})
            return {"title": f"Starting {name}", "steps": [["env", app], [env, "up", app, "--no-wg"]]}
        catalog = hs.load_catalog()
        plan = stacklib.resolve([app], hs.APP_FACTS, base=base, skip=stk.remove)
        _write_answers(body, [*plan.order, *(d for a in plan.order for d in hs.shared_dependencies(a)[0])],
                       stacklib.stack_env(stk, catalog))
        if app in base:
            return {"title": f"Starting {name}", "steps": [[env, "up", app, "--no-wg"]]}
        return {"title": f"Starting {name}", "steps": [["add", app, "--yes"]]}
    if action == "restart":
        return {"title": f"Restarting {name}", "steps": [[env, "restart", app, "--no-wg"]]}
    if action == "backup":
        return {"title": f"Backing up {name}", "steps": [["backups", "save", app]]}
    if action == "restore":
        copy = body.get("copy")
        if not isinstance(copy, str) or not re.fullmatch(r"[0-9a-f]{8,64}", copy):
            raise Problem("Pick which copy to bring back.")
        return {"title": f"Restoring {name}", "steps": [["backups", "restore", app, "--date", copy, "--yes"]]}
    if action in ("stop", "remove"):
        if app in base:
            raise Problem(f"{name} is part of the base every app stands on. Stop it from the terminal if you have to.")
        if action == "remove":
            if app not in reason:
                raise Problem(f"{name} isn't in your apps.")
            return {"title": f"Removing {name} from your apps", "steps": [["remove", app, "--yes"]]}
        plan = stacklib.stop_plan([app], hs.APP_FACTS, hs.get_running_services(), [*base, *reason])
        if plan.blocked:
            users = sorted({_name(u) for needers in plan.blocked.values() for u in needers})
            raise Problem(f"{name} is needed by {', '.join(users)}. Stop those first.")
        if not plan.order:
            raise Problem(f"{name} isn't running.")
        return {"title": f"Stopping {name}", "steps": [[env, "down", *plan.order]]}
    raise Problem(f"Unknown action {action!r}.")


# ── Setup ──


def setup_options(body: dict) -> dict:
    catalog, stk, root = hs.load_catalog(), hs.saved_stack(), hs.load_env_file(hs.BASE_DIR / ".env")

    def choice(c: stacklib.Choice) -> dict:
        return {"id": c.id, "label": c.label, "apps": [_name(a) for a in c.apps],
                "replaces": ", ".join(dict.fromkeys(r for a in c.apps if (r := hs._entry(a).get("replaces"))))}

    domain = root.get("DOMAIN", "")
    return {
        **_runtimes(),
        "profiles": [{"id": p.id, "label": p.label, "users": p.users, "goals": p.goals, "choices": p.choices}
                     for p in catalog.profiles],
        "goals": [{"id": g.id, "label": g.label, "question": g.question, "choices": [choice(c) for c in g.choices]}
                  for g in catalog.goals],
        "current": {"users": stk.users, "reach": stk.reach, "goals": stk.goals, "choices": stk.choices,
                    "email": stk.email} if stk else None,
        "folders": {k: root.get(k, "") for k in hs.PATH_KEYS},
        "default_folder": str(Path.home() / "homeserver-data"),
        "domain": "" if hs.EXAMPLE_TEXT.search(domain) or domain in ("localhost", hs.LOCAL_NAMES) else domain,
        "home_problem": hs.home_network_problem(),
    }


def _answers(body: dict) -> stacklib.Stack:
    """The page's answers as a Stack. Apps added or removed by hand before stay that way."""
    old = hs.saved_stack() or stacklib.Stack()
    raw = {k: body.get(k) for k in ("users", "reach", "goals", "choices", "email") if body.get(k) is not None}
    stk = stacklib.stack_from_dict({**raw, "add": old.add, "remove": old.remove}, source="setup")
    stk.choices = {g: c for g, c in stk.choices.items() if g in stk.goals}
    return stk


def _folders(body: dict) -> dict[str, str]:
    """The three folders to write. Ones already set are kept: moving data is not something setup does."""
    have = hs.load_env_file(hs.BASE_DIR / ".env")
    if all(have.get(k) for k in hs.PATH_KEYS):
        return {}
    home = _text(body, "folder").rstrip("/")
    if problem := hs._check_folder("DATA_DIR", home):
        raise Problem(f"Data folder: {problem}.")
    if re.search(r"[\"'\\$#:\s]", home):
        raise Problem("Data folder: use a path without spaces, quotes, colons, $ or #.")
    made = {"DATA_DIR": home, "MEDIA_DIR": f"{home}/media", "BACKUP_ROOT": f"{home}/snapshots"}
    return {k: v for k, v in made.items() if not have.get(k)}


def _domain(body: dict, stk: stacklib.Stack) -> dict[str, str]:
    """Checks who may reach the server, too. No domain is fine for the home network alone: .local names."""
    if stacklib.Reach.LAN in stk.reach and (problem := hs.home_network_problem()):
        raise Problem(f"Home network: {problem}.")
    if hs.reach_env(stk)["ACCESS"] == hs.Access.LOCAL:
        return {}
    domain = _text(body, "domain").lower() or ("" if hs.needs_domain(stk) else hs.LOCAL_NAMES)
    if problem := hs.domain_problem(domain, stk):
        raise Problem(f"Domain: {problem}.")
    return {"DOMAIN": domain}


def _make_folders(folders: dict[str, str]) -> None:
    for folder in folders.values():
        try:
            Path(os.path.expanduser(folder)).mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise Problem(f"{folder} can't be created: {exc.strerror}.") from None


def setup_preview(body: dict) -> dict:
    """What the answers would run. Writes nothing."""
    stk = _answers(body)
    _folders(body)
    root = {**hs.reach_env(stk), **_domain(body, stk)}
    root |= _runtime(body, root)
    domain, catalog = root.get("DOMAIN", ""), hs.load_catalog()
    base = hs.setup_base(stk, domain)
    plan = stacklib.resolve(stacklib.stack_apps(stk, catalog), hs.APP_FACTS, base=base, skip=stk.remove)
    before = hs.load_env_file(hs.BASE_DIR / ".env")
    return {**_plan_view(plan, hs.setup_services(stk, plan, domain)),
            "notes": hs.reach_notes(stk, {**before, **root}, list(plan.order))}


def setup_save(body: dict) -> dict:
    """Write the folders, the root .env, stack.toml and the values typed on the page. `setup --answers` (the "setup"
    command) then writes every other .env and starts the apps."""
    stk = _answers(body)
    reach = {**hs.reach_env(stk), **_domain(body, stk)}
    root = {**_folders(body), **reach, **_runtime(body, reach)}
    catalog = hs.load_catalog()
    plan = stacklib.resolve(stacklib.stack_apps(stk, catalog), hs.APP_FACTS, skip=stk.remove)
    _make_folders({k: v for k, v in root.items() if k in hs.PATH_KEYS})
    hs.set_root_env(root)
    _write_answers(body, hs.setup_services(stk, plan, root.get("DOMAIN", "")), hs.reach_overrides(stk, catalog))
    hs.save_stack(stk)
    return {}


# ── Backup drive ──


def backups(body: dict) -> dict:
    """Every app with its copies, and the drives to choose from when none is set up."""
    mounts = Path("/proc/mounts")
    drives = [{"folder": f"{d}/homeserver-backups", "free": storelib.size_text(shutil.disk_usage(d).free)}
              for d in (storelib.external_drives(mounts.read_text(encoding="utf-8")) if mounts.is_file() else [])]
    view: dict[str, Any] = {"configured": hs.BACKUP_STORE is not None, "folder": str(hs.BACKUP_STORE or ""),
                            "drives": drives, "problem": None, "apps": [], "left_out": []}
    if missing := hs.missing_paths():
        return {**view, "problem": f"Set up the server first: {', '.join(missing)} not chosen yet."}
    if not view["configured"]:
        return view
    if problem := hs.store_problem():
        return {**view, "problem": problem}
    snaps = hs.store_snapshots()
    if snaps is None:
        raise Problem("The backup drive couldn't be read.")
    view["free"] = storelib.size_text(shutil.disk_usage(hs.BACKUP_STORE).free)
    now = datetime.now(UTC)
    here = hs.saved_services()
    for app in [*here, *sorted({s.app for s in snaps} - set(here) - {storelib.HOST_APP})]:
        src = hs.app_sources(app) if app in here else None
        if src is not None and not src.has_data:
            continue
        view["left_out"] += [f"{_name(app)}: {where}" for where in (src.left_out.values() if src else ())]
        last = storelib.newest(snaps, app)
        view["apps"].append({
            "slug": app, "name": _name(app), "here": src is not None,
            "last": storelib.age_text(last.time, now) if last else None,
            "fresh": last is not None and (now - last.time).total_seconds() < 86400,
            "size": storelib.size_text(last.size) if last else None,
            "copies": [{"id": s.id[:12], "time": s.time.isoformat(), "size": storelib.size_text(s.size),
                        "replaced": storelib.TAG_BEFORE_RESTORE in s.tags}
                       for s in reversed(snaps) if s.app == app and s.restorable],
        })
    return view


def _store_folder(body: dict) -> Path:
    folder = Path(os.path.expanduser(_text(body, "folder")))
    if problem := hs.store_folder_problem(folder):
        raise Problem(f"Backup folder: {problem}.")
    if re.search(r"[\"'\\$#:\s]", str(folder)):
        raise Problem("Backup folder: use a path without spaces, quotes, colons, $ or #.")
    return folder


def store_check(body: dict) -> dict:
    """Before the password step: are there backups in the folder already? If not, the new password to write down."""
    folder = _store_folder(body)
    exists = (folder / "restic" / "config").is_file()
    return {"exists": exists, "same_disk": hs.on_data_disk(folder), "password": None if exists else storelib.new_password()}


def store_setup(body: dict) -> dict:
    """Connect the drive. `data_folder` (a new computer) also chooses where the data goes."""
    folder, password = _store_folder(body), _text(body, "password")
    exists = (folder / "restic" / "config").is_file()
    data = _folders({"folder": body["data_folder"]}) if body.get("data_folder") else {}
    runtime = _runtime(body, {"ACCESS": "internet"})  # the access level, and with it the port, comes from the backup (restore-server)
    hs.RUNTIME = runtime.get("RUNTIME", hs.RUNTIME)  # opening the drive already needs it
    if not exists:
        if not re.fullmatch(r"([0-9A-Za-z]{4}-){5}[0-9A-Za-z]{4}", password):
            raise Problem("That isn't a password this page made. Start again.")
        if _text(body, "confirm") != password[-4:]:
            raise Problem("The last group doesn't match. Check what you wrote down.")
    if not (hs.open_store if exists else hs.create_store)(folder, password):
        raise Problem("The backup drive couldn't be opened.")
    _make_folders(data)
    hs.set_root_env({**data, **runtime})
    hs.remember_store()
    return {}


QUESTIONS = {f.__name__: f for f in (state, start_preview, command, setup_options, setup_preview, setup_save, backups,
                                     store_check, store_setup)}


def answer(question: str, body: dict) -> dict:
    """{"ok": ...} or {"problem": ...}. What homeserver.py prints is caught: its last error says more than ours."""
    printed = io.StringIO()
    try:
        with contextlib.redirect_stdout(printed):
            return {"ok": QUESTIONS[question](body)}
    except (Problem, stacklib.StackError, storelib.StoreError) as exc:
        said = [ln.removeprefix("✖").strip() for ln in ANSI.sub("", printed.getvalue()).splitlines() if ln.startswith("✖")]
        return {"problem": said[-1] if said else str(exc)}


if __name__ == "__main__":
    print(json.dumps(answer(sys.argv[1], json.loads(sys.stdin.read() or "{}"))))
