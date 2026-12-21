# ADR 0001: pgvector in Postgres instead of a separate vector database

- Status: Accepted
- Date: 2026-12-21

## Context

Need-to-Know RAG must never retrieve a chunk the caller is not cleared to see. Each chunk
carries access labels (tenant, department, classification, integrity), and these must stay
consistent with the source document's labels, including when a document is reclassified.
We also need keyword search (hybrid retrieval), a transactional document lifecycle, and a
tamper-evident audit log. The project is run by one person and should be cheap to operate.

A dedicated vector database (Pinecone, Weaviate, Qdrant, Milvus) would hold embeddings and a
copy of the labels in a second system, outside Postgres transactions and constraints.

## Decision

Store embeddings in Postgres with the pgvector extension (`vector(384)`, HNSW index with
cosine distance), next to the relational data, full-text search (`tsvector` + GIN), and the
audit log.

## Consequences

Positive:

- Permission filters and vector search run in one SQL query, so filtering happens before
  results leave the database (no post-filtering, no leaked top-k).
- Label consistency is enforced by the database: a composite foreign key with
  `ON UPDATE CASCADE` keeps chunk labels identical to their document's.
- Row-Level Security (phase 2) can protect vectors with the same policies as every other row.
- One system to back up, secure, migrate and run in CI.
- Hybrid (vector + keyword) search without another service.

Negative / risks:

- HNSW on Postgres scales less far than purpose-built engines (roughly tens of millions of
  vectors per node before tuning or partitioning gets hard). Fine for this project's scale.
- Restrictive filters combined with HNSW can return fewer than k results; we may need
  iterative scans (`hnsw.iterative_scan`), partial indexes per tenant, or partitioning.
- Index builds are memory-heavy and compete with OLTP load on the same instance.

Revisit if the corpus grows past what one Postgres node can serve within latency targets.
