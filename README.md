# need-to-know-rag

A permission-aware retrieval (RAG) platform. Every chunk of every document carries the
labels of the document it came from (tenant, department, classification, integrity), and the
database keeps those labels identical by constraint, not by convention. The goal is retrieval
that can only return what the caller is cleared to see. Phase 1, the foundation, is done:
ingestion, labelling, a tamper-evident audit log and tenant-scoped vector search. Per-user
access control is the next phase and **does not exist yet**.

## What works now (Phase 1)

- **Ingestion:** `POST /api/v1/documents` accepts PDFs (checked by magic bytes) and CSVs
  (strict UTF-8, consistent columns), up to 10 MB. Files are stored by content hash, and
  re-uploading the same file returns the existing document. An ARQ worker extracts PDF text
  per page, drops running headers and footers, splits the text into overlapping,
  sentence-aware chunks and embeds them with `BAAI/bge-small-en-v1.5` (384 dimensions). CSV
  rows are stored as JSON rows.
- **Labels that cannot drift:** a composite foreign key copies tenant, department,
  classification and integrity from each document to its chunks. Reclassifying a document
  cascades to its chunks, and a chunk with different labels cannot be inserted.
- **Document lifecycle:** `uploaded → scanning → approved → indexed`, or `quarantined`
  (encrypted, unreadable, or no text), or `failed`. Illegal transitions are rejected.
- **Audit log:** every upload, rejection and status change is recorded in a SHA-256 hash chain.
  A database trigger blocks UPDATE, DELETE and TRUNCATE, and `verify_chain()` finds the first
  altered or removed event.
- **Search:** `vector_search` filters by tenant inside the SQL query. `make search` runs it
  from the command line.
- **Demo data:** a deterministic, fictional company (Northwind) with 10 users, 30 PDFs across
  four classifications, 2 CSVs, and fake canary values planted only in restricted documents
  (`seed/northwind/canaries.json`), so later phases can prove that restricted content never
  leaks. A second tenant exists to test isolation.
- **Engineering:** Postgres 16 + pgvector, migrations checked against the models
  (`alembic check`) and round-tripped in tests. mypy `--strict`, ruff, Gitleaks and Semgrep in
  CI. Hardened containers: read-only, non-root, all capabilities dropped, memory limits.

## Not yet

- **No authentication or per-user access control.** The API uses a development tenant and
  user (dev and test only). Search returns every classification in the tenant, including
  restricted documents; try `make search q="credential rotation"`.
- No answer generation (no LLM), no keyword or hybrid search (a full-text column exists but
  nothing queries it), and no search API route.

## Quick start

Needs Docker and [uv](https://docs.astral.sh/uv/).

```bash
cp .env.example .env               # then set your own POSTGRES_PASSWORD and DATABASE_URL
make up                            # db, redis, api, worker (waits for health checks)
make migrate                       # apply migrations
make seed                          # generate and ingest the Northwind demo (idempotent)
make search q="credential rotation"
```

The first `make seed` downloads the embedding model (about 65 MB) into a Docker volume.
`make reset` (asks first) drops and recreates the dev database and deletes uploaded files; run
`make migrate` and `make seed` after it. `make test`, `make lint` and `make typecheck` run the
checks. Tests use a separate database
and a fake embedder, so they never download the model.

## Status by phase

- **Phase 1: foundation. Done.** Schema and label integrity, ingestion pipeline, audit chain,
  tenant-scoped vector search, demo corpus.
- **Phase 2: access control. Planned.** Real identity (OIDC), a reference monitor that applies
  clearance, department and integrity inside the retrieval query, write rules (no uploading
  below your clearance), Row-Level Security, and anchoring the audit chain's head hash outside
  the database.
- **Phase 3: hardening. Planned.** Sandboxed PDF parsing, OCR for scanned documents, and
  clean-up of stored files that no document references.
