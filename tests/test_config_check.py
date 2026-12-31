"""The start-up config check: every .env against its .env.example (the schema), before anything starts.

The `fake` fixture turns the check off for the lifecycle tests (the real service folders have no .env here), so these
tests put the real config_ready back and point SERVICES_DIR / BASE_DIR at folders they write themselves.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from conftest import REPO, hs

EXAMPLE = """\
# Postgres
# @check required min-len=12
POSTGRES_PASSWORD=your_strong_password

# @check port
APP_PORT=8080

# @check one-of=debug,info,error
LOG_LEVEL=info

# optional
EXTRA=
"""
GOOD = "POSTGRES_PASSWORD=s3cret-and-long\nAPP_PORT=8080\nLOG_LEVEL=info\nEXTRA=\n"
COMPOSE = "services:\n  app:\n    image: x\n    ports: ['${APP_PORT}:80']\n"


@pytest.fixture(autouse=True)
def public_access(monkeypatch):
    """DOMAIN is only checked when it is used: test that, whatever ACCESS this machine's own .env has."""
    monkeypatch.setattr(hs, "LOCAL_ACCESS", False)
    monkeypatch.setattr(hs, "ACCESS", hs.Access.INTERNET)


@pytest.fixture
def svc(fake, tmp_path, monkeypatch):
    """A service 'app' under its own SERVICES_DIR, a root .env that passes, and the real config check."""
    services = tmp_path / "services"
    d = services / "app"
    d.mkdir(parents=True)
    (d / ".env.example").write_text(EXAMPLE)
    (d / ".env").write_text(GOOD)
    (d / "compose.yml").write_text(COMPOSE)
    root = tmp_path / "root"
    root.mkdir()
    (root / ".env.example").write_text("DOMAIN=yourdomain.com\n")
    (root / ".env").write_text("DOMAIN=home.lan\n")
    monkeypatch.setattr(hs, "SERVICES_DIR", services)
    monkeypatch.setattr(hs, "BASE_DIR", root)
    monkeypatch.setattr(hs, "config_ready", REAL_CONFIG_READY)
    monkeypatch.setattr(hs, "load_env_file", REAL_LOAD_ENV_FILE)  # the fixture reads .env.example in place of .env
    hs._CONFIG_RESULTS.clear()
    hs.RUN_FAILED.clear()
    return d


REAL_CONFIG_READY = hs.config_ready
REAL_LOAD_ENV_FILE = hs.load_env_file


def errors_for(d, env_text: str) -> list[str]:
    (d / ".env").write_text(env_text)
    return hs.service_config_problems("app", "dev")[0]


# ── rules ──

def test_a_complete_env_passes(svc):
    assert hs.service_config_problems("app", "dev") == ([], [])
    assert hs.config_ready("app", "dev")


def test_a_missing_key_is_named(svc):
    errs = errors_for(svc, "POSTGRES_PASSWORD=s3cret-and-long\nAPP_PORT=8080\nEXTRA=\n")
    assert len(errs) == 1 and "missing LOG_LEVEL" in errs[0]


def test_placeholder_text_is_refused_and_the_value_never_shown(svc):
    errs = errors_for(svc, GOOD.replace("s3cret-and-long", "your_strong_password"))
    assert errs == ["POSTGRES_PASSWORD is still the example's placeholder text: set a real value"]


@pytest.mark.parametrize("value", ["changeme", "change-me", "PLEASE_CHANGE_ME", "your-secret", "replace_me_now"])
def test_every_placeholder_form_is_caught(svc, value):
    assert errors_for(svc, GOOD.replace("s3cret-and-long", value))


def test_rules_report_what_is_wrong_without_the_value(svc):
    errs = errors_for(svc, "POSTGRES_PASSWORD=short1\nAPP_PORT=99999\nLOG_LEVEL=loud\nEXTRA=\n")
    assert errs == [
        "POSTGRES_PASSWORD is 6 characters, needs at least 12",
        "APP_PORT is not a port number (1-65535)",
        "LOG_LEVEL is not one of: debug, info, error",
    ]
    assert not any("short1" in e or "loud" in e for e in errs)


