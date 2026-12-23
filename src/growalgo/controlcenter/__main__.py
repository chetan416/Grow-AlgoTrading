"""Run P3: ``uv run quantpilot`` (or ``python -m growalgo.controlcenter``).

Binds to 127.0.0.1 only. Access logs are off because WebSocket URLs carry the
session token in their query string. Uvicorn is started with ``log_config=None``
so its own messages (e.g. rejected WebSocket connections, which include the URL)
go through our redacting root handler instead of uvicorn's unfiltered handlers.
"""

from __future__ import annotations

import argparse
import logging
from pathlib import Path
from typing import TextIO

import uvicorn

from growalgo.config.settings import Settings
from growalgo.controlcenter.app import P3Config, create_app
from growalgo.security.redaction import RedactingFilter

HOST = "127.0.0.1"


def configure_logging(stream: TextIO | None = None) -> None:
    """Root handler with redaction; every logger (uvicorn's included) propagates here."""
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        stream=stream,
        force=True,
    )
    for handler in logging.getLogger().handlers:
        handler.addFilter(RedactingFilter())
    for name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        lg = logging.getLogger(name)
        lg.handlers.clear()
        lg.propagate = True


def main() -> None:
    settings = Settings()
    parser = argparse.ArgumentParser(description="QuantPilot Control Center (P3)")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--dist", type=Path, default=Path("frontend/dist"))
    parser.add_argument("--db", type=Path, default=settings.data_dir / "control.db")
    parser.add_argument("--dev", action="store_true", help="also accept the Vite dev origin :5173")
    args = parser.parse_args()

    configure_logging()

    app = create_app(
        P3Config(
            settings=settings, db_path=args.db, dist_dir=args.dist, port=args.port, dev=args.dev
        )
    )
    print(f"QuantPilot Control Center: http://{HOST}:{args.port}  (mode {settings.mode.value})")  # noqa: T201
    uvicorn.run(
        app,
        host=HOST,
        port=args.port,
        access_log=False,
        log_level="info",
        log_config=None,  # keep our redacting handler (see module docstring)
        ws="websockets-sansio",
    )


if __name__ == "__main__":
    main()
