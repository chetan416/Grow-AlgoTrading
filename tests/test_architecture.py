"""Enforce the dependency rules in SYSTEM_ARCHITECTURE.md §3 and ADR-0004.

The checker parses every module under src/growalgo with ``ast`` (no imports
are executed) and fails if a module imports something its layer forbids.
"""

from __future__ import annotations

import ast
from collections.abc import Iterable
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parent.parent / "src"

FOUNDATION = ("domain", "observability", "config", "security", "system")
DOMAIN_LOGIC = (
    "features",
    "strategies",
    "signals",
    "portfolio",
    "risk",
    "backtest",
    "analytics",
    "validation",
)
ADAPTERS = (
    "broker",
    "storage",
    "marketdata",
    "universe",
    "paper",
    "execution",
    "reconciliation",
    "monitoring",
)
NETWORK_AND_CREDENTIAL_LIBS = ("httpx", "requests", "growwapi", "keyring", "socket", "urllib")

# (importer prefix, forbidden import prefixes, reason)
RULES: tuple[tuple[str, tuple[str, ...], str], ...] = (
    *(
        (
            f"growalgo.{m}",
            tuple(f"growalgo.{x}" for x in (*DOMAIN_LOGIC, *ADAPTERS, "controlcenter")),
            "foundation layer must not depend on higher layers",
        )
        for m in FOUNDATION
    ),
    *(
        (
            f"growalgo.{m}",
            (
                *(f"growalgo.{x}" for x in (*ADAPTERS, "controlcenter")),
                "growalgo.security.secrets",
                *NETWORK_AND_CREDENTIAL_LIBS,
            ),
            "domain logic must be deterministic: no adapters, network or credentials",
        )
        for m in DOMAIN_LOGIC
    ),
    ("growalgo.risk", ("growalgo.strategies",), "risk must be independent of strategy logic"),
    (
        "growalgo.controlcenter",
        (
            "growalgo.execution",
            "growalgo.broker",
            "growalgo.paper",
            "growalgo.reconciliation",
            "growalgo.security.secrets",
            "growwapi",
            "keyring",
        ),
        "the Control Center API can neither trade nor read credentials",
    ),
    (
        # M10 acceptance 7: no code path from paper to the Groww order endpoint.
        "growalgo.paper",
        (
            "growalgo.broker.groww",
            "growalgo.security.secrets",
            *NETWORK_AND_CREDENTIAL_LIBS,
        ),
        "paper trading has no path to Groww or credentials (M10 acceptance 7)",
    ),
)

# Only these packages may import growwapi / call Groww, or load secrets.
GROWWAPI_ALLOWED = ("growalgo.broker.groww",)
SECRETS_ALLOWED = ("growalgo.broker", "growalgo.security")


def _matches(name: str, prefix: str) -> bool:
    return name == prefix or name.startswith(prefix + ".")


def imports_of(module: str, source: str, is_package: bool = False) -> set[str]:
    """Absolute names imported by ``source`` (relative imports resolved)."""
    tree = ast.parse(source)
    found: set[str] = set()
    package_parts = module.split(".") if is_package else module.split(".")[:-1]
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                base = package_parts[: len(package_parts) - node.level + 1]
                prefix = ".".join(base + ([node.module] if node.module else []))
            else:
                prefix = node.module or ""
            found.add(prefix)
            found.update(f"{prefix}.{alias.name}" for alias in node.names)
    return found


def violations(modules: dict[str, tuple[str, bool]]) -> list[str]:
    """Check ``{module_name: (source, is_package)}`` against all rules."""
    problems: list[str] = []
    for module, (source, is_package) in modules.items():
        imported = imports_of(module, source, is_package)
        for importer, forbidden, reason in RULES:
            if not _matches(module, importer):
                continue
            for name in imported:
                if any(_matches(name, f) for f in forbidden):
                    problems.append(f"{module} imports {name}: {reason}")
        for name in imported:
            if _matches(name, "growwapi") and not any(
                _matches(module, a) for a in GROWWAPI_ALLOWED
            ):
                problems.append(f"{module} imports {name}: only broker.groww may use growwapi")
            if _matches(name, "growalgo.security.secrets") and not any(
                _matches(module, a) for a in SECRETS_ALLOWED
            ):
                problems.append(f"{module} imports {name}: secrets restricted to broker/security")
    return sorted(set(problems))


def _iter_package_modules(root: Path) -> Iterable[tuple[str, str, bool]]:
    for path in sorted(root.rglob("*.py")):
        rel = path.relative_to(root.parent).with_suffix("")
        parts = list(rel.parts)
        is_package = parts[-1] == "__init__"
        if is_package:
            parts = parts[:-1]
        yield ".".join(parts), path.read_text(encoding="utf-8"), is_package


def test_codebase_respects_dependency_rules() -> None:
    modules = {name: (src, pkg) for name, src, pkg in _iter_package_modules(SRC / "growalgo")}
    assert modules, "no modules found — wrong path?"
    assert violations(modules) == []


@pytest.mark.parametrize(
    ("module", "source", "expected_fragment"),
    [
        ("growalgo.strategies.trend", "import httpx\n", "no adapters, network or credentials"),
        (
            "growalgo.strategies.trend",
            "from growalgo.broker.groww import client\n",
            "no adapters, network or credentials",
        ),
        ("growalgo.risk.engine", "from growalgo.strategies import base\n", "independent"),
        (
            "growalgo.controlcenter.api",
            "from growalgo.execution import router\n",
            "neither trade nor read credentials",
        ),
        ("growalgo.marketdata.feed", "import growwapi\n", "only broker.groww may use growwapi"),
        (
            "growalgo.storage.db",
            "from growalgo.security.secrets import KeychainSecretProvider\n",
            "secrets restricted",
        ),
        ("growalgo.observability.x", "from growalgo.risk import engine\n", "foundation layer"),
        ("growalgo.features.atr", "from ..broker import port\n", "no adapters"),
        ("growalgo.paper.jobs", "from growalgo.broker.groww import orders\n", "no path to Groww"),
        ("growalgo.paper.broker", "import httpx\n", "no path to Groww"),
    ],
)
def test_checker_detects_violations(module: str, source: str, expected_fragment: str) -> None:
    found = violations({module: (source, False)})
    assert any(expected_fragment in v for v in found), found


@pytest.mark.parametrize(
    ("module", "source"),
    [
        ("growalgo.broker.groww.client", "import growwapi\n"),
        ("growalgo.broker.groww.auth", "from growalgo.security.secrets import SecretName\n"),
        ("growalgo.strategies.trend", "import numpy as np\nfrom growalgo.features import atr\n"),
        ("growalgo.risk.engine", "from growalgo.portfolio import intents\n"),
        ("growalgo.paper.broker", "from growalgo.broker.ports import BrokerPort\n"),
    ],
)
def test_checker_allows_permitted_imports(module: str, source: str) -> None:
    assert violations({module: (source, False)}) == []