def test_required_empty_is_an_error_optional_empty_is_fine(svc):
    errs = errors_for(svc, "POSTGRES_PASSWORD=\nAPP_PORT=8080\nLOG_LEVEL=info\nEXTRA=\n")
    assert errs == ["POSTGRES_PASSWORD is empty: it must be set"]


def test_blanking_a_key_that_has_a_default_only_warns(svc):
    (svc / ".env").write_text("POSTGRES_PASSWORD=s3cret-and-long\nAPP_PORT=\nLOG_LEVEL=info\nEXTRA=\n")
    errors, warnings = hs.service_config_problems("app", "dev")
    assert errors == ["compose.yml needs APP_PORT"] or errors == []
    assert warnings == ["APP_PORT is empty (the example has a value)"]


@pytest.mark.parametrize("value", ["yourdomain.com", "admin@example.com", "https://app.yourdomain.com"])
def test_the_examples_domains_and_addresses_are_refused(svc, value):
    assert hs.root_config_problems() == ([], [])
    (svc.parent.parent / "root" / ".env").write_text(f"DOMAIN={value}\n")
    assert hs.root_config_problems() == (
        ["DOMAIN still has the example's domain or address (yourdomain / example.com): set your own"], [])


@pytest.mark.parametrize("check, arg, good, bad", [
    ("len", "4", "abcd", "abc"),
    ("min-len", "4", "abcde", "abc"),
    ("int", "", "-12", "1.5"),
    ("port", "", "443", "0"),
    ("bool", "", "TRUE", "maybe"),
    ("url", "", "postgres://db:5432/x", "db:5432"),
    ("email", "", "me@home.lan", "me@home"),
    ("hex", "", "deadBEEF09", "xyz"),
    ("ip", "", "192.168.1.10", "192.168.1.300"),
    ("one-of", "a,b", "b", "c"),
    ("pattern", r"base64:\S+", "base64:abc", "abc"),
])
def test_each_rule(check, arg, good, bad):
    c = hs.Check(check)
    assert hs.rule_problem(c, arg, good, None) is None
    assert hs.rule_problem(c, arg, bad, None)


def test_path_exists_is_relative_to_the_service_folder(svc):
    (svc / "certs").mkdir()
    assert hs.rule_problem(hs.Check.PATH_EXISTS, "", "./certs", "app") is None
    assert "does not exist" in hs.rule_problem(hs.Check.PATH_EXISTS, "", "./nope", "app")


@pytest.mark.parametrize("line", ["requird", "len", "len=x", "port=1", "pattern=(", "one-of"])
def test_a_misspelled_rule_is_an_error_not_ignored(line):
    with pytest.raises(ValueError):
        hs.parse_check_rules(line)


def test_a_bad_check_line_stops_the_start_and_names_the_line(svc):
    (svc / ".env.example").write_text("# @check requird\nA=1\n")
    (svc / ".env").write_text("A=1\n")
    (svc / "compose.yml").write_text("services:\n  app:\n    image: x\n")
    errs = hs.service_config_problems("app", "dev")[0]
    assert len(errs) == 1 and ".env.example:1" in errs[0] and "requird" in errs[0]


def test_rules_attach_only_to_the_key_directly_below(svc):
    schema = hs.env_schema(svc / ".env.example")
    assert schema["POSTGRES_PASSWORD"].rules == ((hs.Check.REQUIRED, ""), (hs.Check.MIN_LEN, "12"))
    assert schema["EXTRA"].rules == ()


# ── compose variables ──

def test_a_compose_variable_nothing_sets_is_an_error(svc):
    (svc / "compose.yml").write_text(COMPOSE + "    environment: {A: '${NOT_SET_ANYWHERE}', B: '${OPT:-x}', C: '$$LITERAL'}\n"
                                     "    # ${IN_A_COMMENT}\n")
    errs = hs.service_config_problems("app", "dev")[0]
    assert errs == ["compose.yml uses ${NOT_SET_ANYWHERE}, but no .env sets it (Compose would put in an empty value)"]


