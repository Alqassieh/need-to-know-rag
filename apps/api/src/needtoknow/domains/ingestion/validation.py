"""Upload validation: stream to a staging file while hashing, then check the content.

The client's filename is only used to learn which type the client claims (.pdf or .csv);
the content must then prove it. It is never used in a path.
"""

import csv
import hashlib
import io
import os
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO

import filetype

from needtoknow.db.models import SourceType

_READ_CHUNK = 64 * 1024
# filetype needs at most 261 bytes to recognise a format.
_MAGIC_BYTES = 261

MIME_TYPES = {SourceType.PDF: "application/pdf", SourceType.CSV: "text/csv"}


class UploadRejectedError(Exception):
    """The upload is refused. `reason` is a stable code; the message is safe to show."""

    reason = "rejected"


class FileTooLargeError(UploadRejectedError):
    reason = "too_large"


class UnsupportedFileTypeError(UploadRejectedError):
    reason = "unsupported_type"


class InvalidCsvError(UploadRejectedError):
    reason = "invalid_csv"


@dataclass(frozen=True)
class StagedUpload:
    path: Path
    sha256: str
    size: int


@dataclass(frozen=True)
class ParsedCsv:
    columns: list[str]
    rows: list[list[str]]


def claimed_type(filename: str | None) -> SourceType:
    suffix = Path(filename or "").suffix.lower()
    if suffix == ".pdf":
        return SourceType.PDF
    if suffix == ".csv":
        return SourceType.CSV
    raise UnsupportedFileTypeError("Only .pdf and .csv files are accepted.")


def stage_upload(src: BinaryIO, staging_dir: Path, max_bytes: int) -> StagedUpload:
    """Copy `src` to a new file in `staging_dir`, hashing it; refuse more than max_bytes."""
    staging_dir.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(dir=staging_dir, prefix="upload-", suffix=".part")
    path = Path(name)
    digest = hashlib.sha256()
    size = 0
    try:
        with os.fdopen(fd, "wb") as out:
            while chunk := src.read(_READ_CHUNK):
                size += len(chunk)
                if size > max_bytes:
                    raise FileTooLargeError(f"The file is larger than the {max_bytes}-byte limit.")
                digest.update(chunk)
                out.write(chunk)
    except BaseException:
        path.unlink(missing_ok=True)
        raise
    return StagedUpload(path=path, sha256=digest.hexdigest(), size=size)


def validate_content(path: Path, claimed: SourceType) -> None:
    """Raise UploadRejectedError unless the file really is what the client claims."""
    with path.open("rb") as f:
        head = f.read(_MAGIC_BYTES)
    kind = filetype.guess(head)
    if claimed is SourceType.PDF:
        if kind is None or kind.extension != "pdf":
            raise UnsupportedFileTypeError("The file is not a PDF.")
        return
    # CSV has no magic bytes: refuse anything filetype recognises, then parse it.
    if kind is not None:
        raise UnsupportedFileTypeError("The file is not a CSV.")
    parse_csv(path.read_bytes())


def parse_csv(data: bytes) -> ParsedCsv:
    """Strict CSV: UTF-8 (BOM allowed), no NUL bytes, a unique non-empty header, and the
    same number of columns in every row."""
    if b"\x00" in data:
        raise InvalidCsvError("The CSV contains NUL bytes.")
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise InvalidCsvError("The CSV is not valid UTF-8.") from exc

    try:
        records = list(csv.reader(io.StringIO(text, newline=""), strict=True))
    except csv.Error as exc:
        raise InvalidCsvError("The CSV could not be parsed.") from exc
    if not records:
        raise InvalidCsvError("The CSV is empty.")

    columns, rows = records[0], records[1:]
    if any(not c.strip() for c in columns) or len(set(columns)) != len(columns):
        raise InvalidCsvError("The CSV header must have unique, non-empty column names.")
    for number, row in enumerate(rows, start=2):
        if len(row) != len(columns):
            raise InvalidCsvError(
                f"CSV row {number} has {len(row)} columns; the header has {len(columns)}."
            )
    return ParsedCsv(columns=columns, rows=rows)
