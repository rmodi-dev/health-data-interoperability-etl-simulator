# =============================================================================
# Project entrypoints. Run on the VM (Linux). Secrets are generated locally.
# NOTE: recipe lines MUST start with a TAB (enforced by .editorconfig).
# =============================================================================
.DEFAULT_GOAL := help
SHELL := /bin/bash

.PHONY: help env bootstrap hooks test test-unit lint format typecheck check build dist-check db-up db-down db-logs db-shell db-clean db-migrate db-migrate-check db-history db-backup db-restore db-counts monitoring-up monitoring-down up down ps logs feed gate gate-all promote publish replay pipeline dagster-up dagster-down web web-up deps-audit

help: ## Show available targets
	@awk 'BEGIN {FS = ":.*?## "} /^[a-zA-Z_-]+:.*?## / {printf "  \033[36m%-12s\033[0m %s\n", $$1, $$2}' $(MAKEFILE_LIST)

env: ## Generate .env from template with random secrets (once)
	@if [ ! -f .env ]; then \
	  cp .env.example .env && chmod 600 .env; \
	  sed -i "s|^POSTGRES_PASSWORD=.*|POSTGRES_PASSWORD=$$(openssl rand -hex 16)|" .env; \
	  sed -i "s|^SECRET_KEY=.*|SECRET_KEY=$$(openssl rand -hex 32)|" .env; \
	  echo "Created .env (mode 600) with generated secrets."; \
	else \
	  echo ".env already exists - leaving it untouched."; \
	fi

bootstrap: env ## Create .venv from the lock (idempotent)
	@uv sync

hooks: ## Install pre-commit hooks
	@uv run pre-commit install

test: ## Run the test suite
	@uv run pytest -q

test-unit: ## Run only unit tests (no database required)
	@uv run pytest -q -m "not integration"

lint: ## Lint only (no autofix)
	@uv run ruff check .

format: ## Auto-format
	@uv run ruff format .

typecheck: ## Static type check (pyright)
	@uv run pyright

check: lint typecheck test ## Lint + types + tests

# --- Packaging (install artifacts; the repo is the reproduction unit) ---
build: ## Build sdist and wheel into dist/
	@uv build

dist-check: ## Verify the built wheel carries templates and static assets
	@uv run python -m hios.dist_check

# --- Database (Postgres in Docker; loopback-only) ---
db-up: ## Start Postgres (detached) and wait for healthy
	@docker compose up -d postgres
	@echo "Waiting for healthcheck..."; \
	 for i in $$(seq 1 30); do \
	   st=$$(docker inspect --format '{{.State.Health.Status}}' hios-postgres 2>/dev/null || echo starting); \
	   [ "$$st" = "healthy" ] && { echo "postgres healthy"; exit 0; }; \
	   sleep 2; \
	 done; \
	 echo "postgres NOT healthy after 60s" >&2; exit 1

db-down: ## Stop Postgres (keep data volume)
	@docker compose down

db-logs: ## Tail Postgres logs
	@docker compose logs -f postgres

db-shell: ## Open psql inside the container
	@docker compose exec postgres sh -c 'psql -U "$$POSTGRES_USER" -d "$$POSTGRES_DB"'

db-clean: ## Stop and DELETE the data volume (destructive)
	@docker compose down -v

db-migrate: ## Apply Alembic migrations (active once the data layer lands)
	@test -f alembic.ini || { echo "alembic.ini not present yet - migrations land with the data-layer stage."; exit 1; }
	@uv run alembic upgrade head

db-migrate-check: ## Fail if models and the migrated database disagree
	@test -f alembic.ini || { echo "alembic.ini not present yet - migrations land with the data-layer stage."; exit 1; }
	@uv run alembic check

db-history: ## Show migration history
	@test -f alembic.ini || { echo "alembic.ini not present yet - migrations land with the data-layer stage."; exit 1; }
	@uv run alembic history --verbose

db-backup: ## Dump the database to backups/ (plain SQL, UTC timestamp)
	@mkdir -p backups
	@set -e; f=backups/hios-$$(date -u +%Y%m%d-%H%M%S).sql; \
	 docker compose exec -T postgres sh -c 'pg_dump -U "$$POSTGRES_USER" -d "$$POSTGRES_DB" --no-owner --no-privileges' > "$$f.part"; \
	 test -s "$$f.part"; \
	 mv "$$f.part" "$$f"; \
	 echo "wrote $$f ($$(wc -c < "$$f") bytes)"

