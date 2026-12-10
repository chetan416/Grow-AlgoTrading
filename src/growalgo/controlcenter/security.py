"""Local web security for P3 (ADR-0009 §3).

A server on 127.0.0.1 is reachable by *any* web page open in the owner's
browser. Defences:

1. **Host allowlist** (``127.0.0.1``/``localhost`` only) defeats DNS rebinding,
   where a hostile domain re-resolves to 127.0.0.1 to read our responses.
2. **Per-run session token** on every POST and on the WebSocket defeats
   cross-site request forgery. Other sites cannot read the token: the
   same-origin policy hides our responses from them and we send no CORS headers.
3. **Origin check** on POST and WebSocket as a second layer.
4. **Strict Content-Security-Policy** and related headers on every response.
"""

from __future__ import annotations

import hmac
import secrets

from growalgo.security.redaction import register_secret

ALLOWED_HOSTS = ("127.0.0.1", "localhost")
TOKEN_HEADER = "X-QuantPilot-Token"  # noqa: S105 - a header name
DEV_UI_PORT = 5173

SECURITY_HEADERS = {
    "Content-Security-Policy": (
        "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
        "connect-src 'self' ws://127.0.0.1:* ws://localhost:*; font-src 'self'; "
        "object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
    ),
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Cross-Origin-Opener-Policy": "same-origin",
    "Cross-Origin-Resource-Policy": "same-origin",
    "Cache-Control": "no-store",
}


def new_session_token() -> str:
    token = secrets.token_urlsafe(32)
    register_secret(token)  # never appears in logs
    return token


def allowed_origins(port: int, *, dev: bool) -> frozenset[str]:
    ports = [port, DEV_UI_PORT] if dev else [port]
    return frozenset(f"http://{h}:{p}" for h in ALLOWED_HOSTS for p in ports)


def token_ok(presented: str | None, expected: str) -> bool:
    return presented is not None and hmac.compare_digest(presented.encode(), expected.encode())


def origin_ok(origin: str | None, allowed: frozenset[str]) -> bool:
    """Absent Origin (curl, tests) is accepted; the token still has to match."""
    return origin is None or origin in allowed