def test_compose_required_variable_message_is_shown(svc):
    (svc / "compose.yml").write_text(COMPOSE + "    environment: {A: '${EXTRA:?set EXTRA to the LAN IP}'}\n")
    assert hs.service_config_problems("app", "dev")[0] == ["compose.yml needs EXTRA: set EXTRA to the LAN IP"]


# ── missing .env ──

def test_a_missing_env_is_an_error_with_both_ways_to_fix_it(svc):
    (svc / ".env").unlink()
    errs = hs.service_config_problems("app", "dev")[0]
    assert len(errs) == 1 and "make env s=app" in errs[0] and "restore app" in errs[0]


def test_a_missing_env_comes_back_from_the_newest_snapshot(svc, monkeypatch):
    monkeypatch.setattr(hs, "CONFIG_ROOT", svc.parent.parent)
    snap = hs.BACKUP_ROOT / "app" / "20261210-120000"
    snap.mkdir(parents=True)
    hs.write_config_archive([Path("services/app/.env")], snap, "config_20261210-120000.tar.gz")
    (svc / ".env").unlink()
    assert hs.config_ready("app", "dev")  # live, 2026-12-10: the put-back cleared the cache mid-check (KeyError)
    assert (svc / ".env").read_text() == GOOD


# ── where it runs ──

def test_up_refuses_and_starts_nothing(svc, fake):
    (svc / ".env").write_text(GOOD.replace("s3cret-and-long", "changeme"))
    assert hs.do_up("app", "dev", None) is False
    assert not fake.running


def test_up_of_several_starts_none_when_one_is_not_ready(svc, fake):
    other = svc.parent / "other"
    other.mkdir()
    (other / "compose.yml").write_text("services:\n  other:\n    image: x\n")
    (svc / ".env").write_text(GOOD.replace("s3cret-and-long", "changeme"))
    hs.run_list(hs.do_up, ["other", "app"], "dev", None, "Services")
    assert not fake.running
    assert hs.RUN_FAILED == ["app"]


def test_backup_restarts_a_running_service_even_with_a_config_problem(svc, fake, monkeypatch):
    monkeypatch.setattr(hs, "get_running_services", lambda: sorted(fake.running))  # "app" is in no tier list
    # It was running with this exact config a moment ago: refusing the restart would only leave it stopped.
    fake.running.add("app")
    (svc / ".env").write_text(GOOD.replace("s3cret-and-long", "changeme"))
    assert hs.do_backup("app", "dev", None)
    assert "app" in fake.running


def test_restore_refuses_before_stopping_anything(svc, fake, monkeypatch):
    monkeypatch.setattr(hs, "get_running_services", lambda: sorted(fake.running))
    fake.running.add("app")
    snap = hs.BACKUP_ROOT / "app" / "20261210-120000"
    snap.mkdir(parents=True)
    (svc / ".env").write_text(GOOD.replace("s3cret-and-long", "changeme"))
    assert hs.do_restore("app", "dev", None) is False
    assert "app" in fake.running and ("down", "app") not in fake.events


def test_restore_of_a_stopped_service_does_not_wait_on_its_config(svc, fake):
    snap = hs.BACKUP_ROOT / "app" / "20261210-120000"
    snap.mkdir(parents=True)
    (svc / ".env").write_text(GOOD.replace("s3cret-and-long", "changeme"))
    assert hs.do_restore("app", "dev", None)
    assert not fake.running


def test_restore_with_config_restarts_a_running_service_even_if_the_snapshot_config_is_stale(svc, fake, monkeypatch):
    # The snapshot's .env predates a key the example gained: reported, but the service was running, so it runs again.
    monkeypatch.setattr(hs, "get_running_services", lambda: sorted(fake.running))
    monkeypatch.setattr(hs, "CONFIG_ROOT", svc.parent.parent)
    snap = hs.BACKUP_ROOT / "app" / "20261210-120000"
    snap.mkdir(parents=True)
    (svc / ".env").write_text(GOOD.replace("LOG_LEVEL=info\n", ""))
    hs.write_config_archive([Path("services/app/.env")], snap, "config_20261210-120000.tar.gz")
    (svc / ".env").write_text(GOOD)
    fake.running.add("app")
    assert hs.do_restore("app", "dev", None, with_config=True)
    assert "app" in fake.running
    assert "LOG_LEVEL" not in (svc / ".env").read_text()


