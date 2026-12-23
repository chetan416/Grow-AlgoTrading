"""Smoke test: start the real Control Center process and probe it over HTTP.

Uses a throwaway control.db and the built frontend/dist. Checks that the UI is
served under the CSP, the API answers, and an unauthenticated write is refused.
Exit code 1 on any failure.

    uv run python tools/smoke_p3.py
"""

from __future__ import annotations

import json
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _get(url: str) -> tuple[int, dict[str, str], bytes]:
    with urllib.request.urlopen(url, timeout=5) as r:  # noqa: S310 - fixed http://127.0.0.1 URL
        return r.status, dict(r.headers), r.read()


def _post_status(url: str, body: dict[str, str]) -> int:
    req = urllib.request.Request(  # noqa: S310 - fixed http://127.0.0.1 URL
        url,
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=5) as r:  # noqa: S310
            return int(r.status)
    except urllib.error.HTTPError as e:
        return int(e.code)


def main() -> int:
    if not (ROOT / "frontend" / "dist" / "index.html").is_file():
        print("smoke: frontend/dist missing; run `make ui` first", file=sys.stderr)
        return 1
    port = _free_port()
    base = f"http://127.0.0.1:{port}"
    with tempfile.TemporaryDirectory() as tmp:
        proc = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "growalgo.controlcenter",
                "--port",
                str(port),
                "--db",
                f"{tmp}/control.db",
            ],
            cwd=ROOT,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
        )
        failures: list[str] = []
        p1 = subprocess.run(
            [sys.executable, "-m", "growalgo.marketdata", "--once", "--data-dir", tmp],
            cwd=ROOT,
            capture_output=True,
            timeout=60,
            check=False,
        )
        if p1.returncode != 0:
            failures.append(f"P1 --once exited {p1.returncode}")
        try:
            for _ in range(50):
                try:
                    _get(f"{base}/api/v1/session")
                    break
                except OSError:
                    time.sleep(0.2)
            else:
                failures.append("P3 did not start within 10 s")
                return _report(failures, proc)

            status, headers, body = _get(f"{base}/")
            if status != 200 or b'<div id="root">' not in body:
                failures.append("index.html not served")
            if "script-src 'self'" not in headers.get("content-security-policy", ""):
                failures.append("CSP header missing")
            _, _, body = _get(f"{base}/api/v1/system/status")
            data = json.loads(body)["data"]
            if data["live_activation_from_ui"] is not False:
                failures.append("live_activation_from_ui must be false")
            code = _post_status(
                f"{base}/api/v1/commands/lockout",
                {"command": "LOCKOUT_NEW_ENTRIES", "reason": "smoke"},
            )
            if code != 403:
                failures.append(f"write without session token returned {code}, expected 403")
            _, _, body = _get(f"{base}/api/v1/marketdata/status")
            if json.loads(body)["data"]["available"] is not True:
                failures.append("P3 does not see P1's market.db")
        finally:
            proc.terminate()
            proc.wait(timeout=10)
        return _report(failures, proc)


def _report(failures: list[str], proc: subprocess.Popen[bytes]) -> int:
    for f in failures:
        print(f"smoke: FAIL {f}", file=sys.stderr)
    if failures and proc.stderr is not None:
        proc.terminate()
        print(proc.stderr.read().decode(errors="replace")[-2000:], file=sys.stderr)
    if not failures:
        print("smoke: P1 starts; P3 serves the UI, sees market.db, refuses unauthenticated write")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
