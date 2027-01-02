"""Which apps a stack runs, in what order, and what the user chose in setup.

Pure logic: no Docker, no files except stack.toml, no import of homeserver.py, so every rule here is tested
without a running server. homeserver.py feeds it the facts from services.json and setup.json and does the work.

Three relations between apps, each optional in services.json:
  needs       started first, every time; stopped only when nothing running needs it.
  comes_with  support that belongs to the app (Nextcloud's virus scan, office editing, whiteboards): started right
              after it, stopped with it, in every profile.
  uses        not forced: the plan says what won't work without it (email that goes nowhere).
  pairs_with  apps that do more together (feeds that save to a read-later app): suggested, never started.
The base (the min tier) is under everything and never resolved or stopped here.
"""

from __future__ import annotations

import tomllib
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Any


class StackError(ValueError):
    """A plan or a stack file that can't be used: an unknown app, a loop in needs, a bad answer."""


class Reach(StrEnum):
    """How the server is reached (setup question 2). Several can be picked."""

    HOME = "home"  # only on this computer (always possible; alone it means nothing else can)
    LAN = "lan"  # every device on the home network (intranet)
    VPN = "vpn"  # the user's own devices from anywhere (WireGuard, run here as wg-easy)
    TAILSCALE = "tailscale"  # the same through Tailscale, which the user installs
    DOMAIN = "domain"  # anyone, from anywhere, through the domain (Cloudflare Tunnel)

    __repr__ = str.__repr__


class Email(StrEnum):
    """Whether apps send real email (setup question 5)."""

    CATCH = "catch"  # Mailpit keeps every message so it can still be read; nothing leaves the server
    SMTP = "smtp"  # a real mail server, set once in the root .env

    __repr__ = str.__repr__


@dataclass(frozen=True, slots=True)
class AppFacts:
    needs: tuple[str, ...] = ()
    comes_with: tuple[str, ...] = ()
    uses: tuple[str, ...] = ()
    pairs_with: tuple[tuple[str, str], ...] = ()  # (app, what the two do together): suggested, never started


def facts_from_services(entries: Iterable[Mapping[str, Any]]) -> dict[str, AppFacts]:
    """services.json entries -> each slug's relations."""
    return {
        e["slug"]: AppFacts(
            needs=tuple(e.get("needs", ())),
            comes_with=tuple(e.get("comes_with", ())),
            uses=tuple(e.get("uses", ())),
            pairs_with=tuple((e.get("pairs_with") or {}).items()),
        )
        for e in entries
    }


@dataclass(frozen=True, slots=True)
class Plan:
    order: tuple[str, ...]  # start order; the base is left out
    reason: dict[str, str]  # app -> "chosen", "needed by X" or "comes with X"
    missing_uses: dict[str, tuple[str, ...]]  # app -> what it uses that the plan doesn't start (nor the base)
    suggestions: dict[str, tuple[tuple[str, str], ...]] = field(default_factory=dict[str, tuple[tuple[str, str], ...]])
    # app -> (another app, what they do together), for pairs the plan doesn't already hold

    def added(self) -> list[str]:
        return [a for a in self.order if self.reason[a] != "chosen"]


def resolve(targets: Sequence[str], facts: Mapping[str, AppFacts], base: Iterable[str] = (),
            skip: Iterable[str] = ()) -> Plan:
    """Start order for `targets`: what an app needs comes before it (all the way down), what comes with it right
    after it, except support in `skip` (taken out by the user). StackError on an unknown app or a loop in needs,
    before anything starts."""
    base_set = set(base)
    skip_set = set(skip)
    order: list[str] = []
    reason: dict[str, str] = {}

    def visit(app: str, why: str, path: tuple[str, ...]) -> None:
        if app in base_set or app in order:  # placed already (Whiteboard comes with Nextcloud and needs it)
            return
        if app in path:
            raise StackError(f"needs go round in a loop: {' -> '.join((*path, app))}")
        if app not in facts:
            raise StackError(f"no app called {app!r}" + (f" ({why})" if why != "chosen" else ""))
        reason.setdefault(app, why)
        for need in facts[app].needs:
            visit(need, f"needed by {app}", (*path, app))
        if app in order:  # placed while its needs were: it comes with one of them
            return
        order.append(app)
        for extra in facts[app].comes_with:
            if extra not in skip_set:
                visit(extra, f"comes with {app}", ())

    for t in targets:
        visit(t, "chosen", ())
    placed = set(order) | base_set
    missing = {a: miss for a in order if (miss := tuple(u for u in facts[a].uses if u not in placed))}
    suggest = {a: pairs for a in order if (pairs := tuple(p for p in facts[a].pairs_with if p[0] not in placed))}
    return Plan(order=tuple(order), reason=reason, missing_uses=missing, suggestions=suggest)


@dataclass(frozen=True, slots=True)
class StopPlan:
    order: tuple[str, ...]  # stop order: what needs something stops before it
    blocked: dict[str, tuple[str, ...]]  # target -> running apps that need it and would be left hanging


