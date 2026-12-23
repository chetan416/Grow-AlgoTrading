# ADR-0003: Trading Modes, LIVE Activation Guard and Secret Handling

- **Status:** Accepted (M2, 2026-12-10; owner approval 2026-12-10)
- **Sources:** CLAUDE.md §9, §11; G09 #15; G15 §2.15; contradiction C-14

## Decision — modes

- Modes: `RESEARCH` (default), `PAPER`, `LIVE`.
- **LIVE is permitted only when all three hold** (checked at P2 startup and before every order):
  1. Configuration explicitly sets `mode = LIVE`.
  2. The operator supplies the exact confirmation phrase via `GROWALGO_LIVE_CONFIRMATION` for that run.
  3. A compliance record file exists and every required item is `true` (tech-savvy undertaking, static IP registered, Groww written answers archived, M13 sign-off, strategy validation passed).
- Any failed condition → the process **refuses to start**; it never silently downgrades LIVE to PAPER.
- The frontend can request a switch *to* PAPER or a lockout, never *to* LIVE.

## Decision — secrets

- Secrets are read through a `SecretProvider` interface:
  - `KeychainSecretProvider` (default on macOS; login Keychain via `keyring`).
  - `EnvSecretProvider` (for a future Linux VPS with a `chmod 600` systemd environment file).
- Secret values are wrapped in `pydantic.SecretStr` and never stored on settings objects as plain strings.
- A logging filter redacts registered secret values and generic token patterns (Bearer tokens, long hex/base64 strings).
- Only P2 (and the M3 auth helper) may load broker secrets. P1 loads data-API credentials only when the paid plan is active. **P3 and the frontend never load secrets.**
- `.env` files may hold **non-secret** settings. Storing broker secrets in `.env` on the Mac is discouraged; the existing `.env` must be migrated to the Keychain (owner action).
- Credentials are never typed into chat, prompts, or AI tooling.
