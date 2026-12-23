# Parallel Development Protocol — Claude (backend) + Gemini (frontend)

> **Status:** **Superseded 2026-12-10 by ADR-0008** (unified backend + frontend track). Kept for history.
> Previously: Active from M2 · **Decided by:** project owner · **Records:** ADR-0005, `GEMINI.md`, `prompts/parallel_track_prompts.md`

## 1. Roles

| Track | Agent | Branch | Owns |
|---|---|---|---|
| Backend, trading engine, data, contracts | Claude Code | `feature/trading-engine` | `src/growalgo/`, `tests/`, `tools/`, `pyproject.toml`, `uv.lock`, `shared/contracts/`, `.githooks/`, `docs/{research,architecture,decisions,api-contracts,milestones}/` |
| UI/UX and QuantPilot Control Center frontend | Gemini (Antigravity) | `feature/dashboard-ui` | `frontend/`, `docs/ui-ux/`, `GEMINI.md` |
| Integration and approval | Owner | `main` | `CLAUDE.md`, `research/gemini/`, `prompts/`, `deliverables/`, `README.md` (shared — coordinated edits only), all merges |

Neither agent edits the other's files. A needed change is requested in writing (§3).

## 2. Hard rules (both tracks)

1. The frontend talks only to P3 (`127.0.0.1`). It never contacts Groww, never imports a broker SDK, never sees credentials.
2. No UI path to LIVE mode, arbitrary orders, raising risk limits, or (Release 1) flattening positions.
3. The frontend never invents endpoints, fields or event types. Truth = `shared/contracts/*` + `docs/api-contracts/API_CONTRACTS.md`.
4. Mock data only behind `VITE_DATA_SOURCE=mock`, visibly labelled, schema-validated. No fabricated prices or P&L presented as real.
5. Engine safety never depends on the UI: P1/P2 run correctly with P3 or the browser dead.
6. The owner approves every merge to `main`. Agents never merge.

## 3. Contract change process

See `API_CONTRACTS.md` §8. In short: Gemini requests → owner approves → Claude implements and regenerates → Gemini regenerates types.

## 4. Working directories — action needed

**Observed (M2):** both agents currently write into the same directory (`Grow-AlgoTrading/`), on Claude's branch `feature/trading-engine`. Gemini's files (`docs/ui-ux/`, `deliverables/16_…`, `GEMINI.md`, `prompts/parallel_track_prompts.md`, README edits) appear as uncommitted changes in Claude's working tree. Claude does **not** commit them; they stay untracked here.

**Recommended (owner runs once, after the M2 commit):**

```bash
cd ~/engineer_portfolio/Grow-AlgoTrading
git worktree add ../Grow-AlgoTrading-gemini -b feature/dashboard-ui main
# Move Gemini's uncommitted files into the new worktree, commit them there on feature/dashboard-ui:
#   docs/ui-ux/  deliverables/16_quantpilot_control_center_architecture.md  GEMINI.md
#   prompts/parallel_track_prompts.md  README.md changes
```

Then point Antigravity at `../Grow-AlgoTrading-gemini`. Note `prompts/parallel_track_prompts.md` Step 0 suggests `git checkout -b main`; `main` already exists (baseline commit `5d4f86a`), so use the `worktree add` line above instead.

## 5. Integration

- Gemini reads `shared/contracts/` from `main`. Claude's contract changes reach Gemini when the owner merges `feature/trading-engine` → `main` and Gemini rebases.
- Integration milestone: backend M11 (P3 FastAPI) meets frontend D-phases; P3 serves the built `frontend/dist/`.

## 6. Requests for Gemini to align `DASHBOARD_API_CONTRACTS.md`

Recorded in `API_CONTRACTS.md` §3 (R1–R10): ULID not UUID; UTC `occurred_at`; per-source `sequence` + `stream_seq`; descriptive service IDs; remove UI LIVE activation and LIVE promotion; credential status as booleans; flatten tier disabled; `execution-manager` not pausable; settings read-only until M11.
