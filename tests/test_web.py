"""The web page (web/): which commands its buttons run, who may use it, and that jobs outlive the server."""

from __future__ import annotations

import json
import sys
import time

import pytest
from fastapi.testclient import TestClient

import homeserver as hs
import stack as stacklib
from web import facts, server
from web.jobs import Busy, Jobs

KEY = "k" * 43


@pytest.fixture
def root(fake, tmp_path, monkeypatch):
    """A repo of our own for what the page writes: root .env, stack.toml and the apps' .env files."""
    services = tmp_path / "services"
    for src in hs.SERVICES_DIR.iterdir():
        if src.is_dir():
            (services / src.name).mkdir(parents=True)
            for f in [src / ".env.example", *src.glob("*compose*.yml")]:
                if f.is_file():
                    (services / src.name / f.name).write_bytes(f.read_bytes())
    example = (hs.BASE_DIR / ".env.example").read_text()
    (tmp_path / ".env.example").write_text(example)
    monkeypatch.setattr(hs, "BASE_DIR", tmp_path)
    monkeypatch.setattr(hs, "SERVICES_DIR", services)
    monkeypatch.setattr(hs, "STACK_FILE", tmp_path / "stack.toml")
    monkeypatch.setattr(hs, "load_env_file", lambda p: {
        m.group(1): hs.env_value(m.group(2)) for ln in (p.read_text().splitlines() if p.is_file() else ())
        if (m := hs._ENV_KEY_LINE.match(ln))})
    monkeypatch.setattr(hs, "default_runtime", lambda root: "docker")
    return tmp_path


def steps(**body):
    reply = facts.answer("command", body)
    return reply["ok"]["steps"] if "ok" in reply else reply["problem"]


ANSWERS = {"users": 2, "reach": ["home"], "goals": ["photos", "notes"], "choices": {"notes": ["wiki"]}, "email": "catch"}


# ── Buttons ──


def test_buttons_run_homeserver_commands(root):
    hs.save_stack(stacklib.Stack(goals=["photos"]))
    hs.BACKEND.running |= {"immich", "ntfy"}
    env = hs.HOMESERVER_ENV_DEFAULT
    assert steps(action="start", app="memos" if "memos" in hs.APP_FACTS else "trilium")[0][0] == "add"
    assert steps(action="stop", app="immich") == [[env, "down", "immich"]]
    assert steps(action="remove", app="immich") == [["remove", "immich", "--yes"]]
    assert steps(action="backup", app="immich") == [["backups", "save", "immich"]]
    assert steps(action="restore", app="immich", copy="0123abcd") == [["backups", "restore", "immich", "--date", "0123abcd", "--yes"]]


@pytest.mark.parametrize("body", [
    {"action": "start", "app": "--yes"}, {"action": "start", "app": "../etc"}, {"action": "start", "app": ["immich"]},
    {"action": "start"}, {"action": "reset", "app": "immich"}, {"action": "restore", "app": "immich", "copy": "--yes"},
    {"action": "restore", "app": "immich"}, {"action": "stop", "app": "nginx-plain"}, {"action": "stop", "app": "immich"},
])
def test_bad_requests_are_refused(root, body):
    hs.save_stack(stacklib.Stack())
    assert "problem" in facts.answer("command", body)


def test_an_app_others_need_is_not_stopped(root, monkeypatch):
    hs.save_stack(stacklib.Stack())
    monkeypatch.setattr(hs, "APP_FACTS", {**hs.APP_FACTS, "immich": stacklib.AppFacts(needs=("ollama",))})
    hs.BACKEND.running |= {"immich", "ollama"}
    assert "needed by Immich" in steps(action="stop", app="ollama")


def test_a_server_without_a_stack_still_gets_start(root):
    assert steps(action="start", app="trilium")[1][1:3] == ["up", "trilium"]


