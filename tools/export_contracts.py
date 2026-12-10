"""Write shared contract files to shared/contracts/ (run after changing a contract model).

Usage:
    uv run python tools/export_contracts.py
"""

from __future__ import annotations

from pathlib import Path

from growalgo.controlcenter.contract_export import build_api_contract_files
from growalgo.observability.contracts import build_contract_files

OUT_DIR = Path(__file__).resolve().parent.parent / "shared" / "contracts"


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    files = {**build_contract_files(), **build_api_contract_files()}
    for name, content in files.items():
        path = OUT_DIR / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        print(f"wrote {path}")


if __name__ == "__main__":
    main()
