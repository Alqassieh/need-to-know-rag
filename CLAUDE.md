# CLAUDE.md

Need-to-Know RAG: a permission-aware RAG platform (portfolio project). Retrieval must only
ever return chunks the caller is cleared to see (tenant, department, classification, integrity).

## Rules for agents

1. **Plan first.** Before building, reply with the plan (files, schema, dependencies), then
   stop and wait for approval.
2. **Never run `git commit` or `git push`.** Never add `Co-Authored-By` or "Generated with"
   text anywhere. The maintainer commits.
3. Build only what the current step asks for. For anything else, leave a
   `# TODO(phase-N)` comment.
4. Ask before adding any dependency that is not already in `apps/api/pyproject.toml`.
5. No secrets in the repo: only `.env.example` is committed; `.env` is git-ignored.

## Stack

- Python 3.12 (pinned in `.python-version`, `requires-python`, the Dockerfile and CI), uv
- FastAPI, Pydantic v2, pydantic-settings
- SQLAlchemy 2.0 (typed `Mapped[...]` models), Alembic, psycopg 3
- Postgres 16 + pgvector (`pgvector/pgvector:pg16`), Redis
- ruff, mypy `--strict`, pytest
- CI: GitHub Actions (actions pinned to commit SHAs), Gitleaks, Semgrep

## Layout

- `apps/api/src/needtoknow/`: app (`main.py` factory, `config.py`, `errors.py`, `middleware.py`,
  `db/`, `api/v1/`)
- `apps/api/migrations/`: Alembic. The schema is owned by migrations; ORM models must match
  (`uv run alembic check` reports drift).
- `apps/api/tests/`, `infra/docker-compose.yml`, `docs/adr/`

## Conventions

- Every error response is RFC 7807 `application/problem+json` (see `errors.py`).
- Every response carries `X-Request-ID` (caller-supplied if safe, else generated).
- UUID primary keys default server-side to `gen_random_uuid()`.
- Chunk labels (tenant, department, classification, integrity) are copied from the document
  and kept identical by a composite FK with `ON UPDATE CASCADE`. Never update them on chunks
  directly; update the document.

## Running

```bash
cp .env.example .env      # once; then edit values
make up                   # db, redis, api (waits for health checks)
make migrate              # apply migrations to the dev database
make test                 # pytest
make lint                 # ruff check + ruff format --check
make typecheck            # mypy --strict
make fmt                  # ruff format + ruff check --fix
make down
```

## Tests

`make test` (or `cd apps/api && uv run pytest`) needs Postgres and Redis running (`make up`).
Tests never touch the dev database: `tests/conftest.py` drops, recreates and migrates a
separate database, `needtoknow_test` (override with `TEST_DATABASE_NAME`, which must end in
`_test`), on the server in `DATABASE_URL`, and drops it after the run. Each DB test runs
inside a transaction that is rolled back.
