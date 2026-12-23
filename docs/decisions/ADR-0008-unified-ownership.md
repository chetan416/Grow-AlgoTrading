# ADR-0008: Unified Backend + Frontend Track

- **Status:** Accepted (2026-12-10, owner instruction)
- **Supersedes:** the ownership split in ADR-0005 (its directory layout still stands) and `docs/architecture/PARALLEL_DEVELOPMENT_PROTOCOL.md`

## Context

From M2 the owner ran two agent tracks: Claude (backend, `feature/trading-engine`) and Gemini (UI/UX, `feature/dashboard-ui` in the `../Grow-AlgoTrading-gemini` worktree). Gemini produced the D1–D2 specifications (`docs/ui-ux/*`, deliverable 16, `GEMINI.md`) but no code. The owner now wants full vertical slices — backend, database, P3 API, React UI and CI checks together — that can be verified in the browser at each milestone.

## Decision

1. Claude owns the whole repository's engineering work: `src/growalgo/`, `frontend/`, `shared/contracts/`, `docs/ui-ux/`, tests, tools and CI. The owner approves every merge to `main` and every milestone.
2. The UI/UX specifications were imported from the Gemini worktree on 2026-12-10 and reconciled with `API_CONTRACTS.md` R1–R10 and the M3 domain types. Where they disagree with `shared/contracts/*` or `API_CONTRACTS.md`, the latter win.
3. `GEMINI.md` became `docs/ui-ux/FRONTEND_STANDARDS.md` (frontend engineering rules, unchanged in substance).
4. Work happens on one branch (`feature/trading-engine`). Backend milestones M4–M15 are paired with frontend phases D5–D15 as in `DEVELOPMENT_ROADMAP.md`.
5. All safety rules are unchanged: no LIVE activation, arbitrary orders or `FLATTEN_ALL` from the UI; P3 and the frontend never import broker code or touch credentials (`tests/test_architecture.py`).
6. CI is local (`make check`) until the owner decides to host the repository (decision C, 2026-12-10).

## Consequences

- One author keeps the contract and its consumers in step: a contract change, the regenerated schemas and the TypeScript that uses them land in the same commit.
- The `../Grow-AlgoTrading-gemini` worktree is no longer used; the owner may remove it.
