#!/usr/bin/env python3
"""Put a service's configuration back to how it was at a git ref (default HEAD).

    uv run scripts/rollback_pins.py <service> [<ref>]          # show what would change
    uv run scripts/rollback_pins.py <service> [<ref>] --apply  # change it

Restores every tracked file under services/<service>/ (compose files, .env.example, Dockerfiles,
lockfiles) from <ref>. The real .env is not in git, so for each key whose .env.example value differs
between <ref> and now, .env is set to the <ref> value too, but only where .env still holds the current
example value (a value you changed by hand is reported, not touched).

`make rollback s=<service>` runs this and then restores the service's data from a snapshot
(homeserver.py restore), so pins and data go back together. Pure stdlib.
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
KEY = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)=(.*)$")


def git(*args: str, check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(REPO), *args], capture_output=True, text=True, check=check)


def parse_env(text: str) -> dict[str, str]:
    out = {}
    for line in text.splitlines():
        m = KEY.match(line)
        if m:
            out[m.group(1)] = m.group(2)
    return out


def main() -> int:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    apply = "--apply" in sys.argv
    if not args:
        print(__doc__)
        return 1
    svc, ref = args[0], (args[1] if len(args) > 1 else "HEAD")
    d = f"services/{svc}"
    if not (REPO / d).is_dir():
        print(f"no service '{svc}'", file=sys.stderr)
        return 1
    if git("rev-parse", "--verify", f"{ref}^{{commit}}", check=False).returncode:
        print(f"unknown git ref '{ref}'", file=sys.stderr)
        return 1

    changed = [f for f in git("diff", "--name-only", ref, "--", d).stdout.split() if f]
    old_ex = git("show", f"{ref}:{d}/.env.example", check=False)
    env_path, ex_path = REPO / d / ".env", REPO / d / ".env.example"
    env_changes, kept = [], []
    if old_ex.returncode == 0 and ex_path.is_file() and env_path.is_file():
        old, cur, env = parse_env(old_ex.stdout), parse_env(ex_path.read_text()), parse_env(env_path.read_text())
        for k, v in old.items():
            if k in cur and cur[k] != v and k in env:
                (env_changes if env[k] == cur[k] else kept).append((k, env[k], v))

    if not changed and not env_changes:
        print(f"{svc}: configuration already matches {ref}, nothing to roll back")
        return 0
    for f in changed:
        print(f"  file  {f}  <- {ref}")
    for k, now, then in env_changes:
        print(f"  .env  {k}: {now} -> {then}")
    for k, now, then in kept:
        print(f"  .env  {k}: kept {now} (changed by hand; {ref} example has {then})")
    if not apply:
        print("(dry run: add --apply to change it)")
        return 0

    if changed:
        git("restore", f"--source={ref}", "--worktree", "--", *changed)
    if env_changes:
        text = env_path.read_text()
        for k, _now, then in env_changes:
            text = re.sub(rf"^{re.escape(k)}=.*$", lambda _m, k=k, then=then: f"{k}={then}", text, count=1, flags=re.M)
        env_path.write_text(text)
    print(f"{svc}: configuration rolled back to {ref}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
