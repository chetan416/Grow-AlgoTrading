# Security Requirements

> **Owner:** Claude · **Status:** M2 baseline · **Sources:** CLAUDE.md §11, ADR-0003, ADR-0004, research G09 #15, G15 §2.15

## 1. Assets

Groww API key/secret, TOTP seed, daily access token, alert-bot token, account identifiers, order/trade history, databases and backups.

## 2. Requirements and where each is enforced

| ID | Requirement | Enforcement | Status |
|---|---|---|---|
| SEC-01 | Secrets live in macOS Keychain (service `growalgo`); env vars only as an explicit fallback | `security/secrets.py` `KeychainSecretProvider` / `EnvSecretProvider` | **Done (M2)** |
| SEC-02 | Settings never auto-load `.env` | `Settings(env_file=None)`; test `test_settings_do_not_read_dotenv` | **Done (M2)** |
| SEC-03 | Every secret read is registered with the log redactor | `secrets.py` → `redaction.register_secret` | **Done (M2)** |
| SEC-04 | Logs and error messages are redacted (bearer, key=value, JWT, long hex, private keys, registered values) | `RedactingFilter`; tests | **Done (M2)** |
| SEC-05 | No credentials in Git | `.gitignore`; `.githooks/pre-commit` → `tools/secret_scan.py --staged` (blocks `.env*`, keys, token patterns) | **Done (M2)** — enable with `git config core.hooksPath .githooks` (set in this repo) |
| SEC-06 | Only `growalgo.broker.groww` may import the Groww SDK; only `broker` and `security` may touch secrets | `tests/test_architecture.py` (AST import rules) | **Done (M2)** |
| SEC-07 | P3/frontend never load or display secrets; credential status is boolean | ADR-0003, `API_CONTRACTS.md` R7 | Design (M11) |
| SEC-08 | P3 binds to `127.0.0.1` only | `API_CONTRACTS.md` §4 | Design (M11) |
| SEC-09 | LIVE requires config + confirmation phrase in env + signed compliance record; UI cannot activate | `config/settings.py` `assert_mode_permitted`; tests | **Done (M2)** |
| SEC-10 | Data files and backups 0600, under ignored `data/`; FileVault on | `.gitignore`; storage layer (M5) | Partly (FileVault verified M0) |
| SEC-11 | AI tooling has no keys and no execution path | Process rule; secret scan; `research-assistant` is OFFLINE in registry | Ongoing |
| SEC-12 | Tokens refreshed within Groww's rate limits; expiry at 06:00 IST handled; never logged | `broker/groww/auth.py` `TokenManager`; tokens registered with the redactor; 120/24 h budget | **Done (M3)** |
| SEC-13 | No secrets in screenshots/reports | Redaction applied to all report/export paths (M11) | Planned |

## 3. Owner actions

0. **Groww credentials for M3 testing:** store either today's access token (`GROWW_ACCESS_TOKEN`) or the API key + secret in Keychain with the commands in `tools/groww_readonly_check.py`; never paste them into chat.
1. **`.env` in the repo root** (created outside Claude, never opened by Claude, git-ignored, mode 600): move its values into Keychain, then delete the file:
   `security add-generic-password -s growalgo -a <SECRET_NAME> -w` (prompts for the value; nothing on the command line or in shell history).
2. Keep the pre-commit hook enabled; do not use `git commit --no-verify`.
3. Never paste live secrets into any AI chat (Claude, Gemini, ChatGPT).

## 4. Limitations

- The secret scanner is pattern-based: it catches common formats, not every possible secret. A line can be exempted with `secret-scan: allow`; reviewers must check each such marker.
- The redactor cannot redact a secret it has never seen and that matches no pattern.
