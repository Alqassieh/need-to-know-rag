"""Test helpers and file builders. No extra dependencies: the PDF is written by hand."""

import uuid
from collections.abc import Callable
from pathlib import Path

from northwind.load import LoadReport, load
from sqlalchemy.orm import Session

from needtoknow.domains.ingestion.embedder import FakeEmbedder

TEST_MAX_UPLOAD_BYTES = 256 * 1024


class RecordingEnqueuer:
    """Stands in for the ARQ queue: records which documents were enqueued."""

    def __init__(self) -> None:
        self.ingest_calls: list[uuid.UUID] = []

    async def enqueue_ingest(self, document_id: uuid.UUID) -> None:
        self.ingest_calls.append(document_id)


def _pdf_string(text: str) -> str:
    return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def make_pdf(pages: list[list[str]]) -> bytes:
    """A small valid PDF: one page per entry, one text line per string (Helvetica)."""
    page_ids = [4 + 2 * i for i in range(len(pages))]
    objects: dict[int, bytes] = {
        1: b"<< /Type /Catalog /Pages 2 0 R >>",
        2: (
            f"<< /Type /Pages /Kids [{' '.join(f'{p} 0 R' for p in page_ids)}] "
            f"/Count {len(pages)} >>"
        ).encode(),
        3: b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    }
    for page_id, lines in zip(page_ids, pages, strict=True):
        content_id = page_id + 1
        objects[page_id] = (
            "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            f"/Resources << /Font << /F1 3 0 R >> >> /Contents {content_id} 0 R >>"
        ).encode()
        ops = " ".join(f"({_pdf_string(line)}) Tj T*" for line in lines)
        stream = f"BT /F1 9 Tf 11 TL 40 760 Td {ops} ET".encode()
        objects[content_id] = (
            f"<< /Length {len(stream)} >>\nstream\n".encode() + stream + b"\nendstream"
        )

    out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets: dict[int, int] = {}
    for number in sorted(objects):
        offsets[number] = len(out)
        out += f"{number} 0 obj\n".encode() + objects[number] + b"\nendobj\n"
    xref = len(out)
    size = max(objects) + 1
    out += f"xref\n0 {size}\n0000000000 65535 f \n".encode()
    for number in range(1, size):
        out += f"{offsets[number]:010d} 00000 n \n".encode()
    out += f"trailer\n<< /Size {size} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return bytes(out)


def sentences(prefix: str, count: int) -> list[str]:
    return [f"{prefix} sentence number {i} talks about quarterly revenue." for i in range(count)]


# A minimal PNG header: enough for magic-byte detection.
PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"\x00\x00\x00\rIHDR" + b"\x00" * 64

CSV_BYTES = b'region,quarter,revenue\nnorth,Q1,100\nsouth,Q1,250\neast,Q2,"1,200"\n'


def run_load(
    session_factory: Callable[[], Session], seed_dir: Path, upload_dir: Path
) -> LoadReport:
    """Seed the Northwind corpus through the real pipeline, with the fake embedder."""
    return load(
        session_factory,
        seed_dir=seed_dir,
        upload_dir=upload_dir,
        max_upload_bytes=10 * 1024 * 1024,
        embedder=FakeEmbedder(),
        log=lambda _: None,
    )
