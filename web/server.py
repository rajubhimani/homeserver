"""The web page's server: FastAPI on 127.0.0.1 only.

Whoever can use this page controls Docker, which is as good as root. So: no network access, a new key every start,
sent as a header (not a cookie: those are shared with every other app on 127.0.0.1, whatever its port), and only
requests addressed to this machine by name are answered (a website can point its own name at 127.0.0.1).
"""

from __future__ import annotations

import json
import secrets
import subprocess
import sys
from pathlib import Path
from typing import Annotated, Any

from fastapi import Body, Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware

from web.jobs import ANSI, REPO, Busy, Jobs

STATIC = Path(__file__).resolve().parent / "static"
READ = ("state", "setup_options", "backups")  # questions that change nothing and need no input
ASK = ("start_preview", "setup_preview", "setup_save", "store_check", "store_setup")


def ask(question: str, body: dict[str, Any] | None = None) -> Any:
    """Put a question to web/facts.py in a fresh process (why: see there)."""
    proc = subprocess.run([sys.executable, "-m", "web.facts", question], input=json.dumps(body or {}), cwd=REPO,
                          capture_output=True, text=True)
    if proc.returncode != 0:
        said = ANSI.sub("", proc.stderr or proc.stdout).strip().splitlines()
        raise HTTPException(500, said[-1] if said else "homeserver.py stopped without saying why")
    reply = json.loads(proc.stdout)
    if "problem" in reply:
        raise HTTPException(400, reply["problem"])
    return reply["ok"]


def create_app(key: str, jobs: Jobs) -> FastAPI:
    def check_key(x_key: Annotated[str, Header()] = "") -> None:
        if not secrets.compare_digest(x_key.encode(), key.encode()):
            raise HTTPException(401, "This link is no longer valid. Open the one printed in the terminal.")

    app = FastAPI(title="Homeserver", docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])
    guarded = [Depends(check_key)]

    @app.middleware("http")
    async def headers(request: Request, call_next):
        response = await call_next(request)
        response.headers["Content-Security-Policy"] = ("default-src 'none'; script-src 'self'; style-src 'self'; "
                                                       "connect-src 'self'; img-src 'self' data:; base-uri 'none'; "
                                                       "form-action 'none'; frame-ancestors 'none'")
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Cache-Control"] = "no-store"
        return response

    # Plain functions, not async: FastAPI runs them in threads, so a slow Docker never blocks the page.
    @app.get("/api/ask/{question}", dependencies=guarded)
    def read(question: str) -> Any:
        if question not in READ:
            raise HTTPException(404)
        return ask(question)

    @app.post("/api/ask/{question}", dependencies=guarded)
    def post(question: str, body: Annotated[dict[str, Any], Body()]) -> Any:
        if question not in ASK:
            raise HTTPException(404)
        return ask(question, body)

    @app.get("/api/jobs", dependencies=guarded)
    def job_list() -> list[dict]:
        return jobs.list()

    @app.post("/api/jobs", dependencies=guarded)
    def job_start(body: Annotated[dict[str, Any], Body()]) -> dict:
        todo = ask("command", body)
        try:
            return jobs.start(todo["title"], todo["steps"])
        except Busy:
            raise HTTPException(409, "Something else is still running. Wait until it is done.") from None

    @app.get("/api/jobs/{job_id}/log", dependencies=guarded)
    def job_log(job_id: str, after: int = 0) -> dict:
        try:
            part = jobs.log(job_id, max(after, 0))
        except KeyError:
            raise HTTPException(404, "That job is gone.") from None
        return {**part, "text": ANSI.sub("", part["text"])}

    @app.get("/")
    def page() -> FileResponse:
        return FileResponse(STATIC / "index.html")

    app.mount("/static", StaticFiles(directory=STATIC))
    return app
