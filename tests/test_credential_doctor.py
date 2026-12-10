"""The credential doctor reports structure only, never values."""

from __future__ import annotations

import base64
import json
import sys
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))

from growalgo.security.secrets import SecretName
from groww_credential_doctor import describe, shape_of
from store_groww_credential import check, clipboard_hint, normalize

NOW = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)
CLAIM_VALUE = "owner-identifier-should-not-print"


def _fake_jwt(claims: dict[str, object]) -> str:
    def enc(d: dict[str, object]) -> str:
        return base64.urlsafe_b64encode(json.dumps(d).encode()).decode().rstrip("=")

    return ".".join([enc({"alg": "none"}), enc(claims), "sig"])


def test_missing() -> None:
    assert describe("X", shape_of(None), NOW) == ["X: not stored"]


def test_whitespace_and_quotes_flagged() -> None:
    lines = "\n".join(describe("X", shape_of(' "abc def" \n'), NOW))
    assert "leading/trailing" in lines
    assert "inside" in lines
    assert "quotes" in lines


def test_jwt_expiry_without_claim_values() -> None:
    value = _fake_jwt({"exp": int(NOW.timestamp()) - 60, "iat": 1, "sub": CLAIM_VALUE})
    lines = "\n".join(describe("X", shape_of(value), NOW))
    assert "JWT" in lines
    assert "EXPIRED" in lines
    assert "sub" in lines
    assert CLAIM_VALUE not in lines
    assert value not in lines
    assert value[:10] not in lines


def test_store_tool_rejects_short_or_broken_values() -> None:
    tok = SecretName.GROWW_ACCESS_TOKEN
    assert check(tok, "") is not None
    assert check(tok, "elevenchars") is not None
    assert check(tok, "a.b c." + "x" * 200) is not None
    good = "eyJ" + "a" * 150 + "." + "b" * 150 + "." + "c" * 50
    assert check(tok, good) is None
    wrapped = good[:100] + "\n" + good[100:250] + " \n" + good[250:] + "\n"
    assert normalize(tok, wrapped) == good
    assert check(tok, normalize(tok, "Access token: " + good)) is not None
    assert good[:10] not in clipboard_hint(wrapped)
    assert check(SecretName.GROWW_API_SECRET, "short") is not None