def test_the_check_runs_again_after_a_restore_writes_config(svc, monkeypatch):
    monkeypatch.setattr(hs, "CONFIG_ROOT", svc.parent.parent)
    snap = hs.BACKUP_ROOT / "app" / "20261210-120000"
    snap.mkdir(parents=True)
    hs.write_config_archive([Path("services/app/.env")], snap, "config_20261210-120000.tar.gz")
    (svc / ".env").write_text(GOOD.replace("s3cret-and-long", "changeme"))
    assert not hs.config_ready("app", "dev")
    hs.restore_config_archive(snap / "config_20261210-120000.tar.gz", overwrite=True)
    assert hs.config_ready("app", "dev")


def test_restart_is_checked_too(svc, fake):
    (svc / ".env").write_text(GOOD.replace("s3cret-and-long", "changeme"))
    hs.run_list(hs.do_restart, ["app"], "dev", None, "Services")
    assert hs.RUN_FAILED == ["app"] and not fake.events


def test_check_config_changes_nothing(svc, monkeypatch):
    monkeypatch.setattr(hs, "CONFIG_ROOT", svc.parent.parent)
    snap = hs.BACKUP_ROOT / "app" / "20261210-120000"
    snap.mkdir(parents=True)
    hs.write_config_archive([Path("services/app/.env")], snap, "config_20261210-120000.tar.gz")
    (svc / ".env").unlink()
    assert hs.do_check_config(["app"], "dev") == 1
    assert not (svc / ".env").exists()


def test_check_config_checks_the_root_env_on_a_fresh_install(svc):
    (svc / ".env").unlink()
    (svc.parent.parent / "root" / ".env").write_text("DOMAIN=yourdomain.com\n")
    assert hs.do_check_config([], "dev") == 1


@pytest.mark.parametrize("env_line", ["", "# DATA_ROOT=../../service_data/data/app\n", "DATA_ROOT=\n"])
def test_an_unset_data_root_is_fine_it_follows_data_dir(svc, env_line):
    # Unset or empty: homeserver.py uses <DATA_DIR>/data/<svc> (docs/10-new-services.md "DATA_ROOT").
    (svc / ".env.example").write_text(EXAMPLE + "DATA_ROOT=../../service_data/data/app\n")
    (svc / ".env").write_text(GOOD + env_line)
    assert hs.service_config_problems("app", "dev") == ([], [])


def test_a_set_path_setting_is_still_checked(svc):
    (svc / ".env.example").write_text(EXAMPLE + "# @check path-exists\nDATA_ROOT=../../service_data/data/app\n")
    (svc / ".env").write_text(GOOD + "DATA_ROOT=/nowhere/at/all\n")
    assert hs.service_config_problems("app", "dev")[0] == ["DATA_ROOT names a path that does not exist"]


def test_domain_in_a_service_env_is_left_to_the_root_check(svc):
    # compose_env sets DOMAIN from the root .env, and it wins over the service's copy.
    (svc / ".env.example").write_text(EXAMPLE + "DOMAIN=yourdomain.com\n")
    assert hs.service_config_problems("app", "dev") == ([], [])


def test_a_dependency_cycle_ends(svc, monkeypatch):
    monkeypatch.setattr(hs, "shared_dependencies", lambda s: (["app"], frozenset()))
    assert hs.config_ready("app", "dev")


def test_compose_question_mark_without_colon_allows_empty(svc):
    (svc / "compose.yml").write_text(COMPOSE + "    environment: {A: '${EXTRA?set it}', B: '${NOPE?set NOPE}', C: '${NOPE2-x}'}\n")
    assert hs.service_config_problems("app", "dev")[0] == ["compose.yml needs NOPE: set NOPE"]


