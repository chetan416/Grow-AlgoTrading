"""Scan files for credential-like content. Exit code 1 if anything is found.

Usage:
    uv run python tools/secret_scan.py --staged        # files staged for commit (hook)
    uv run python tools/secret_scan.py PATH [PATH...]  # explicit files

Only file, line and rule are printed; matched values never are.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

from growalgo.security.secret_scan import Finding, scan_text

_MAX_BYTES = 2_000_000


def _staged_files() -> list[str]:
    out = subprocess.run(
        ["git", "diff", "--cached", "--name-only", "--diff-filter=ACMR", "-z"],  # noqa: S607
        capture_output=True,
        check=True,
    ).stdout.decode()
    return [p for p in out.split("\0") if p]


def _staged_content(path: str) -> bytes:
    return subprocess.run(
        ["git", "show", f":{path}"],  # noqa: S607
        capture_output=True,
        check=True,
    ).stdout


def scan_paths(paths: list[str], staged: bool) -> list[Finding]:
    findings: list[Finding] = []
    for path in paths:
        data = _staged_content(path) if staged else Path(path).read_bytes()
        if len(data) > _MAX_BYTES or b"\0" in data[:8192]:
            # Binary or very large: only the filename rule applies.
            findings.extend(scan_text(path, ""))
            continue
        findings.extend(scan_text(path, data.decode("utf-8", errors="replace")))
    return findings


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--staged", action="store_true", help="scan files staged for commit")
    parser.add_argument("paths", nargs="*")
    args = parser.parse_args()
    paths = _staged_files() if args.staged else args.paths
    findings = scan_paths(paths, staged=args.staged)
    for f in findings:
        print(f"secret-scan: {f.path}:{f.line}: {f.rule}", file=sys.stderr)
    if findings:
        print(
            "secret-scan: commit blocked. Remove the credential, or mark a documented "
            "non-secret example with 'secret-scan: allow'.",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
