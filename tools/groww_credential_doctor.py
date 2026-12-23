"""Diagnose Groww 401s without revealing credentials. Run by the owner only.

Prints the *shape* of each Keychain entry (present, length, stray whitespace,
JWT structure, expiry time) and never a value, a prefix, or a JWT claim value
other than its timestamps. Nothing is sent anywhere unless ``--probe`` is given.

    uv run python tools/groww_credential_doctor.py           # offline checks
    uv run python tools/groww_credential_doctor.py --probe   # + one token request

``--probe`` makes one approval-flow token request (the same call as
``groww_readonly_check.py --auth approval``) and prints only: HTTP status,
Groww's error code/message (redacted), the response's JSON field names, and the
clock difference between this Mac and Groww's server.
"""

from __future__ import annotations

import argparse
import base64
import json
import sys
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime

import httpx
import keyring

from growalgo.broker.groww.auth import TOKEN_PATH, approval_checksum
from growalgo.broker.groww.http import base_headers, encode_json
from growalgo.security.redaction import redact, register_secret
from growalgo.security.secrets import KEYCHAIN_SERVICE, SecretName

BASE_URL = "https://api.groww.in"
NAMES = (SecretName.GROWW_ACCESS_TOKEN, SecretName.GROWW_API_KEY, SecretName.GROWW_API_SECRET)
JWT_PARTS = 3


@dataclass(frozen=True)
class Shape:
    present: bool
    length: int = 0
    outer_whitespace: bool = False
    inner_whitespace: bool = False
    quoted: bool = False
    jwt: bool = False
    claim_names: tuple[str, ...] = ()
    issued_at: datetime | None = None
    expires_at: datetime | None = None


def _b64url_json(part: str) -> dict[str, object] | None:
    try:
        raw = base64.urlsafe_b64decode(part + "=" * (-len(part) % 4))
        data = json.loads(raw)
    except (ValueError, UnicodeDecodeError):
        return None
    return data if isinstance(data, dict) else None


def _ts(v: object) -> datetime | None:
    return datetime.fromtimestamp(v, UTC) if isinstance(v, int | float) else None


def shape_of(value: str | None) -> Shape:
    """Structure only. Claim *names* and timestamps are reported; other claim values never."""
    if not value:
        return Shape(present=False)
    stripped = value.strip()
    parts = stripped.split(".")
    claims = _b64url_json(parts[1]) if len(parts) == JWT_PARTS else None
    return Shape(
        present=True,
        length=len(value),
        outer_whitespace=stripped != value,
        inner_whitespace=any(c.isspace() for c in stripped),
        quoted=len(stripped) >= 2 and stripped[0] == stripped[-1] and stripped[0] in "\"'",
        jwt=claims is not None,
        claim_names=tuple(sorted(claims)) if claims else (),
        issued_at=_ts(claims.get("iat")) if claims else None,
        expires_at=_ts(claims.get("exp")) if claims else None,
    )


def describe(name: str, s: Shape, now: datetime) -> list[str]:
    if not s.present:
        return [f"{name}: not stored"]
    lines = [f"{name}: stored, {s.length} chars, {'JWT' if s.jwt else 'not a JWT'}"]
    if s.outer_whitespace:
        lines.append("  PROBLEM: leading/trailing space or newline (re-store it without them)")
    if s.inner_whitespace:
        lines.append("  PROBLEM: contains a space or line break inside (copied across lines?)")
    if s.quoted:
        lines.append("  PROBLEM: wrapped in quotes (store the value without quotes)")
    if s.claim_names:
        lines.append(f"  claim names: {', '.join(s.claim_names)}")
    if s.issued_at:
        lines.append(f"  issued:  {s.issued_at:%Y-%m-%d %H:%M} UTC")
    if s.expires_at:
        state = "EXPIRED" if s.expires_at <= now else "valid until"
        lines.append(f"  expires: {s.expires_at:%Y-%m-%d %H:%M} UTC ({state})")
    return lines


def probe(api_key: str, secret: str) -> list[str]:
    ts = int(time.time())
    body = {"key_type": "approval", "checksum": approval_checksum(secret, str(ts)), "timestamp": ts}
    with httpx.Client(base_url=BASE_URL, timeout=15) as client:
        r = client.post(TOKEN_PATH, content=encode_json(body), headers=base_headers(api_key))
    out = [f"probe: POST {TOKEN_PATH} -> HTTP {r.status_code}"]
    if "date" in r.headers:
        skew = (datetime.now(UTC) - parsedate_to_datetime(r.headers["date"])).total_seconds()
        out.append(f"  clock difference vs Groww: {skew:+.0f} s")
    try:
        data = r.json()
    except ValueError:
        out.append(f"  body: not JSON ({len(r.content)} bytes)")
        return out
    if isinstance(data, dict):
        out.append(f"  response fields: {', '.join(sorted(data))}")
        err = data.get("error")
        if isinstance(err, dict):
            out.append(redact(f"  groww error: {err.get('code')} {err.get('message')}"))
    if r.is_success:
        out.append("  token request succeeded (token not printed)")
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--probe", action="store_true", help="make one approval-flow token request")
    args = parser.parse_args()

    now = datetime.now(UTC)
    values: dict[SecretName, str | None] = {}
    for n in NAMES:
        v = keyring.get_password(KEYCHAIN_SERVICE, n.value)
        if v:
            register_secret(v)
        values[n] = v
        print("\n".join(describe(n.value, shape_of(v), now)))

    tok, key = values[SecretName.GROWW_ACCESS_TOKEN], values[SecretName.GROWW_API_KEY]
    if tok and key and tok.strip() == key.strip():
        print("PROBLEM: GROWW_ACCESS_TOKEN and GROWW_API_KEY are the same value")
    sec = values[SecretName.GROWW_API_SECRET]
    if key and sec and key.strip() == sec.strip():
        print("PROBLEM: GROWW_API_KEY and GROWW_API_SECRET are the same value")

    if args.probe:
        if not (key and sec):
            print("probe skipped: GROWW_API_KEY and GROWW_API_SECRET are both needed")
            return 1
        try:
            print("\n".join(probe(key.strip(), sec.strip())))
        except httpx.HTTPError as exc:
            print(f"probe: network error ({type(exc).__name__})")
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
