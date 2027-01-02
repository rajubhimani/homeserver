"""Jobs: the commands started from the web page, one at a time, each in its own folder (job.json, log, exit).

The state is on disk and the runner is its own process, so a restarted server picks up a job that is still going. The
runner holds `lock` for as long as it lives: that is what "busy" means, also after a crash.
"""

from __future__ import annotations

import fcntl
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
KEEP = 30
CHUNK = 256 * 1024
ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")


class Busy(Exception):
    """Another job is running."""


def default_folder() -> Path:
    return Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state") / "homeserver-web"


class Jobs:
    def __init__(self, folder: Path, runner: tuple[str, ...] = ("-m", "web.runner")) -> None:
        self.folder = folder
        self.runner = runner
        self._guard = threading.Lock()  # a request that only looks at the lock must not make start() see "busy"
        folder.mkdir(parents=True, exist_ok=True, mode=0o700)

    def _lock(self) -> int | None:
        """The lock's file descriptor, or None while a job holds it."""
        fd = os.open(self.folder / "lock", os.O_RDWR | os.O_CREAT, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            os.close(fd)
            return None
        return fd

    def _ids(self) -> list[str]:
        return sorted((p.name for p in self.folder.iterdir() if p.name.isdigit() and (p / "job.json").is_file()), key=int)

    def start(self, title: str, steps: list[list[str]]) -> dict:
        with self._guard:
            job_id = self._start(title, steps)
        return self.get(job_id)

    def _start(self, title: str, steps: list[list[str]]) -> str:
        fd = self._lock()
        if fd is None:
            raise Busy
        try:
            job_id = str(max(time.time_ns() // 1_000_000, *(int(i) + 1 for i in self._ids()), 0))
            job = self.folder / job_id
            job.mkdir(mode=0o700)
            (job / "job.json").write_text(json.dumps({"title": title, "steps": steps, "started": time.time()}), encoding="utf-8")
            with (job / "log").open("wb") as log:
                # pass_fds: the runner inherits the lock and keeps it until it ends. Its own session: Ctrl+C in the
                # server's terminal doesn't reach it.
                subprocess.Popen([sys.executable, *self.runner, str(job)], cwd=REPO, stdin=subprocess.DEVNULL, stdout=log,
                                 stderr=subprocess.STDOUT, pass_fds=(fd,), start_new_session=True,
                                 env={**os.environ, "PYTHONUNBUFFERED": "1"})
        finally:
            os.close(fd)
        for old in self._ids()[:-KEEP]:
            shutil.rmtree(self.folder / old, ignore_errors=True)
        return job_id

    def _busy(self) -> bool:
        with self._guard:
            fd = self._lock()
            if fd is None:
                return True
            os.close(fd)
            return False

    def _view(self, job_id: str, busy: bool) -> dict:
        folder = self.folder / job_id
        job = json.loads((folder / "job.json").read_text(encoding="utf-8"))
        # Read after `busy`: a job that ended in between has written its exit file by now.
        code = (folder / "exit").read_text(encoding="utf-8") if (folder / "exit").is_file() else ""
        status = ("done" if code == "0" else "failed") if code else "running" if busy and job_id == self._ids()[-1] else "stopped"
        return {"id": job_id, "title": job["title"], "started": job["started"], "status": status}

    def get(self, job_id: str) -> dict:
        """KeyError when there is no such job."""
        if job_id not in self._ids():
            raise KeyError(job_id)
        return self._view(job_id, self._busy())

    def list(self) -> list[dict]:
        busy = self._busy()
        return [self._view(i, busy) for i in reversed(self._ids())]

    def log(self, job_id: str, after: int) -> dict:
        """The log from byte `after`: whole lines only while the job runs, so a character is never cut in half."""
        job = self.get(job_id)
        with (self.folder / job_id / "log").open("rb") as fh:
            fh.seek(after)
            data = fh.read(CHUNK)
        if job["status"] == "running" or len(data) == CHUNK:
            data = data[: data.rfind(b"\n") + 1] or (data if len(data) == CHUNK else b"")
        return {**job, "text": data.decode("utf-8", errors="replace"), "next": after + len(data), "more": len(data) > 0}
