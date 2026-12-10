"""Run P3: ``uv run quantpilot`` (or ``python -m growalgo.controlcenter``).

Binds to 127.0.0.1 only. Access logs are off because WebSocket URLs carry the
session token in their query string.
"""

from __future__ import annotations

import argparse
import logging
from pathlib import Path

import uvicorn

from growalgo.config.settings import Settings
from growalgo.controlcenter.app import P3Config, create_app
from growalgo.security.redaction import RedactingFilter

HOST = "127.0.0.1"


def main() -> None:
    settings = Settings()
    parser = argparse.ArgumentParser(description="QuantPilot Control Center (P3)")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--dist", type=Path, default=Path("frontend/dist"))
    parser.add_argument("--db", type=Path, default=settings.data_dir / "control.db")
    parser.add_argument("--dev", action="store_true", help="also accept the Vite dev origin :5173")
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    for handler in logging.getLogger().handlers:
        handler.addFilter(RedactingFilter())

    app = create_app(
        P3Config(
            settings=settings, db_path=args.db, dist_dir=args.dist, port=args.port, dev=args.dev
        )
    )
    print(f"QuantPilot Control Center: http://{HOST}:{args.port}  (mode {settings.mode.value})")  # noqa: T201
    uvicorn.run(
        app, host=HOST, port=args.port, access_log=False, log_level="info", ws="websockets-sansio"
    )


if __name__ == "__main__":
    main()
