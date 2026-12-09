"""Make, homeserver.py, docker/_common.py and kubernetes/generate.py all read .env files. They must get the
value Docker Compose gets, or a host fix, a script and a container quietly use different settings: the
Makefile's envget once passed `HOST_DATA_MOUNTS=""/mnt/a /mnt/b""` (quotes kept) to the host script."""

from __future__ import annotations

import importlib.util
import re
import subprocess
from pathlib import Path

import pytest

import homeserver as hs

ROOT = Path(__file__).resolve().parent.parent

# line in .env -> the value Compose uses
CASES = {
    "A=plain": "plain",
    'A="/mnt/a /mnt/b"': "/mnt/a /mnt/b",
    "A='22/tcp 443/tcp'": "22/tcp 443/tcp",
    "A=ufw # or nftables": "ufw",
    "A=ufw\t# tab before the comment": "ufw",
    'A="has # inside" # and a comment': "has # inside",
    "A=pass#word": "pass#word",          # no space before #: part of the value
    "A=": "",
    "A=  spaced  ": "spaced",
    "A = around": "around",
    "A=http://x/?q=1#frag": "http://x/?q=1#frag",
}


def load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def make_envget(env_file: Path, tmp: Path) -> str:
    text = (ROOT / "Makefile").read_text()
    m = re.search(r"^HASH := .*?\n(envget = .*?\n(?:  .*\n)*)", text, re.M)
    assert m, "envget definition not found in the Makefile"
    mk = tmp / "envget.mk"
    mk.write_text(m.group(0) + f"$(info [$(call envget,A,{env_file})])\nall: ;@:\n")
    out = subprocess.run(["make", "-s", "-f", str(mk)], capture_output=True, text=True, check=True).stdout
    return out.strip()[1:-1]


@pytest.mark.parametrize("line", CASES)
def test_every_reader_gets_the_value_compose_gets(line, tmp_path):
    env = tmp_path / ".env"
    env.write_text(f"# header\nA=old\n{line}\n")       # the last KEY= line wins, as in Compose
    want = CASES[line]
    common = load(ROOT / "docker/_common.py", "_common_under_test")
    gen = load(ROOT / "kubernetes/generate.py", "generate_under_test")
    got = {
        "homeserver.py": hs.load_env_file(env)["A"],
        "docker/_common.py": common.load_env_file(env)["A"],
        "kubernetes/generate.py": gen.load_env(env)["A"],
        "Makefile envget": make_envget(env, tmp_path),
    }
    assert got == dict.fromkeys(got, want)
