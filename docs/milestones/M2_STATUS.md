# M2 — Architecture Specification and Project Scaffolding

> **Started:** 2026-12-10 · **Branch:** `feature/trading-engine` · **Status:** In progress
> **Owner approval to start:** 2026-12-10 ("continue your work")

## 1. Objective

Turn the M0 research into a binding architecture: module boundaries, process topology, data flow, contracts, security rules and decision records. Put enforceable guard rails into code (modes, secrets, events, import boundaries, secret scanning) **before** any trading logic exists. Publish the first machine-readable contract for the Control Center track (Gemini).

## 2. Inputs

- M0 documents (`docs/research/`, `docs/architecture/MAC_INFRASTRUCTURE.md`).
- Owner decisions: free Groww tier, daily-bar first strategy, paper before live (M0_STATUS §3.1).
- Owner's parallel-development plan: Claude owns backend/engine/database/contracts; Gemini owns the QuantPilot Control Center frontend (`prompts/quantpilot_control_center_prompt.md`).

## 3. Scope

| Deliverable | Path |
| :--- | :--- |
| System architecture | `docs/architecture/SYSTEM_ARCHITECTURE.md` |
| Data flow | `docs/architecture/DATA_FLOW.md` |
| Contracts (internal + Control Center plan) | `docs/api-contracts/API_CONTRACTS.md` |
| Parallel development protocol | `docs/architecture/PARALLEL_DEVELOPMENT_PROTOCOL.md` |
| Security requirements | `docs/architecture/SECURITY_REQUIREMENTS.md` |
| Development roadmap | `docs/milestones/DEVELOPMENT_ROADMAP.md` |
| Architecture decision records | `docs/decisions/ADR-0001 … ADR-0006` |
| Package scaffold for all modules | `src/growalgo/*` |
| Trading-mode guard (LIVE never default) | `growalgo.config` (T-13) |
| Secret providers + log redaction | `growalgo.security` (T-12) |
| Event envelope + time-ordered IDs | `growalgo.observability` |
| Import-boundary enforcement | `tests/test_architecture.py` (T-14) |
| Exported JSON Schema contracts | `shared/contracts/*.schema.json` + drift test |
| Pre-commit secret scan | `tools/secret_scan.py`, `.githooks/pre-commit` (T-04) |

**Out of scope:** broker calls (M3), market data (M4), storage schema implementation (M5), any strategy or order logic, the frontend (Gemini).

## 4. Failure scenarios addressed

| Scenario | Guard |
| :--- | :--- |
| System starts in LIVE by accident | Default RESEARCH; LIVE requires three independent conditions (ADR-0003) |
| Credentials leak through logs or Git | Redaction filter; secrets never in settings objects as plain `str`; pre-commit scan |
| Strategy code calls the broker directly | Import-boundary test fails the build |
| Frontend and backend drift apart | Contracts generated from Pydantic models; drift test fails if JSON Schema is stale |
| Two agents edit the same files | Ownership map in the parallel development protocol |

## 5. Acceptance criteria

1. All documents listed in §3 exist and are cross-referenced to research IDs.
2. Mode guard tests: default is RESEARCH; LIVE refused unless all three conditions hold.
3. Redaction tests: known secrets and token patterns never appear in log output.
4. Import-boundary test passes and fails when a forbidden import is introduced.
5. Contract drift test passes; schemas regenerate deterministically.
6. Secret scan blocks a staged file containing a credential-like string.
7. ruff, mypy --strict, pytest all green.

## 6. Results

**Status: complete, awaiting owner approval of ADR-0001…0005 (ADR-0006 already Accepted).**

| # | Criterion | Result |
|---|---|---|
| 1 | Documents exist and are cross-referenced | ✅ ADR-0001–0006, `SYSTEM_ARCHITECTURE.md`, `DATA_FLOW.md`, `API_CONTRACTS.md`, `PARALLEL_DEVELOPMENT_PROTOCOL.md`, `SECURITY_REQUIREMENTS.md`, `DEVELOPMENT_ROADMAP.md` |
| 2 | Mode guard | ✅ default RESEARCH; LIVE refused without confirmation phrase **and** compliance record (tests) |
| 3 | Redaction | ✅ bearer, key=value, JWT, long hex, private keys, registered secrets; exception text redacted |
| 4 | Import boundaries | ✅ real codebase passes; 8 violation cases detected, 4 allowed cases pass |
| 5 | Contract drift | ✅ `shared/contracts/` regenerates byte-identical; drift test |
| 6 | Secret scan | ✅ hook blocked a staged credential in a scratch repo (exit 1), passed a clean file (exit 0); full scan of backend files clean |
| 7 | Gates | ✅ `ruff check` clean · `mypy --strict` 40 files clean · `pytest` 114 passed |

**Issues found and fixed during M2**
- Secret scanner flagged `api_key = settings.api_key` → split into quoted-literal and unquoted (no attribute access) rules.
- `all_passed([])` returned True (empty preflight passed) → now fails closed, with a test.
- `ruff format` re-joined a split test JWT into one literal → the fixture is now assembled at runtime.

**Limitations**
- REST/WS endpoints in `API_CONTRACTS.md` are a v0 plan; real schemas arrive with P3 in M11.
- Secret scanning is pattern-based (see `SECURITY_REQUIREMENTS.md` §4).
- Gemini currently shares this working directory; worktree split recommended (`PARALLEL_DEVELOPMENT_PROTOCOL.md` §4).
