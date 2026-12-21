# Run from the repo root. Values in .env (if present) are exported to every command.
-include .env
export

COMPOSE := docker compose -f infra/docker-compose.yml $(if $(wildcard .env),--env-file .env)
API := cd apps/api &&

.PHONY: help up down migrate test lint typecheck fmt

help: ## List targets
	@grep -E '^[a-z]+:.*## ' $(MAKEFILE_LIST) | awk -F':.*## ' '{printf "  %-10s %s\n", $$1, $$2}'

up: ## Build and start db, redis and api; wait until healthy
	$(COMPOSE) up -d --build --wait

down: ## Stop the stack (data volume is kept)
	$(COMPOSE) down

migrate: ## Apply migrations to the dev database (DATABASE_URL)
	$(API) uv run alembic upgrade head

test: ## Run tests (creates and migrates a separate needtoknow_test database)
	$(API) uv run pytest

lint: ## Lint and check formatting
	$(API) uv run ruff check . && uv run ruff format --check .

typecheck: ## mypy --strict
	$(API) uv run mypy

fmt: ## Auto-format and apply safe lint fixes
	$(API) uv run ruff format . && uv run ruff check --fix .
