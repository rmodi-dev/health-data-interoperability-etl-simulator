# =============================================================================
# Project entrypoints. Run on the VM (Linux). Secrets are generated locally.
# NOTE: recipe lines MUST start with a TAB (enforced by .editorconfig).
# =============================================================================
.DEFAULT_GOAL := help
SHELL := /bin/bash

.PHONY: help env bootstrap hooks test test-unit lint format typecheck check db-up db-down db-logs db-shell db-clean db-migrate db-migrate-check db-history db-backup db-restore db-drill up down ps logs feed gate gate-all promote publish pipeline dagster-up web api api-up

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

pipeline: ## Run the refresh pipeline once, headless (gate -> promote -> publish)
	@mkdir -p .dagster_home
	@DAGSTER_HOME=$(CURDIR)/.dagster_home uv run python -c "from dagster import DagsterInstance, materialize; from hios.pipeline.assets import DbResource, curated, fhir_resources, gated; materialize([gated, curated, fhir_resources], resources={'db': DbResource()}, instance=DagsterInstance.get())"

dagster-up: ## Start Dagster webserver + daemon on 127.0.0.1:3000 (ops GUI)
	@mkdir -p .dagster_home
	@DAGSTER_HOME=$(CURDIR)/.dagster_home uv run dagster dev -m hios.pipeline.assets -h 127.0.0.1 -p 3000

web: ## Run the web console on 127.0.0.1:8000
	@uv run python -m hios.web

api: ## Build and run the web console API service
	@docker compose up -d api

api-up: ## Rebuild and restart the API service
	@docker compose up -d --build api
	@echo "Console available at http://127.0.0.1:8000"

db-backup: ## Backup hios and hios_test databases to backups/
	@mkdir -p backups
	@docker compose exec -T postgres sh -c 'pg_dump -U "$$POSTGRES_USER" hios' > backups/hios.sql
	@docker compose exec -T postgres sh -c 'if [ "$$(psql -U "$$POSTGRES_USER" -d postgres -tAc "SELECT 1 FROM pg_database WHERE datname='\''hios_test'\''")" = "1" ]; then pg_dump -U "$$POSTGRES_USER" hios_test; else echo "-- hios_test database does not exist; skipping dump"; fi' > backups/hios_test.sql
	@echo "Backups created in backups/"

db-restore: ## Restore hios and hios_test databases from backups/
	@test -f backups/hios.sql || { echo "backups/hios.sql not found"; exit 1; }
	@docker compose exec postgres sh -c 'psql -U "$$POSTGRES_USER" -d postgres -c "DROP DATABASE IF EXISTS hios;"'
	@docker compose exec postgres sh -c 'psql -U "$$POSTGRES_USER" -d postgres -c "DROP DATABASE IF EXISTS hios_test;"'
	@docker compose exec postgres sh -c 'psql -U "$$POSTGRES_USER" -d postgres -c "CREATE DATABASE hios;"'
	@docker compose exec postgres sh -c 'psql -U "$$POSTGRES_USER" -d postgres -c "CREATE DATABASE hios_test;"'
	@docker compose exec -T postgres sh -c 'psql -U "$$POSTGRES_USER" -d hios' < backups/hios.sql
	@docker compose exec -T postgres sh -c 'psql -U "$$POSTGRES_USER" -d hios_test' < backups/hios_test.sql
	@echo "Databases restored."

db-drill: db-backup db-restore ## Run backup/restore drill and verify counts
	@echo "=== Verifying hios ==="
	@docker compose exec -T postgres sh -c 'psql -U "$$POSTGRES_USER" -d hios -c "SELECT count(*) FROM raw.ingest_message;"'
	@echo "=== Verifying hios_test ==="
	@docker compose exec -T postgres sh -c 'psql -U "$$POSTGRES_USER" -d hios_test -c "SELECT EXISTS (SELECT 1 FROM information_schema.tables WHERE table_schema='\''raw'\'' AND table_name='\''ingest_message'\'') AS table_exists;"'