def stop_plan(targets: Sequence[str], facts: Mapping[str, AppFacts], running: Iterable[str],
              keep: Iterable[str] = (), *, with_dependents: bool = False) -> StopPlan:
    """What stopping `targets` stops. An app's comes_with go with it. What it needs stops too, once no app left
    running needs it and it isn't in `keep` (the base and the saved stack). A running app that needs a target
    blocks the stop, unless with_dependents, which stops it as well. Only running apps are stopped."""
    up = set(running)
    keep_set = set(keep)
    stopping: set[str] = set()

    def take(app: str) -> None:
        if app in stopping:
            return
        stopping.add(app)
        for extra in facts.get(app, AppFacts()).comes_with:
            take(extra)

    for t in targets:
        take(t)

    def needers(app: str) -> list[str]:
        return sorted(r for r in up - stopping if app in facts.get(r, AppFacts()).needs)

    blocked: dict[str, tuple[str, ...]] = {}
    while True:
        hanging = {a: tuple(n) for a in sorted(stopping) if (n := needers(a))}
        if not hanging:
            break
        if not with_dependents:
            blocked = hanging
            break
        for deps in hanging.values():
            for d in deps:
                take(d)

    # Release what the stopped apps needed, all the way down, once nothing left running needs it.
    changed = True
    while changed and not blocked:
        changed = False
        for app in sorted(stopping):
            for need in facts.get(app, AppFacts()).needs:
                if need in stopping or need in keep_set or need not in up or needers(need):
                    continue
                take(need)
                changed = True

    stop = [a for a in stopping if a in up]
    try:
        start_order = resolve(sorted(stop), facts).order
    except StackError:
        start_order = tuple(sorted(stop))
    order = tuple(a for a in reversed(start_order) if a in stop)
    return StopPlan(order=order, blocked=blocked)


def needed_by(app: str, facts: Mapping[str, AppFacts], among: Iterable[str]) -> list[str]:
    """Apps in `among` that need `app` or have it as support."""
    return sorted(a for a in among if app in facts.get(a, AppFacts()).needs or app in facts.get(a, AppFacts()).comes_with)


# ── Setup answers: stack.toml ────────────────────────────────────────


@dataclass(slots=True)
class Stack:
    """The setup answers, plus the apps added or removed by hand since. Apps are worked out from the answers each
    time (stack_apps), so a better default for a goal reaches the user unless they changed that app themselves."""

    users: int = 1
    reach: list[Reach] = field(default_factory=lambda: [Reach.HOME])
    goals: list[str] = field(default_factory=list[str])
    choices: dict[str, list[str]] = field(default_factory=dict[str, list[str]])  # goal -> picked choices (one or more)
    email: Email = Email.CATCH
    add: list[str] = field(default_factory=list[str])
    remove: list[str] = field(default_factory=list[str])


def load_stack(path: Path) -> Stack:
    """Read stack.toml. StackError naming the problem on a bad file or value."""
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except tomllib.TOMLDecodeError as exc:
        raise StackError(f"{path.name}: {exc}") from None
    return stack_from_dict(data, source=path.name)


def stack_from_dict(data: Mapping[str, Any], *, source: str = "stack") -> Stack:
    def strings(key: str) -> list[str]:
        val = data.get(key, [])
        if not isinstance(val, list) or not all(isinstance(v, str) for v in val):
            raise StackError(f"{source}: {key} must be a list of names")
        return list(val)

    users = data.get("users", 1)
    if not isinstance(users, int) or isinstance(users, bool) or users < 1:
        raise StackError(f"{source}: users must be a whole number, 1 or more")
    try:
        reach = [Reach(r) for r in strings("reach") or [Reach.HOME]]
        email = Email(data.get("email", Email.CATCH))
    except ValueError as exc:
        raise StackError(f"{source}: {exc} (reach: {', '.join(Reach)}; email: {', '.join(Email)})") from None
    try:
        choices = picks_by_goal(data.get("choices", {}))
    except StackError as exc:
        raise StackError(f"{source}: {exc}") from None
    return Stack(users=users, reach=reach, goals=strings("goals"), choices=choices, email=email,
                 add=strings("add"), remove=strings("remove"))


def picks_by_goal(raw: Any) -> dict[str, list[str]]:
    """[choices] as goal -> list of picks. One name alone (stack.toml before 2026-12-12, setup.json's quick starts)
    is a list of one."""
    if not isinstance(raw, dict):
        raise StackError("[choices] must map a goal to choice names")
    out: dict[str, list[str]] = {}
    for goal, val in raw.items():
        picks = [val] if isinstance(val, str) else val
        if not isinstance(picks, list) or not picks or not all(isinstance(p, str) for p in picks):
            raise StackError(f"[choices] {goal} must be a choice name or a list of them")
        out[goal] = list(dict.fromkeys(picks))
    return out


def _toml_list(items: Sequence[str]) -> str:
    return "[" + ", ".join(_toml_str(i) for i in items) + "]"


