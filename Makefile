# =============================================================================
# Project entrypoints. Run on the VM (Linux). Secrets are generated locally.
# NOTE: recipe lines MUST start with a TAB (enforced by .editorconfig).
# =============================================================================
.DEFAULT_GOAL := help
SHELL := /bin/bash

.PHONY: help env bootstrap hooks test test-unit lint format typecheck check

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
