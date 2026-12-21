"""Hash-chained, append-only audit log."""

from needtoknow.domains.audit.chain import append_event, canonical_json, compute_hash, verify_chain

__all__ = ["append_event", "canonical_json", "compute_hash", "verify_chain"]
