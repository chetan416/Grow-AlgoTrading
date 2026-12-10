"""Write shared contract files to shared/contracts/ (run after changing a contract model).

Usage:
    uv run python tools/export_contracts.py
"""

from __future__ import annotations

from pathlib import Path

from growalgo.observability.contracts import build_contract_files

OUT_DIR = Path(__file__).resolve().parent.parent / "shared" / "contracts"


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    for name, content in build_contract_files().items():
        (OUT_DIR / name).write_text(content, encoding="utf-8")
        print(f"wrote {OUT_DIR / name}")


if __name__ == "__main__":
    main()
