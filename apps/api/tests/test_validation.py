import io
from pathlib import Path

import pytest

from factories import CSV_BYTES, PNG_BYTES, make_pdf
from needtoknow.db.models import SourceType
from needtoknow.domains.ingestion.validation import (
    FileTooLargeError,
    InvalidCsvError,
    UnsupportedFileTypeError,
    claimed_type,
    parse_csv,
    stage_upload,
    validate_content,
)


def _write(tmp_path: Path, data: bytes) -> Path:
    path = tmp_path / "f.bin"
    path.write_bytes(data)
    return path


@pytest.mark.parametrize(
    ("filename", "expected"),
    [("a.pdf", SourceType.PDF), ("A.PDF", SourceType.PDF), ("x.y.csv", SourceType.CSV)],
)
def test_claimed_type_from_extension(filename: str, expected: SourceType) -> None:
    assert claimed_type(filename) is expected


@pytest.mark.parametrize("filename", [None, "", "report", "a.txt", "a.pdf.exe"])
def test_other_extensions_are_unsupported(filename: str | None) -> None:
    with pytest.raises(UnsupportedFileTypeError):
        claimed_type(filename)


def test_a_real_pdf_and_csv_pass(tmp_path: Path) -> None:
    validate_content(_write(tmp_path, make_pdf([["Hello."]])), SourceType.PDF)
    validate_content(_write(tmp_path, CSV_BYTES), SourceType.CSV)


def test_text_claiming_to_be_pdf_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(UnsupportedFileTypeError):
        validate_content(_write(tmp_path, b"just some text, not a PDF\n"), SourceType.PDF)


def test_binary_claiming_to_be_csv_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(UnsupportedFileTypeError):
        validate_content(_write(tmp_path, PNG_BYTES), SourceType.CSV)


@pytest.mark.parametrize(
    ("data", "message"),
    [
        (b"a,b\n1,\x002\n", "NUL"),
        (b"a,b\n\xff\xfe,2\n", "UTF-8"),
        (b"", "empty"),
        (b"a,b\n1,2\n3\n", "row 3 has 1 columns"),
        (b"a,a\n1,2\n", "unique"),
        (b"a,\n1,2\n", "non-empty"),
        (b'a,b\n"unterminated,2\n', "parsed"),
    ],
)
def test_invalid_csv_is_rejected(data: bytes, message: str) -> None:
    with pytest.raises(InvalidCsvError, match=message):
        parse_csv(data)


def test_csv_with_bom_and_quoted_fields_parses() -> None:
    parsed = parse_csv(b"\xef\xbb\xbf" + CSV_BYTES)

    assert parsed.columns == ["region", "quarter", "revenue"]
    assert parsed.rows[-1] == ["east", "Q2", "1,200"]


def test_stage_upload_hashes_while_streaming(tmp_path: Path) -> None:
    staged = stage_upload(io.BytesIO(b"abc"), tmp_path, max_bytes=10)

    assert staged.size == 3
    assert staged.sha256 == "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
    assert staged.path.read_bytes() == b"abc"


def test_stage_upload_refuses_oversized_input_and_leaves_nothing(tmp_path: Path) -> None:
    with pytest.raises(FileTooLargeError):
        stage_upload(io.BytesIO(b"x" * 11), tmp_path, max_bytes=10)

    assert list(tmp_path.iterdir()) == []
