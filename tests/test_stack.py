"""stack.py: start and stop order, the stack file, and the real services.json/setup.json facts."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

import stack as st

ROOT = Path(__file__).resolve().parent.parent
SERVICES = json.loads((ROOT / "services.json").read_text(encoding="utf-8"))["services"]
FACTS = st.facts_from_services(SERVICES)
CATALOG = st.catalog_from_dict(json.loads((ROOT / "setup.json").read_text(encoding="utf-8")))
BASE = [s["slug"] for s in SERVICES if s.get("tier") == "min"]

F = {
    "db": st.AppFacts(),
    "login": st.AppFacts(needs=("db",)),
    "app": st.AppFacts(needs=("login",), comes_with=("helper",), uses=("mail",)),
    "helper": st.AppFacts(needs=("app",)),
    "other": st.AppFacts(needs=("login",)),
    "mail": st.AppFacts(),
    "proxy": st.AppFacts(),
}


def test_needs_first_then_the_app_then_what_comes_with_it():
    plan = st.resolve(["app"], F)
    assert plan.order == ("db", "login", "app", "helper")
    assert plan.reason == {"app": "chosen", "login": "needed by app", "db": "needed by login", "helper": "comes with app"}
    assert plan.added() == ["db", "login", "helper"]


def test_support_that_needs_its_own_app_is_not_a_loop():
    assert st.resolve(["helper"], F).order == ("db", "login", "app", "helper")


def test_support_taken_out_stays_out_but_needs_win():
    assert st.resolve(["app"], F, skip=["helper"]).order == ("db", "login", "app")
    assert st.resolve(["app"], F, skip=["login"]).order == ("db", "login", "app", "helper")


def test_base_is_left_out_and_counts_as_present():
    plan = st.resolve(["app"], F, base=["db", "mail"])
    assert plan.order == ("login", "app", "helper")
    assert plan.missing_uses == {}


def test_uses_are_reported_not_started():
    plan = st.resolve(["app"], F)
    assert "mail" not in plan.order
    assert plan.missing_uses == {"app": ("mail",)}


def test_a_loop_or_an_unknown_app_stops_the_plan():
    with pytest.raises(st.StackError, match="loop: a -> b -> a"):
        st.resolve(["a"], {"a": st.AppFacts(needs=("b",)), "b": st.AppFacts(needs=("a",))})
    with pytest.raises(st.StackError, match="'nope' \\(needed by a\\)"):
        st.resolve(["a"], {"a": st.AppFacts(needs=("nope",))})


def test_stop_takes_support_and_releases_needs_nothing_else_uses():
    plan = st.stop_plan(["app"], F, running=["db", "login", "app", "helper"])
    assert plan.blocked == {}
    assert plan.order == ("helper", "app", "login", "db")


def test_stop_keeps_what_another_running_app_needs():
    plan = st.stop_plan(["app"], F, running=["db", "login", "app", "helper", "other"])
    assert plan.order == ("helper", "app")


def test_stop_keeps_the_base_and_the_saved_stack():
    plan = st.stop_plan(["app"], F, running=["db", "login", "app", "helper"], keep=["login"])
    assert plan.order == ("helper", "app")


def test_stopping_what_others_need_is_refused_unless_asked():
    running = ["db", "login", "app", "helper", "other"]
    plan = st.stop_plan(["login"], F, running=running)
    assert plan.blocked == {"login": ("app", "other")}
    forced = st.stop_plan(["login"], F, running=running, with_dependents=True)
    assert forced.blocked == {}
    assert set(forced.order) == {"login", "app", "helper", "other", "db"}
    assert forced.order.index("app") < forced.order.index("login") < forced.order.index("db")


def test_stop_only_touches_running_apps():
    assert st.stop_plan(["app"], F, running=["app"]).order == ("app",)


def test_stack_file_round_trip(tmp_path):
    s = st.Stack(users=5, reach=[st.Reach.DOMAIN, st.Reach.VPN], goals=["photos", "notes"],
                 choices={"notes": ["simple", "wiki"]}, email=st.Email.SMTP, add=["jellyfin"], remove=["ntfy"])
    path = tmp_path / "stack.toml"
    path.write_text(st.dump_stack(s), encoding="utf-8")
    assert st.load_stack(path) == s


@pytest.mark.parametrize(("text", "problem"), [
    ("users = 0", "users"),
    ('reach = ["moon"]', "reach"),
    ('email = "pigeon"', "email"),
    ("goals = [1]", "goals"),
    ("users = ", "stack.toml"),
])
def test_bad_stack_file_names_the_problem(tmp_path, text, problem):
    path = tmp_path / "stack.toml"
    path.write_text(text + "\n", encoding="utf-8")
    with pytest.raises(st.StackError, match=problem):
        st.load_stack(path)


def test_stack_apps_from_answers():
    s = st.Stack(goals=["notes", "ai"], choices={"ai": ["here"]}, add=["jellyfin"], remove=["ntfy"])
    assert st.stack_apps(s, CATALOG) == ["uptime-kuma", "silverbullet", "open-webui", "ollama", "mailpit", "jellyfin"]
    assert st.stack_env(s, CATALOG) == {"open-webui": {"OLLAMA_BASE_URL": "http://ollama:11434"}}
    with pytest.raises(st.StackError, match="no choice 'huge'"):
        st.stack_apps(st.Stack(goals=["notes"], choices={"notes": ["huge"]}), CATALOG)


# ── The real facts ──────────────────────────────────────────────────


def test_relations_name_real_services():
    slugs = set(FACTS)
    for slug, f in FACTS.items():
        for rel in (*f.needs, *f.comes_with, *f.uses, *(other for other, _ in f.pairs_with)):
            assert rel in slugs and (ROOT / "services" / rel).is_dir(), f"{slug} names {rel}, which is not a service"


def test_every_app_resolves_without_a_loop():
    for slug in FACTS:
        st.resolve([slug], FACTS, base=BASE)


def test_setup_apps_are_real_services():
    for goal in CATALOG.goals:
        for choice in goal.choices:
            for app in choice.apps:
                assert app in FACTS and (ROOT / "services" / app).is_dir(), f"setup.json goal {goal.id}: no service {app}"
            for svc in choice.env:
                assert (ROOT / "services" / svc / ".env.example").is_file(), f"goal {goal.id}: env for {svc}"


def test_every_app_can_be_picked_in_setup():
    """A new service needs a goal (or to be support, base or a shared server) so setup can offer it."""
    offered = {a for g in CATALOG.goals for c in g.choices for a in c.apps} | set(CATALOG.always) | {"mailpit"}
    support = {c for f in FACTS.values() for c in f.comes_with}
    left_out = {"wg-easy", "nginx", "valkey", "firefly-importer", "browser"}  # VPN question, NPM standby, shared cache, rides along, virtual hub
    missing = [s["slug"] for s in SERVICES
               if s.get("tier") not in (None, "min", "expose", "shared") and s["slug"] not in offered | support | left_out]
    assert not missing, f"not offered by any goal in setup.json: {missing}"


def test_quick_starts_resolve():
    for p in CATALOG.profiles:
        s = st.Stack(users=p.users, goals=list(p.goals), choices={k: list(v) for k, v in p.choices.items()})
        apps = st.stack_apps(s, CATALOG)
        plan = st.resolve(apps, FACTS, base=BASE)
        assert "uptime-kuma" in plan.order and "ntfy" in plan.order
        for goal in p.goals:
            CATALOG.goal(goal)


def test_nextcloud_always_brings_its_support():
    plan = st.resolve(["nextcloud"], FACTS, base=BASE)
    assert {"clamav", "onlyoffice", "whiteboard"} <= set(plan.order)
    assert plan.order.index("nextcloud") < plan.order.index("whiteboard")


def test_setup_json_is_not_git_ignored():
    """The repo ignores *.json; setup.json needs its own exception (as services.json has) or it never ships."""
    for name in ("setup.json", "services.json"):
        proc = subprocess.run(["git", "check-ignore", "-q", name], cwd=ROOT)
        assert proc.returncode == 1, f"{name} is git-ignored: add a !{name} line to .gitignore"


def test_pairs_are_suggested_not_started():
    plan = st.resolve(["miniflux"], FACTS, base=BASE)
    assert "wallabag" not in plan.order and "karakeep" not in plan.order
    assert {other for other, _ in plan.suggestions["miniflux"]} == {"wallabag", "karakeep"}
    both = st.resolve(["miniflux", "wallabag"], FACTS, base=BASE)
    assert "wallabag" not in {other for other, _ in both.suggestions.get("miniflux", ())}


def test_pairs_go_both_ways():
    for slug, f in FACTS.items():
        for other, _ in f.pairs_with:
            assert slug in {o for o, _ in FACTS[other].pairs_with}, f"{slug} pairs with {other}, but not the other way"


def test_a_goal_can_have_several_apps():
    s = st.Stack(goals=["notes"], choices={"notes": ["wiki", "simple"]})
    apps = st.stack_apps(s, CATALOG)
    assert apps.index("silverbullet") < apps.index("trilium")  # the goal's order, lighter first
    alone = st.stack_apps(st.Stack(goals=["notes"]), CATALOG)  # none picked: the first, lighter one
    assert "silverbullet" in alone and "trilium" not in alone


def test_old_single_pick_files_still_load(tmp_path):
    path = tmp_path / "stack.toml"
    path.write_text('goals = ["notes"]\n[choices]\n"notes" = "wiki"\n', encoding="utf-8")
    assert st.load_stack(path).choices == {"notes": ["wiki"]}
    path.write_text('[choices]\n"notes" = []\n', encoding="utf-8")
    with pytest.raises(st.StackError, match="notes"):
        st.load_stack(path)
