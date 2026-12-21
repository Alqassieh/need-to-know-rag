# Run from the repo root. Values in .env (if present) are exported to every command.
-include .env
export

COMPOSE := docker compose -f infra/docker-compose.yml $(if $(wildcard .env),--env-file .env)
API := cd apps/api &&
# A one-off worker container: same image, volumes (uploads, model cache) and hardening as the
# stack, with seed/ mounted read-only. `q` reaches it through the environment (exported
# above), so the query text is never pasted into a shell command.
SEED_RUN := $(COMPOSE) run --rm --no-deps -v "$(CURDIR)/seed:/seed:ro" -e PYTHONPATH=/seed -e q worker

.PHONY: help up down migrate reset seed search test lint typecheck fmt

help: ## List targets
	@grep -hE '^[a-z]+:.*## ' $(MAKEFILE_LIST) | awk -F':.*## ' '{printf "  %-10s %s\n", $$1, $$2}'

up: ## Build and start db, redis and api; wait until healthy
	$(COMPOSE) up -d --build --wait

down: ## Stop the stack (data volume is kept)
	$(COMPOSE) down

migrate: ## Apply migrations to the dev database (DATABASE_URL)
	$(API) uv run alembic upgrade head

reset: ## Drop and recreate the DEV database, delete uploads, clear the job queue (asks first)
	@db="$${POSTGRES_DB:-needtoknow}"; \
	case "$$db" in *_test) echo "Refusing: $$db is a test database." >&2; exit 1;; esac; \
	printf 'This deletes the dev database "%s", every uploaded file and queued job.\nType "reset" to continue: ' "$$db"; \
	read answer; [ "$$answer" = reset ] || { echo "Aborted." >&2; exit 1; }
	$(COMPOSE) stop api worker
	$(COMPOSE) exec -T db sh -c 'dropdb --force --if-exists -U "$$POSTGRES_USER" "$$POSTGRES_DB" && createdb -U "$$POSTGRES_USER" "$$POSTGRES_DB"'
	$(COMPOSE) run --rm --no-deps worker find /app/data/uploads -mindepth 1 -delete
	rm -rf apps/api/data/uploads
	$(COMPOSE) exec -T redis redis-cli FLUSHDB
	$(COMPOSE) start api worker
	@echo "Dev database is empty. Next: make migrate && make seed"

seed: ## Generate the Northwind demo files if needed and ingest them (idempotent; needs `make up`)
	$(API) PYTHONPATH=../../seed uv run python -m northwind.generate
	$(SEED_RUN) python -m northwind.load

search: ## Vector search as the northwind tenant: make search q="credential rotation"
	@test -n "$$q" || { echo 'usage: make search q="your query"' >&2; exit 2; }
	$(SEED_RUN) python -m needtoknow.cli.search

test: ## Run tests (creates and migrates a separate needtoknow_test database)
	$(API) uv run pytest

lint: ## Lint and check formatting
	$(API) uv run ruff check . ../../seed && uv run ruff format --check . ../../seed

typecheck: ## mypy --strict
	$(API) uv run mypy

fmt: ## Auto-format and apply safe lint fixes
	$(API) uv run ruff format . ../../seed && uv run ruff check --fix . ../../seed
