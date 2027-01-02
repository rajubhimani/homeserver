"""The stack commands on FakeBackend: setup's questions, start/stop/add/remove, the first-run guard."""

from __future__ import annotations

import builtins
import http.server
import shutil
import stat
import sys
import threading

import pytest

import homeserver as hs
import stack as st


@pytest.fixture
def home(fake, tmp_path, monkeypatch):
    """A repo root in tmp_path (root .env, stack.toml); service .env files are never written to the real repo."""
    root = tmp_path / "root"
    root.mkdir()
    shutil.copy(hs.BASE_DIR / ".env.example", root / ".env.example")
    monkeypatch.setattr(hs, "BASE_DIR", root)
    monkeypatch.setattr(hs, "STACK_FILE", root / "stack.toml")
    monkeypatch.setattr(hs, "write_stack_envs", lambda services, answers, overrides: None)
    monkeypatch.setattr(hs, "first_run_done", lambda service: True)
    wired: list[str] = []
    monkeypatch.setattr(hs, "run_after_start", wired.append)
    monkeypatch.setattr(hs, "WIRED_IN_TEST", wired, raising=False)
    return root


def save(stack: st.Stack) -> None:
    hs.STACK_FILE.write_text(st.dump_stack(stack), encoding="utf-8")


def test_set_root_env_replaces_in_place_and_appends(home):
    hs.set_root_env({"DOMAIN": "home.test", "NEW_KEY": "1"})
    text = (home / ".env").read_text(encoding="utf-8")
    assert "\nDOMAIN=home.test\n" in "\n" + text
    assert text.count("\nDOMAIN=") == 1 and text.rstrip().endswith("NEW_KEY=1")
    assert "HOMESERVER_SUBNET=" in text  # other lines kept
    assert stat.S_IMODE((home / ".env").stat().st_mode) == 0o600


def test_setup_questions(home, tmp_path, monkeypatch, capsys):
    answers = {
        "Pick one": "2",  # family
        "How many people": "",
        "Pick": "5",  # through the domain
        "Your domain": "home.test",
        "DATA_DIR": str(tmp_path / "d"),
        "MEDIA_DIR": str(tmp_path / "m"),
        "BACKUP_ROOT": str(tmp_path / "b"),
        "Use a separate folder": "y",
        "Create it?": "y",
        "Toggle": "",
        "Real email?": "",
        "How do you like to write?": "",
    }

    choice_answers = iter(["", "1 2"])  # files: keep the quick start's pick; notes: SilverBullet and Trilium

    def fake_input(prompt: str = "") -> str:
        if "Pick (e.g. 1 2)" in prompt:
            return next(choice_answers)
        for key, val in answers.items():
            if key in prompt:
                return val
        return ""  # choice questions: keep the default

    monkeypatch.setattr(builtins, "input", fake_input)
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
    stack, root_set = hs.ask_setup(None, hs.load_catalog())
    family = hs.load_catalog().profile("family")
    assert stack.users == family.users and stack.goals == [g.id for g in hs.load_catalog().goals if g.id in family.goals]
    assert stack.reach == [st.Reach.DOMAIN] and stack.email is st.Email.CATCH
    assert stack.choices["files"] == ["cloud"]
    assert stack.choices["notes"] == ["simple", "wiki"]
    assert root_set["DOMAIN"] == "home.test" and root_set["WG_TUNNEL"] == "off"
    assert (tmp_path / "d").is_dir() and (tmp_path / "b").is_dir()
    shown = capsys.readouterr().out
    assert "Back up photos and videos from phones  · instead of Google Photos" in shown  # services.json "replaces"
    assert "(Nextcloud)  · instead of Google Drive" in shown


def test_setup_starts_private_by_default(home, tmp_path, monkeypatch):
    """Enter on every question: this machine only, one data folder, and it never asks for a domain."""
    def fake_input(prompt: str = "") -> str:
        assert "Your domain" not in prompt
        return ""

    monkeypatch.setenv("HOME", str(tmp_path / "me"))  # the default folder is ~/homeserver-data
    monkeypatch.setattr(builtins, "input", fake_input)
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
    stack, root_set = hs.ask_setup(None, hs.load_catalog())
    assert stack.reach == [st.Reach.HOME]
    assert (root_set["ACCESS"], root_set["WG_TUNNEL"]) == ("local", "off") and "DOMAIN" not in root_set
    data = "~/homeserver-data"
    assert [root_set[k] for k in hs.PATH_KEYS] == [data, f"{data}/media", f"{data}/snapshots"]
    assert (tmp_path / "me" / "homeserver-data" / "snapshots").is_dir()


def test_setup_answers_need_the_root_paths(home, cli, tmp_path):
    answers = tmp_path / "answers.toml"
    answers.write_text(st.dump_stack(st.Stack(goals=["notes"])), encoding="utf-8")
    shutil.copy(home / ".env.example", home / ".env")
    assert cli("setup", "--answers", str(answers)) == 1
    assert not hs.STACK_FILE.exists()


def test_stack_commands_need_setup(home, cli):
    assert cli("start") == 1
    assert cli("plan", "family") == 0