def test_every_app_is_listed_with_its_state(root):
    hs.BACKEND.running.add("immich")
    apps = {a["slug"]: a for a in facts.answer("state", {})["ok"]["apps"]}
    assert apps["immich"]["running"] and not apps["trilium"]["running"]
    assert apps["nginx-plain"]["base"]
    assert {a["category"] for a in apps.values()} <= set(facts.CATEGORIES)


# ── Setup ──


def test_preview_writes_nothing_and_save_writes_the_answers(root, monkeypatch):
    for key in hs.PATH_KEYS:
        monkeypatch.setattr(hs, key, None)
    body = {**ANSWERS, "folder": str(root / "mine")}
    before = sorted(p for p in root.rglob("*"))
    preview = facts.answer("setup_preview", body)["ok"]
    assert {"immich", "trilium"} <= {a["slug"] for a in preview["apps"]}
    assert sorted(p for p in root.rglob("*")) == before

    assert facts.answer("setup_save", body) == {"ok": {}}
    env = hs.load_env_file(root / ".env")
    assert env["DATA_DIR"] == str(root / "mine") and env["ACCESS"] == "local" and (root / "mine/snapshots").is_dir()
    assert (root / ".env").stat().st_mode & 0o077 == 0
    assert hs.saved_stack().choices == {"notes": ["wiki"]}
    assert steps(action="setup") == [["setup", "--answers", str(root / "stack.toml"), "--yes"]] or hs.missing_paths()


def test_home_network_without_a_domain_uses_local_names(root, monkeypatch):
    monkeypatch.setattr(hs, "home_network_problem", lambda: None)
    body = {**ANSWERS, "folder": str(root / "mine"), "reach": ["lan"], "domain": ""}
    preview = facts.answer("setup_preview", body)["ok"]
    assert any("homeserver.local" in n for n in preview["notes"])
    assert facts.answer("setup_save", body) == {"ok": {}}
    env = hs.load_env_file(root / ".env")
    assert (env["ACCESS"], env["DOMAIN"], env["HOME_NETWORK"]) == ("home", "local", "on")


def test_home_network_is_refused_on_a_public_address(root, monkeypatch):
    monkeypatch.setattr(hs, "home_address", lambda: "8.8.8.8")
    assert "public address" in facts.answer("setup_save", {**ANSWERS, "folder": str(root / "x"), "reach": ["lan"]})["problem"]
    assert not (root / ".env").exists()


def test_setup_keeps_folders_that_are_set_and_apps_changed_by_hand(root):
    hs.set_root_env({"DATA_DIR": "/a", "MEDIA_DIR": "/b", "BACKUP_ROOT": "/c"})
    hs.save_stack(stacklib.Stack(add=["forgejo"], remove=["ntfy"]))
    assert facts.answer("setup_save", {**ANSWERS, "folder": str(root / "other")}) == {"ok": {}}
    assert hs.load_env_file(root / ".env")["DATA_DIR"] == "/a"
    assert (hs.saved_stack().add, hs.saved_stack().remove) == (["forgejo"], ["ntfy"])


def test_podman_can_be_picked_and_only_when_it_works(root, monkeypatch):
    body = {**ANSWERS, "folder": str(root / "mine"), "runtime": "podman"}
    monkeypatch.setattr(hs, "runtime_problem", lambda r: "Podman isn't installed" if r == "podman" else None)
    assert "isn't installed" in facts.answer("setup_save", body)["problem"] and not (root / ".env").exists()
    monkeypatch.setattr(hs, "runtime_problem", lambda r: None)
    assert facts.answer("setup_save", body) == {"ok": {}}
    env = hs.load_env_file(root / ".env")
    assert env["RUNTIME"] == "podman" and env["DOCKER_SOCKET"] == hs.podman_socket()
    assert "problem" in facts.answer("setup_save", {**body, "runtime": "rm"})


