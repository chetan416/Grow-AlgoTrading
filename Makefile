# QuantPilot / growalgo — one entry point for the owner and for CI.
#   make run     build the UI if needed, then start P1 (market data) and P3 (Control Center,
#                http://127.0.0.1:8000). Ctrl+C stops both.
#   make dev     same, with P3 in --dev mode + Vite hot reload on http://127.0.0.1:5173
#   make check   every gate CI runs: lint, types, tests, secret scan, UI build, smoke test
#   make verify-data  history matches market.db; latest backups pass a restore test
.PHONY: run dev ui ui-deps check check-py check-ui secrets smoke contracts verify-data

UI_SRC := $(shell find frontend/src frontend/index.html frontend/package.json frontend/vite.config.ts shared/contracts -type f -not -path '*/generated/*' 2>/dev/null)

frontend/node_modules/.package-lock.json: frontend/package-lock.json
	cd frontend && npm ci --no-fund --no-audit

ui-deps: frontend/node_modules/.package-lock.json

frontend/dist/index.html: frontend/node_modules/.package-lock.json $(UI_SRC)
	cd frontend && npm run build

ui: frontend/dist/index.html

run: ui
	uv run quantpilot-p1 & P1=$$!; trap "kill $$P1 2>/dev/null" EXIT INT TERM; uv run quantpilot

dev: ui-deps
	@echo "Backend on :8000 (dev origin allowed), UI with hot reload on http://127.0.0.1:5173"
	uv run quantpilot-p1 & P1=$$!; uv run quantpilot --dev & P3=$$!; \
	trap "kill $$P1 $$P3 2>/dev/null" EXIT INT TERM; cd frontend && npm run dev

contracts:
	uv run python tools/export_contracts.py
	git diff --exit-code -- shared/contracts || (echo "contracts drifted: commit the regenerated files" && exit 1)

check-py:
	uv run ruff check .
	uv run ruff format --check .
	uv run mypy
	uv run pytest -q

check-ui: ui-deps
	cd frontend && npm run gen && npx tsc --noEmit && npx eslint . --max-warnings 0 && npx vitest run && npx vite build

# Tracked + untracked-but-not-ignored files; .env and data/ are git-ignored and never read.
secrets:
	git ls-files -co --exclude-standard -z | xargs -0 uv run python tools/secret_scan.py

smoke: ui
	uv run python tools/smoke_p3.py

verify-data:
	uv run quantpilot-data verify

check: check-py check-ui secrets smoke
	@echo "all checks passed"