db-restore: ## Restore a dump into an EMPTY database: make db-restore FILE=backups/x.sql
	@test -n "$(FILE)" || { echo "usage: make db-restore FILE=backups/<name>.sql" >&2; exit 2; }
	@test -s "$(FILE)" || { echo "no such dump: $(FILE)" >&2; exit 1; }
	@uv run python -m hios.ops assert-empty
	@docker compose exec -T postgres sh -c 'psql -v ON_ERROR_STOP=1 -U "$$POSTGRES_USER" -d "$$POSTGRES_DB"' < "$(FILE)"
	@echo "restored $(FILE)"

db-counts: ## Print row counts per application table (JSON)
	@uv run python -m hios.ops counts

# --- Monitoring (starts with the stack; loopback-only) ---
monitoring-up: ## Start Prometheus + postgres-exporter
	@docker compose up -d postgres-exporter prometheus

monitoring-down: ## Stop and remove the monitoring containers (keep metrics volume)
	@docker compose rm -sf postgres-exporter prometheus

# --- Full stack (postgres + mllp; loopback-only) ---
up: ## Start the full stack (detached)
	@docker compose up -d --build

down: ## Stop the full stack (keep data volume)
	@docker compose down

ps: ## Show stack status
	@docker compose ps

logs: ## Tail stack logs
	@docker compose logs -f

feed: ## Send a synthetic HL7 batch to the MLLP listener (count 10, seed 42)
	@uv run python -m hios.simulator --count 10 --seed 42 --send

gate: ## Run the DQA gate over pending staged rows
	@uv run python -m hios.dq

gate-all: ## Re-gate every staged row (recomputed verdict)
	@uv run python -m hios.dq --all

promote: ## Promote passed staged rows into the core layer
	@uv run python -m hios.core

publish: ## Project curated core rows to FHIR R4B resources
	@uv run python -m hios.fhir

replay: ## Replay the golden corpus and verify expected DQA/FHIR outcomes
	@uv run python -m hios.replay

pipeline: ## Run the refresh pipeline once, headless (gate -> promote -> publish)
	@mkdir -p .dagster_home
	@DAGSTER_HOME=$(CURDIR)/.dagster_home uv run python -c "from dagster import DagsterInstance, materialize; from hios.pipeline.assets import DbResource, curated, fhir_resources, gated; materialize([gated, curated, fhir_resources], resources={'db': DbResource()}, instance=DagsterInstance.get())"

dagster-up: ## Start Dagster daemon + webserver detached under /dagster on 127.0.0.1:3000
	@mkdir -p .dagster_home
	@test -f .dagster_home/dagster.yaml || cp deploy/dagster.yaml .dagster_home/dagster.yaml
	@DAGSTER_HOME=$(CURDIR)/.dagster_home nohup setsid uv run dagster-daemon run -w workspace.yaml > .dagster_home/daemon.log 2>&1 & echo $$! > .dagster_home/daemon.pid
	@echo "daemon pid $$(cat .dagster_home/daemon.pid); log .dagster_home/daemon.log"
	@DAGSTER_HOME=$(CURDIR)/.dagster_home nohup setsid uv run dagster-webserver -w workspace.yaml -h 127.0.0.1 -p 3000 -l /dagster > .dagster_home/webserver.log 2>&1 & echo $$! > .dagster_home/webserver.pid
	@echo "webserver pid $$(cat .dagster_home/webserver.pid); log .dagster_home/webserver.log"

dagster-down: ## Stop the detached Dagster daemon and webserver
	@if [ -f .dagster_home/daemon.pid ]; then p=$$(cat .dagster_home/daemon.pid); \
	  kill -TERM -- -$$p 2>/dev/null || kill -TERM $$p 2>/dev/null || true; \
	  rm -f .dagster_home/daemon.pid; fi
	@if [ -f .dagster_home/webserver.pid ]; then p=$$(cat .dagster_home/webserver.pid); \
	  kill -TERM -- -$$p 2>/dev/null || kill -TERM $$p 2>/dev/null || true; \
	  rm -f .dagster_home/webserver.pid; fi
	@echo "daemon and webserver stopped (process groups signalled)"

web: ## Run the web console on 127.0.0.1:8000
	@uv run python -m hios.web

web-up: ## Start the web console container (loopback 8000)
	@docker compose up -d --build api

deps-audit: ## Verify the no-dev install contains the web runtime closure
	@uv run python -m hios.deps_audit
