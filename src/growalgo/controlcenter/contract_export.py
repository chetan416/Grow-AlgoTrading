"""JSON Schemas of the P3 API models, for ``shared/contracts/api/`` (ADR-0009).

The frontend generates TypeScript types and ajv validators from these files.
"""

from __future__ import annotations

import json

from growalgo.controlcenter.schemas import API_MODELS


def build_api_contract_files() -> dict[str, str]:
    """Return ``{"api/<name>.schema.json": content}``."""
    files: dict[str, str] = {}
    for name, model in API_MODELS.items():
        schema = model.model_json_schema(mode="serialization")
        schema["$id"] = f"growalgo/api/{name}.schema.json"
        files[f"api/{name}.schema.json"] = (
            json.dumps(schema, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
        )
    return files
