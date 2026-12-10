# ADR-0009: Control Center (P3) service and local security

- **Status:** Proposed (2026-12-10). Becomes Accepted when the owner approves M3.5.
- **Related:** ADR-0001 (three processes), ADR-0002 (persistence and events), ADR-0003 (modes; no LIVE from the UI), ADR-0008 (unified ownership), `docs/api-contracts/API_CONTRACTS.md` §4–§7

## Context

P3 is the monitoring process: dashboard, alerts, operator commands. It must:

- keep working, or fail harmlessly, whatever P1/P2 are doing (ADR-0001);
- never place orders, activate LIVE or read credentials (R7, R8, ADR-0003);
- fit in ≤ 250 MB RSS on the 16 GB MacBook Air;
- be usable now, before P1/P2 exist, without showing invented numbers.

A web UI on `localhost` is not automatically private. Any website open in the same browser can send requests to `http://127.0.0.1:8000`, and a DNS-rebinding page can even read the answers. A dashboard that records "stop trading" commands needs protection against that.

## Decision

1. **Stack:** FastAPI + Uvicorn in one process, which also serves the built React app from `frontend/dist`. One run command (`make run`), one port. No Node in production.
2. **Bind to `127.0.0.1` only.** No LAN access in Release 1.
3. **Host allowlist** (`127.0.0.1`, `localhost`). This defeats DNS rebinding, because a rebinding attack arrives with the attacker's hostname in `Host`.
4. **Per-run session token.** P3 makes a random token at start. `GET /api/v1/session` returns it. Every POST must send it in `X-QuantPilot-Token`, and the WebSocket in `?token=`. Other websites can *send* requests to localhost but cannot *read* the response (same-origin policy), so they can never obtain the token. With no CORS headers, a cross-site request carrying the custom header is blocked before it is sent. The token is held in memory only and redacted from logs. Access logs are off, because the WebSocket URL contains the token.
5. **Origin check** on writes and on the WebSocket, as a second layer.
6. **Strict CSP:** `script-src 'self'`, no inline scripts, no `eval`. ajv validators are therefore precompiled at build time instead of compiled in the browser. Also `frame-ancestors 'none'`, `nosniff`, `no-referrer`, `Cache-Control: no-store`.
7. **`control.db`** (SQLite WAL, file mode 0600). P3 is its only writer.
   - `events` and `commands` are append-only, enforced by triggers.
   - `stream_log` assigns a persistent `stream_seq` for the WebSocket.
   - A command writes its event and its row in one transaction.
8. **Commands are recorded, not executed.** P3 has four command routes (lockout, cancel-pending, resume, mode-paper) and pause/resume for `pausable` services. It records them and P2 decides (from M10). There is no route for LIVE, orders, flatten-all or credentials, and tests assert that.
9. **Honest unknowns.** Until P1/P2 report, P3 shows `UNKNOWN` / `NOT_RUNNING` / `configured: null` rather than guessing. The only sample data is the explicitly requested demo dataset, which is labelled at every layer (`meta.is_mock`, `[DEMO]` summaries, payload flag, UI banner), never stored, and never streamed.
10. **Contracts:** response models are exported as JSON Schema to `shared/contracts/api/`. The UI generates its types and validators from them on every build, so drift fails `make check`.

## Alternatives considered

| Option | Why not |
|---|---|
| Streamlit (the CLAUDE.md starting suggestion) | Cannot meet the UI/UX specification (virtualised tables, trace views, keyboard flows). Each session reruns Python scripts, which costs more memory than a static SPA. |
| Token in a 0600 file read by the UI | A browser cannot read local files. It would need a manual copy-paste each run, and adds nothing over same-origin protection. |
| No auth on localhost | Leaves cross-site request forgery open: any page could record a "resume" command. |
| Separate Node server for the UI | An extra process and runtime for no benefit; Vite is used only in development. |

## Consequences

- Opening the UI requires the page served by P3 itself. A different origin, including the Vite dev server unless P3 runs with `--dev`, cannot write.
- The bundle is about 650 kB (about 156 kB gzipped), mostly precompiled validators. That is acceptable locally; it can be reduced later by validating only the fields the UI reads.
- When P2 is built it must read the `commands` table, apply or refuse each command, and emit its own `OPERATOR_COMMAND` event with the same `trace_id`.

## How to verify

- `uv run pytest tests/test_controlcenter.py` covers:
  - a foreign Host is refused (400);
  - a write without the token, or from a foreign Origin, is refused (403) and nothing is recorded;
  - LIVE and flatten-all routes do not exist;
  - security headers are present;
  - append-only triggers hold;
  - the WebSocket refuses bad tokens.
- `uv run python tools/smoke_p3.py` runs the real process and checks the CSP, the API and a refused unauthenticated write.
