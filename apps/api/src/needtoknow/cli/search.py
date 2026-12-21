"""Search a tenant's documents from the command line.

    python -m needtoknow.cli.search "credential rotation"
    q="credential rotation" python -m needtoknow.cli.search     (what `make search` does)

Development only: it reads the database directly as the given tenant, with no user.
"""

import argparse
import os
import sys
import textwrap

from sqlalchemy import select

from needtoknow.config import get_settings
from needtoknow.db.models import Tenant
from needtoknow.db.session import make_engine, make_session_factory
from needtoknow.domains.ingestion.embedder import make_embedder
from needtoknow.domains.retrieval.search import MAX_K, vector_search

SNIPPET_CHARS = 300


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Search a tenant's documents (development).")
    parser.add_argument("query", nargs="?", help="search text (default: $q)")
    parser.add_argument("--tenant", default="northwind", help="tenant slug")
    parser.add_argument("-k", type=int, default=5, choices=range(1, MAX_K + 1), metavar="K")
    args = parser.parse_args(argv)

    # `make search q="..."` exports the make variable `q` (lowercase by design).
    query = (args.query or os.environ.get("q", "")).strip()  # noqa: SIM112
    if not query:
        parser.error('no query: pass one, or run make search q="..."')

    settings = get_settings()
    if settings.app_env == "prod":
        parser.error("this tool is for development only")
    engine = make_engine(settings.database_url)
    try:
        with make_session_factory(engine)() as session:
            tenant_id = session.scalars(select(Tenant.id).where(Tenant.slug == args.tenant)).first()
            if tenant_id is None:
                print(f"No tenant {args.tenant!r}. Run `make seed` first.", file=sys.stderr)
                return 1
            # TODO(phase-2): reference monitor. This CLI sees every classification.
            hits = vector_search(session, tenant_id, query, args.k, make_embedder(settings))
    finally:
        engine.dispose()

    print(f'Top {len(hits)} for "{query}" (tenant {args.tenant}):\n')
    for rank, hit in enumerate(hits, 1):
        page = f"p.{hit.page}" if hit.page is not None else "-"
        print(f"{rank}. [{hit.score:.3f}] {hit.title} ({page}, {hit.classification.value})")
        snippet = " ".join(hit.text.split())
        snippet = snippet if len(snippet) <= SNIPPET_CHARS else snippet[:SNIPPET_CHARS] + "..."
        print(textwrap.indent(textwrap.fill(snippet, 96), "   "), end="\n\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
