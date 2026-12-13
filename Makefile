# Local LLM Wiki — run `make help`.
SHELL := /bin/bash
COMPOSE := docker compose
WIKI    := cd backend && uv run wiki
STAMP   := $(shell date +%Y%m%d-%H%M%S)

.DEFAULT_GOAL := help
.PHONY: help dev-install db-init sync compile ask lint export api ui ui-build \
        build up down logs ps scheduler prod-sync prod-compile prod-lint prod-export psql backup restore

help: ## list targets
	@grep -hE '^[a-z-]+:.*## ' $(MAKEFILE_LIST) | awk -F':.*## ' '{printf "  \033[36m%-14s\033[0m %s\n", $$1, $$2}'

# ---------------------------------------------------------------- development (Dev Container or WSL)
dev-install: ## install Python + frontend dependencies
	cd backend && uv sync --frozen
	cd frontend && npm ci --no-audit --no-fund
db-init: ## create/upgrade DB schema (idempotent)
	$(WIKI) db-init
sync: ## pull sources: make sync [SRC=jira] [FULL=1]
	$(WIKI) sync $(or $(SRC),all) $(if $(FULL),--full,)
compile: ## compile pending docs with Claude: make compile [N=10]
	$(WIKI) compile --limit $(or $(N),20)
ask: ## make ask Q="how do we fix a full disk on the build server?"
	$(WIKI) ask "$(Q)"
lint: ## wiki health check
	$(WIKI) lint
export: ## export wiki to ./wiki as markdown
	$(WIKI) export
api: ## FastAPI with auto-reload on :8000
	$(WIKI) serve --host 0.0.0.0 --reload
ui: ## Vite dev server on :5173 (proxies /api to :8000)
	cd frontend && npm run dev -- --host 0.0.0.0
ui-build: ## build the UI into frontend/dist (served by the API at /)
	cd frontend && npm run build

# ---------------------------------------------------------------- production (compose.yaml)
build: ## build the production image
	$(COMPOSE) build --build-arg REVISION=$$(git rev-parse --short HEAD 2>/dev/null || echo dev) app
up: ## start db + app (UI/API on http://127.0.0.1:$${WIKI_PORT:-8000})
	$(COMPOSE) up -d
scheduler: ## also start the periodic sync/compile worker
	$(COMPOSE) --profile scheduler up -d
down: ## stop the stack (data volumes are kept)
	$(COMPOSE) --profile scheduler down
logs: ## follow logs
	$(COMPOSE) --profile scheduler logs -f --tail=100
ps: ## container status
	$(COMPOSE) --profile scheduler ps
prod-sync: ## make prod-sync [SRC=jira]
	$(COMPOSE) exec app wiki sync $(or $(SRC),all)
prod-compile: ## make prod-compile [N=10]
	$(COMPOSE) exec app wiki compile --limit $(or $(N),20)
prod-lint:
	$(COMPOSE) exec app wiki lint
prod-export: ## export and copy markdown to ./wiki
	$(COMPOSE) exec app wiki export
	$(COMPOSE) cp app:/app/wiki/. ./wiki/
psql: ## psql shell into the production DB
	$(COMPOSE) exec db sh -c 'psql -U "$$POSTGRES_USER" -d "$$POSTGRES_DB"'
backup: ## pg_dump to backups/llmwiki-<timestamp>.dump
	@mkdir -p backups
	$(COMPOSE) exec -T db sh -c 'pg_dump -U "$$POSTGRES_USER" -d "$$POSTGRES_DB" -Fc' > backups/llmwiki-$(STAMP).dump
	@echo "backup written: backups/llmwiki-$(STAMP).dump"
restore: ## make restore FILE=backups/llmwiki-....dump  (overwrites current data)
	@test -n "$(FILE)" || (echo "usage: make restore FILE=backups/xxx.dump"; exit 1)
	$(COMPOSE) exec -T db sh -c 'pg_restore -U "$$POSTGRES_USER" -d "$$POSTGRES_DB" --clean --if-exists --no-owner' < $(FILE)
