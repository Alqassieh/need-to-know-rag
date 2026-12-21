"""Content-addressed file storage: {upload_dir}/{tenant_slug}/{sha256}.{ext}."""

import os
import re
from pathlib import Path

from needtoknow.db.models import SourceType

_SLUG = re.compile(r"^[a-z0-9][a-z0-9-]{0,62}$")
_SHA256 = re.compile(r"^[0-9a-f]{64}$")

STAGING_DIRNAME = ".staging"


def staging_dir(upload_dir: Path) -> Path:
    return upload_dir / STAGING_DIRNAME


def relative_path(tenant_slug: str, sha256: str, source_type: SourceType) -> str:
    """The stored path, relative to upload_dir. Built only from validated values."""
    if not _SLUG.fullmatch(tenant_slug):
        raise ValueError("invalid tenant slug")
    if not _SHA256.fullmatch(sha256):
        raise ValueError("invalid sha256")
    return f"{tenant_slug}/{sha256}.{source_type.value}"


def resolve(upload_dir: Path, stored_path: str) -> Path:
    """Absolute path of a stored file; refuses anything that escapes upload_dir."""
    root = upload_dir.resolve()
    path = (root / stored_path).resolve()
    if not path.is_relative_to(root):
        raise ValueError("stored path escapes the upload directory")
    return path


def store(staged: Path, upload_dir: Path, stored_path: str) -> Path:
    """Move a staged file into place. Same content, same path: an existing file is kept."""
    target = resolve(upload_dir, stored_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        staged.unlink(missing_ok=True)
    else:
        os.replace(staged, target)
    return target