def test_start_stop_add_remove(home, cli, fake, monkeypatch):
    # a server reached through the domain, whatever ACCESS this machine's own .env has
    monkeypatch.setattr(hs, "SERVICES_MIN", ["cloudflared", "acme", "nginx-plain", "landing"])
    save(st.Stack(reach=[st.Reach.DOMAIN], goals=["files", "notes"], choices={"files": ["cloud"]}))
    assert cli("start") == 0
    for svc in ("cloudflared", "nginx-plain", "nextcloud", "clamav", "onlyoffice", "whiteboard", "silverbullet",
                "uptime-kuma", "ntfy", "mailpit"):
        assert svc in fake.running, svc
    events = [e[1] for e in fake.events if e[0] == "up"]
    assert events.index("nextcloud") < events.index("whiteboard")
    assert hs.WIRED_IN_TEST == ["nextcloud"]  # connected to its support right after the start
    assert cli("start") == 0
    assert hs.WIRED_IN_TEST == ["nextcloud"]  # nothing new started: not run again

    assert cli("add", "jellyfin") == 0
    assert "jellyfin" in fake.running and st.load_stack(hs.STACK_FILE).add == ["jellyfin"]

    assert cli("remove", "clamav", "--no-backup") == 0  # support: not without a yes
    assert "clamav" in fake.running and st.load_stack(hs.STACK_FILE).remove == []
    assert cli("remove", "clamav", "--no-backup", "-y") == 0
    assert "clamav" not in fake.running and st.load_stack(hs.STACK_FILE).remove == ["clamav"]

    assert cli("remove", "landing") == 1  # the base stays
    assert cli("remove", "jellyfin", "--no-backup") == 0
    assert "jellyfin" not in fake.running and st.load_stack(hs.STACK_FILE).add == []

    assert cli("stop", "--no-backup") == 0
    assert "nextcloud" not in fake.running and "silverbullet" not in fake.running
    assert "nginx-plain" in fake.running and "cloudflared" in fake.running  # base


def test_stop_refuses_to_leave_a_trial_app_hanging(home, cli, fake):
    save(st.Stack(goals=["sso"]))
    assert cli("start") == 0
    assert cli("prod", "up", "code-server") == 0  # a one-off trial that needs authentik
    assert cli("stop", "--no-backup") == 1
    assert "authentik" in fake.running
    assert cli("stop", "--no-backup", "--with-dependents") == 0
    assert "authentik" not in fake.running and "code-server" not in fake.running


def test_removed_support_stays_switched_off_after_wiring(home, cli, fake):
    save(st.Stack(goals=["files"], choices={"files": ["cloud"]}, remove=["clamav"]))
    assert cli("start") == 0
    assert "clamav" not in fake.running and hs.WIRED_IN_TEST == ["nextcloud"]
    unhooks = [c["cmd"] for c in fake.exec_calls if c["container"] == "nextcloud"]
    assert unhooks == [["runuser", "-u", "www-data", "--", "php", "occ", "app:disable", "files_antivirus"]]


def test_no_wg_keeps_wg_easy_out_of_the_base(home, cli, fake, monkeypatch):
    monkeypatch.setattr(hs, "NO_WG_START", False)
    save(st.Stack(reach=[st.Reach.DOMAIN, st.Reach.VPN]))
    assert cli("start", "--no-wg") == 0
    assert "wg-easy" not in fake.running and "nginx-plain" in fake.running


def test_held_hosts_round_trip(home, fake, monkeypatch):
    monkeypatch.setattr(fake, "container_status", lambda name: "running")
    hs.set_held("portainer", hold=True)
    assert f"portainer.{hs.DOMAIN}" in hs.held_hosts()
    assert hs._held_file().read_text().splitlines()[-1] == f"portainer.{hs.DOMAIN} 1;"
    hs.set_held("portainer", hold=False)
    assert hs.held_hosts() == set()
    assert [c["cmd"] for c in fake.exec_calls if c["container"] == "nginx-plain"] == [["nginx", "-s", "reload"]] * 2


class _Handler(http.server.BaseHTTPRequestHandler):
    replies: dict[str, tuple[int, bytes]] = {}

    def do_GET(self):  # noqa: N802 - http.server's name
        code, body = self.replies.get(self.path, (404, b""))
        self.send_response(code)
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


@pytest.fixture
def local_app(monkeypatch):
    server = http.server.HTTPServer(("127.0.0.1", 0), _Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server.server_address[1]
    server.shutdown()


@pytest.mark.parametrize(("spec", "reply", "done"), [
    ({"path": "/api/users/admin/check", "done_status": 204}, (204, b""), True),
    ({"path": "/api/users/admin/check", "done_status": 204}, (404, b""), False),
    ({"path": "/api/beszel/first-run", "done_false": "firstRun"}, (200, b'{"firstRun":false}'), True),
    ({"path": "/api/beszel/first-run", "done_false": "firstRun"}, (200, b'{"firstRun":true}'), False),
])
def test_first_run_done_reads_the_apps_own_signal(local_app, monkeypatch, spec, reply, done):
    _Handler.replies = {spec["path"]: reply}
    monkeypatch.setitem(hs._SERVICES_BY_SLUG, "demo", {"first_run": {**spec, "port": local_app}})
    assert hs.first_run_done("demo") is done


def test_first_run_unknown_when_the_app_does_not_answer(monkeypatch):
    monkeypatch.setitem(hs._SERVICES_BY_SLUG, "demo", {"first_run": {"port": 1, "path": "/", "done_status": 204}})
    assert hs.first_run_done("demo") is None
