"""Detect credential-like content in files before they are committed (T-04).

Used by the Git pre-commit hook (``.githooks/pre-commit`` →
``tools/secret_scan.py --staged``). Findings report the file, line number
and rule only — never the matched value.

A line may opt out with the marker ``secret-scan: allow`` (use only for
documented, non-secret examples).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import PurePath

ALLOW_MARKER = "secret-scan: allow"

_KEY_NAMES = (
    r"(api[_-]?key|api[_-]?secret|totp[_-]?secret|access[_-]?token|bot[_-]?token"
    r"|password|client[_-]?secret)"
)

_RULES: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        # Quoted literal: api_key = "XXXXXXXXXXXXXXXX" (secret-scan: allow)
        "credential-assignment",
        re.compile(rf"(?i){_KEY_NAMES}\s*[:=]\s*['\"][A-Za-z0-9/+_.\-]{{16,}}['\"]"),
    ),
    (
        # Unquoted value (env/YAML style). Dots excluded so code like
        # ``api_key = settings.api_key`` is not flagged.
        "credential-assignment",
        re.compile(rf"(?i){_KEY_NAMES}\s*[:=]\s*[A-Za-z0-9/+_\-]{{16,}}(?![A-Za-z0-9/+_.\-])"),
    ),
    ("bearer-token", re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/=-]{20,}")),
    ("private-key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("jwt", re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}")),
)

_FORBIDDEN_NAMES = re.compile(r"(^|/)\.env(\.(?!example$)[^/]+)?$|\.(pem|key|p12)$")


@dataclass(frozen=True, slots=True)
class Finding:
    path: str
    line: int
    rule: str


def forbidden_filename(path: str) -> bool:
    """True for files that must never be committed (``.env``, keys), except ``.env.example``."""
    return bool(_FORBIDDEN_NAMES.search(PurePath(path).as_posix()))


def scan_text(path: str, text: str) -> list[Finding]:
    """Return findings for ``text`` (content of ``path``)."""
    findings: list[Finding] = []
    if forbidden_filename(path):
        findings.append(Finding(path, 0, "forbidden-file"))
    for number, line in enumerate(text.splitlines(), start=1):
        if ALLOW_MARKER in line:
            continue
        for rule, pattern in _RULES:
            if pattern.search(line):
                findings.append(Finding(path, number, rule))
    return findings
