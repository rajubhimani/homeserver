"""`make web`: start the page and print its link."""

from __future__ import annotations

import argparse
import secrets

import uvicorn

from web.jobs import Jobs, default_folder
from web.server import create_app


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m web", description="The homeserver's web page, on this computer only.")
    parser.add_argument("--port", type=int, default=8190)
    port = parser.parse_args().port
    key = secrets.token_urlsafe(32)
    # After the #: browsers keep that part to themselves, so the key is in no log.
    print(f"\n  Open this link:  http://127.0.0.1:{port}/#{key}\n")
    print("  It works until you stop this with Ctrl+C. Anyone with the link controls the server: don't share it.\n", flush=True)
    uvicorn.run(create_app(key, Jobs(default_folder())), host="127.0.0.1", port=port, log_level="warning")


if __name__ == "__main__":
    main()