def _toml_str(text: str) -> str:
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


def dump_stack(stack: Stack) -> str:
    """stack.toml text: plain enough to edit by hand, read back by load_stack unchanged."""
    lines = [
        "# Your server, as answered in 'homeserver.py setup'. Edit, then run setup --answers stack.toml,",
        "# or use 'homeserver.py add <app>' / 'remove <app>'. Saved in every backup with the root .env.",
        f"users = {stack.users}",
        f"reach = {_toml_list(stack.reach)}",
        f"goals = {_toml_list(stack.goals)}",
        f"email = {_toml_str(stack.email)}",
        "",
        "# Apps you added or took out by hand, on top of the goals",
        f"add = {_toml_list(stack.add)}",
        f"remove = {_toml_list(stack.remove)}",
        "",
        "[choices]",
        *(f"{_toml_str(goal)} = {_toml_list(picks)}" for goal, picks in sorted(stack.choices.items())),
    ]
    return "\n".join(lines) + "\n"


# ── setup.json: goals and quick starts ──────────────────────────────


@dataclass(frozen=True, slots=True)
class Choice:
    id: str
    label: str
    apps: tuple[str, ...]
    env: dict[str, dict[str, str]]  # service -> settings a new .env gets for this choice


@dataclass(frozen=True, slots=True)
class Goal:
    id: str
    label: str
    choices: tuple[Choice, ...]  # one choice = no question; the first is the lighter default
    question: str = ""

    def picked(self, picks: Sequence[str] | None, *, strict: bool = True) -> list[Choice]:
        """The choices picked for this goal, in the goal's order; none picked = the first (lighter) one. An unknown
        pick is a StackError, or skipped when not strict (setup's screens, while answers are being changed)."""
        known = {c.id for c in self.choices}
        unknown = [p for p in picks or () if p not in known]
        if unknown and strict:
            raise StackError(f"goal {self.id!r} has no choice {unknown[0]!r} (choices: {', '.join(known)})")
        chosen = [c for c in self.choices if c.id in (picks or ())]
        return chosen or [self.choices[0]]

    def apps(self, picks: Sequence[str] | None, *, strict: bool = True) -> list[str]:
        return list(dict.fromkeys(a for c in self.picked(picks, strict=strict) for a in c.apps))


@dataclass(frozen=True, slots=True)
class Profile:
    id: str
    label: str
    users: int
    goals: tuple[str, ...]
    choices: dict[str, list[str]]


@dataclass(frozen=True, slots=True)
class Catalog:
    always: tuple[str, ...]  # every server: alerts to the phone
    goals: tuple[Goal, ...]
    profiles: tuple[Profile, ...]

    def goal(self, gid: str) -> Goal:
        for g in self.goals:
            if g.id == gid:
                return g
        raise StackError(f"no goal called {gid!r}")

    def profile(self, pid: str) -> Profile:
        for p in self.profiles:
            if p.id == pid:
                return p
        raise StackError(f"no quick start called {pid!r} (quick starts: {', '.join(p.id for p in self.profiles)})")


def catalog_from_dict(data: Mapping[str, Any]) -> Catalog:
    goals: list[Goal] = []
    for g in data["goals"]:
        raw = g.get("choices") or [{"id": g["id"], "label": g["label"], "apps": g["apps"]}]
        choices = tuple(Choice(id=c["id"], label=c["label"], apps=tuple(c["apps"]), env=c.get("env", {})) for c in raw)
        goals.append(Goal(id=g["id"], label=g["label"], choices=choices, question=g.get("question", "")))
    profiles = tuple(
        Profile(id=p["id"], label=p["label"], users=p["users"], goals=tuple(p["goals"]),
                choices=picks_by_goal(p.get("choices", {})))
        for p in data["profiles"]
    )
    return Catalog(always=tuple(data.get("always", ())), goals=tuple(goals), profiles=profiles)


def stack_apps(stack: Stack, catalog: Catalog) -> list[str]:
    """The apps the user chose: every server's alerts, each goal's picked choice, then the hand-made changes.
    Mailpit joins when email is caught; wg-easy is not here (the base holds it when the VPN is on)."""
    apps: list[str] = list(catalog.always)
    for gid in stack.goals:
        apps += catalog.goal(gid).apps(stack.choices.get(gid))
    if stack.email is Email.CATCH:
        apps.append("mailpit")
    apps += stack.add
    out: list[str] = []
    for a in apps:
        if a not in out and a not in stack.remove:
            out.append(a)
    return out


def stack_env(stack: Stack, catalog: Catalog) -> dict[str, dict[str, str]]:
    """Settings the picked choices give a new .env: service -> key -> value."""
    env: dict[str, dict[str, str]] = {}
    for gid in stack.goals:
        for choice in catalog.goal(gid).picked(stack.choices.get(gid)):
            for svc, values in choice.env.items():
                env.setdefault(svc, {}).update(values)
    return env
