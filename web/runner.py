"""Runs one job's homeserver.py commands in order, on its own: closing the page or stopping the server must never cut
a restore in half. Started by web/jobs.py as `python -m web.runner <job folder>`; its output goes to the job's log.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

HOMESERVER = Path(__file__).resolve().parents[1] / "homeserver.py"


def main(folder: Path) -> int:
    steps = json.loads((folder / "job.json").read_text(encoding="utf-8"))["steps"]
    code = 1
    try:
        for step in steps:
            code = subprocess.run([sys.executable, str(HOMESERVER), *step], stdin=subprocess.DEVNULL).returncode
            if code:
                break
    finally:
        (folder / "exit").write_text(str(code), encoding="utf-8")
    return code


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1])))
