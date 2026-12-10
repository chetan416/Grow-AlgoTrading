# ADR-0005: Repository Layout and Two-Track Ownership

- **Status:** Accepted (M2, 2026-12-10); ownership split **superseded by ADR-0008** (unified track) — the directory layout still applies
- **Sources:** Owner's QuantPilot parallel-development plan; `PARALLEL_DEVELOPMENT_PROTOCOL.md`

## Context

The owner's plan suggests `backend/` and `frontend/` top-level folders "as a suggestion, not something to create without checking the existing repository". The Python project already lives at the repository root (`pyproject.toml`, `src/growalgo`, `tests/`, `tools/`, `uv.lock`) with tooling configured.

## Decision

Keep the Python backend at the root; add the frontend as a sibling folder. Moving the backend into `backend/` would change every tool path for no functional gain.

```
Grow-AlgoTrading/
  pyproject.toml, uv.lock          # Claude
  src/growalgo/                    # Claude — backend, engine, Control Center API
  tests/, tools/                   # Claude
  shared/contracts/                # Claude generates; Gemini consumes (read-only for Gemini)
  docs/research|architecture|decisions|api-contracts|milestones  # Claude
  docs/ui-ux/                      # Gemini
  frontend/                        # Gemini — React/TypeScript app
  GEMINI.md                        # Gemini / owner
  CLAUDE.md                        # owner
  README.md                        # shared — small edits only, coordinate
  research/gemini/, prompts/       # owner — never edited by agents
```

Branches: `main` (owner-approved integration), `feature/trading-engine` (Claude), `feature/dashboard-ui` (Gemini). Separate Git worktrees are recommended so the agents never share a working directory.