@pytest.mark.parametrize("change", [
    {"folder": "relative"}, {"folder": "/tmp/x\nACCESS=internet"}, {"folder": "/tmp/$HOME"}, {"users": 0}, {"users": "2"},
    {"goals": ["nope"]}, {"reach": ["domain"], "domain": ""}, {"reach": ["domain"], "domain": "yourdomain.com"},
    {"reach": ["domain"], "domain": "a.net\nX=1"},
])
def test_bad_answers_are_refused_before_anything_is_written(root, change):
    reply = facts.answer("setup_save", {**ANSWERS, "folder": str(root / "mine"), **change})
    assert reply.get("problem")
    assert not (root / ".env").exists() and not (root / "stack.toml").exists()


def test_typed_values_reach_the_env_file_also_when_the_key_is_there_empty(root):
    ask = facts._asks(["cloudflared"])[0]
    env = root / "services/cloudflared/.env"
    for before in (None, f"{ask['key']}=\nOTHER=kept\n"):
        env.unlink(missing_ok=True)
        if before:
            env.write_text(before)
        facts._write_answers({"answers": [{"service": "cloudflared", "key": ask["key"], "value": "abc123"}]}, ["cloudflared"], {})
        assert hs.load_env_file(env)[ask["key"]] == "abc123"
    assert hs.load_env_file(env)["OTHER"] == "kept"
    with pytest.raises(facts.Problem):  # it has a value now, so it isn't asked for
        facts._write_answers({"answers": [{"service": "cloudflared", "key": ask["key"], "value": "other"}]}, ["cloudflared"], {})


# ── Backup drive ──


def test_connect_a_new_drive_only_after_the_password_was_written_down(root):
    (root / "usb").mkdir()
    folder = str(root / "usb/backups")
    found = facts.answer("store_check", {"folder": folder})["ok"]
    assert not found["exists"] and found["same_disk"]
    body = {"folder": folder, "password": found["password"]}
    assert "doesn't match" in facts.answer("store_setup", {**body, "confirm": "nope"})["problem"]
    assert not (root / ".env").exists()
    assert facts.answer("store_setup", {**body, "confirm": found["password"][-4:]}) == {"ok": {}}
    assert hs.load_env_file(root / ".env")["BACKUP_STORE_PASSWORD"] == found["password"]


def test_a_wrong_password_for_an_existing_drive_says_so(root):
    (root / "usb/restic").mkdir(parents=True)
    (root / "usb/restic/config").write_text("x")
    hs.BACKEND.restic_exit["cat"] = 12
    reply = facts.answer("store_setup", {"folder": str(root / "usb"), "password": "wrong"})
    assert "password is wrong" in reply["problem"] and not (root / ".env").exists()


def test_backups_lists_apps_with_their_copies(root, monkeypatch):
    (root / "usb/restic").mkdir(parents=True)
    (root / "usb/restic/config").write_text("x")
    monkeypatch.setattr(hs, "BACKUP_STORE", root / "usb")
    monkeypatch.setattr(hs, "BACKUP_STORE_PASSWORD", "pw")
    hs.BACKEND.volumes.add("trilium_data")
    hs.BACKEND.saved.append({"id": "ab" * 32, "time": "2026-12-31T10:00:00Z", "tags": ["app:immich"],
                             "summary": {"total_bytes_processed": 5}})
    apps = {a["slug"]: a for a in facts.answer("backups", {})["ok"]["apps"]}
    assert apps["trilium"]["last"] is None and apps["immich"]["copies"][0]["id"] == "ab" * 6


# ── Server ──


@pytest.fixture
def client(tmp_path):
    return TestClient(server.create_app(KEY, Jobs(tmp_path / "jobs")), base_url="http://127.0.0.1:8190")


def test_every_api_address_needs_the_key(client):
    calls = [("GET", "/api/jobs"), ("GET", "/api/ask/state"), ("GET", "/api/jobs/1/log"), ("POST", "/api/jobs"),
             ("POST", "/api/ask/setup_save")]
    for method, path in calls:
        for headers in ({}, {"X-Key": "wrong"}):
            assert client.request(method, path, headers=headers, json={} if method == "POST" else None).status_code == 401, path