def test_a_shared_database_with_no_env_blocks_its_apps(svc, monkeypatch):
    monkeypatch.setattr(hs, "shared_dependencies", lambda s: (["shared-postgres"], frozenset()) if s == "app" else ([], frozenset()))
    pg = svc.parent / "shared-postgres"
    pg.mkdir()
    (pg / ".env.example").write_text("POSTGRES_PASSWORD=your_strong_password\n")
    assert not hs.config_ready("app", "dev")


def test_the_shared_login_keys_must_not_be_empty(svc, monkeypatch):
    monkeypatch.setattr(hs, "shared_dependencies", lambda s: ([], frozenset({"EXTRA"})))
    assert hs.service_config_problems("app", "dev")[0] == ["EXTRA is empty: it must be set"]


def test_check_config_command(svc, monkeypatch, capsys):
    monkeypatch.setattr(hs.sys, "argv", ["homeserver.py", "check-config", "app"])
    assert hs.main() == 0
    (svc / ".env").write_text(GOOD.replace("s3cret-and-long", "changeme"))
    assert hs.main() == 1
    assert "app: config not ready" in capsys.readouterr().out


def test_check_config_rejects_an_unknown_service_and_env(svc, monkeypatch):
    monkeypatch.setattr(hs.sys, "argv", ["homeserver.py", "check-config", "nope"])
    assert hs.main() == 1
    monkeypatch.setattr(hs.sys, "argv", ["homeserver.py", "check-config", "--env", "stage", "app"])
    assert hs.main() == 1


# ── the repo's own examples ──

def test_every_check_line_in_the_repo_parses():
    bad = []
    for example in sorted([REPO / ".env.example", *REPO.glob("services/*/.env.example")]):
        try:
            hs.env_schema(example)
        except ValueError as exc:
            bad.append(str(exc))
    assert not bad, "\n".join(bad)


def test_every_example_passes_its_own_rules_apart_from_placeholders():
    # A rule an example value breaks (other than placeholder text the user replaces) is a wrong rule.
    bad = []
    for example in sorted(REPO.glob("services/*/.env.example")):
        for key, spec in hs.env_schema(example).items():
            if not spec.example or hs.PLACEHOLDER_TEXT.search(spec.example):
                continue
            bad += [f"{example.parent.name}: {key} {p}" for c, a in spec.rules
                    if c is not hs.Check.PATH_EXISTS and (p := hs.rule_problem(c, a, spec.example, None))]
    assert not bad, "\n".join(bad)


# Rules that constrain what a value looks like. Secrets get len=/min-len=/pattern=; a placeholder that isn't a
# secret (an email, a group id) is covered by its format rule.
VALUE_RULES = frozenset({hs.Check.LEN, hs.Check.MIN_LEN, hs.Check.PATTERN, hs.Check.INT, hs.Check.EMAIL,
                         hs.Check.URL, hs.Check.IP, hs.Check.PORT, hs.Check.HEX, hs.Check.ONE_OF})


def test_every_value_the_user_fills_in_has_a_rule_beyond_required():
    # A placeholder value marks something the user supplies, mostly secrets (password, key, token). `required`
    # alone would let "123" through, so each one also needs a strength or format rule (docs/10-new-services.md).
    bad = []
    for example in sorted([REPO / ".env.example", *REPO.glob("services/*/.env.example")]):
        for key, spec in hs.env_schema(example).items():
            if hs.PLACEHOLDER_TEXT.search(spec.example) and not any(c in VALUE_RULES for c, _ in spec.rules):
                bad.append(f"{example.parent.name}: {key}")
    assert not bad, "placeholder keys with only `required`:\n" + "\n".join(bad)


@pytest.mark.parametrize(("check", "arg", "value"), [
    (hs.Check.MIN_LEN, "32", "short-password"),
    (hs.Check.PATTERN, "base64:[A-Za-z0-9+/]{43}=", "base64:tooshort="),
    (hs.Check.PATTERN, r"eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+", "not-a-jwt"),
    (hs.Check.PATTERN, "tk_[A-Za-z0-9]{29}", "tk_short"),
])
def test_weak_or_malformed_secrets_are_refused(check, arg, value):
    assert hs.rule_problem(check, arg, value, None)