def test_a_website_pointing_its_name_here_is_refused(client):
    assert client.get("/", headers={"Host": "evil.test"}).status_code == 400
    assert client.get("/").status_code == 200


def test_page_allows_only_its_own_scripts(client):
    reply = client.get("/")
    assert "script-src 'self'" in reply.headers["content-security-policy"]
    assert client.get("/static/app.js").status_code == 200


def test_unknown_questions_are_not_run(client):
    for q in ("command", "setup_save", "nope"):
        assert client.get(f"/api/ask/{q}", headers={"X-Key": KEY}).status_code == 404
    assert client.post("/api/ask/command", headers={"X-Key": KEY}, json={}).status_code == 404


# ── Jobs (real processes: a small script stands in for the runner) ──

FAKE_RUNNER = """
import json, pathlib, sys, time
job = pathlib.Path(sys.argv[1])
print("héllo", flush=True)
while not (job / "go").exists(): time.sleep(0.02)
print("bye")
(job / "exit").write_text(json.loads((job / "job.json").read_text())["steps"][0][0])
"""


@pytest.fixture
def jobs(tmp_path, monkeypatch):
    import subprocess
    monkeypatch.undo()
    assert subprocess.run.__module__ == "subprocess"
    return Jobs(tmp_path / "jobs", runner=("-c", FAKE_RUNNER))


def until(check):
    for _ in range(500):
        if check():
            return
        time.sleep(0.02)
    raise AssertionError("timed out")


def test_one_job_at_a_time_and_a_new_server_finds_it(jobs):
    first = jobs.start("First", [["0"]])
    again = Jobs(jobs.folder, runner=jobs.runner)  # the server was restarted
    assert again.get(first["id"])["status"] == "running"
    with pytest.raises(Busy):
        again.start("Second", [["0"]])
    until(lambda: again.log(first["id"], 0)["text"] == "héllo\n")
    (jobs.folder / first["id"] / "go").touch()
    until(lambda: again.get(first["id"])["status"] == "done")
    part = again.log(first["id"], len("héllo\n".encode()))
    assert part["text"] == "bye\n" and again.log(first["id"], part["next"])["more"] is False
    until(lambda: not again._busy())
    second = again.start("Second", [["3"]])
    (jobs.folder / second["id"] / "go").touch()
    until(lambda: again.get(second["id"])["status"] == "failed")
    assert [j["title"] for j in again.list()] == ["Second", "First"]


def test_a_killed_job_is_not_shown_as_running(tmp_path):
    jobs = Jobs(tmp_path / "jobs", runner=("-c", "import os; os._exit(9)"))
    job = jobs.start("Killed", [["x"]])
    until(lambda: jobs.get(job["id"])["status"] == "stopped")


def test_runner_stops_at_the_first_command_that_fails(tmp_path, monkeypatch):
    from web import runner
    script = tmp_path / "homeserver.py"
    script.write_text("import sys; open(sys.argv[1], 'w').close(); sys.exit(int(sys.argv[2]))")
    monkeypatch.setattr(runner, "HOMESERVER", script)
    names = [str(tmp_path / n) for n in "abc"]
    (tmp_path / "job.json").write_text(json.dumps({"steps": [[names[0], "0"], [names[1], "4"], [names[2], "0"]]}))
    assert runner.main(tmp_path) == 4 and (tmp_path / "exit").read_text() == "4"
    assert (tmp_path / "b").exists() and not (tmp_path / "c").exists()


def test_facts_answers_in_a_fresh_process():
    import subprocess
    proc = subprocess.run([sys.executable, "-m", "web.facts", "setup_options"], input="{}", cwd=server.REPO, capture_output=True, text=True)
    assert json.loads(proc.stdout)["ok"]["goals"], proc.stderr
