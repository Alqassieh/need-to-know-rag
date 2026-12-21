"""Sentence-aware chunking of page text with overlap.

Offsets are into the page's text: `page_text[chunk.char_start:chunk.char_end] == chunk.text`.
Chunks never span pages. Run strip_repeated_lines first: offsets then refer to that cleaned
page text.
"""

import math
import re
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass

DEFAULT_CHUNK_CHARS = 1200
DEFAULT_OVERLAP_CHARS = 200

# A sentence ends at . ! or ? (optionally followed by closing quotes/brackets) + whitespace.
_SENTENCE_END = re.compile(r"[.!?][\"')\]]*\s+")
_WHITESPACE = re.compile(r"\s+")


@dataclass(frozen=True)
class PageText:
    page: int  # 1-based
    text: str


@dataclass(frozen=True)
class TextChunk:
    page: int
    char_start: int
    char_end: int
    text: str


def _line_key(line: str, page: int) -> str:
    """Comparison key: the page's own number becomes "#", spacing and case are ignored.

    Only the page number is masked, so content lines that differ in other numbers (table
    rows, totals) never look like repeats. A printed number that differs from the PDF page
    index (e.g. after unnumbered front matter) is not recognised.
    """
    # First occurrence only, as a whole word: "Page 3 of 3" on the last page must still
    # match "Page 1 of 3", and "Part1" is not a page number.
    masked = re.sub(rf"\b{page}\b", "#", line, count=1)
    return " ".join(masked.split()).casefold()


def strip_repeated_lines(pages: Sequence[PageText]) -> list[PageText]:
    """Drop running headers and footers: lines that appear on at least half of the pages.

    Needs at least 2 pages; a single page has nothing to compare against and is returned
    as is. Page numbers are ignored when comparing, so "Page 1" on page 1 and "Page 2" on
    page 2 count as the same line. Classification banners are noise here: the label is
    stored as a column.
    """
    if len(pages) < 2:
        return list(pages)
    threshold = max(2, math.ceil(len(pages) / 2))
    seen = Counter(
        key
        for page in pages
        for key in {_line_key(line, page.page) for line in page.text.splitlines()}
        if key
    )
    repeated = {key for key, count in seen.items() if count >= threshold}
    if not repeated:
        return list(pages)
    return [
        PageText(
            page=p.page,
            text="\n".join(
                line for line in p.text.splitlines() if _line_key(line, p.page) not in repeated
            ),
        )
        for p in pages
    ]


def _sentence_starts(text: str) -> list[int]:
    return [m.end() for m in _SENTENCE_END.finditer(text)]


def _last_at_or_before(points: list[int], lo: int, hi: int) -> int | None:
    best = None
    for p in points:
        if p > hi:
            break
        if p > lo:
            best = p
    return best


def _first_in(points: list[int], lo: int, hi: int) -> int | None:
    for p in points:
        if lo <= p < hi:
            return p
        if p >= hi:
            break
    return None


def _word_break_before(text: str, lo: int, hi: int) -> int | None:
    """End of the last whitespace run in text[lo:hi], if any."""
    best = None
    for m in _WHITESPACE.finditer(text, lo, hi):
        if m.end() < hi:
            best = m.end()
    return best


def _word_start_at_or_after(text: str, lo: int, hi: int) -> int | None:
    m = _WHITESPACE.search(text, lo, hi)
    return m.end() if m and m.end() < hi else None


def _trimmed(page: int, text: str, start: int, end: int) -> TextChunk | None:
    while start < end and text[start].isspace():
        start += 1
    while end > start and text[end - 1].isspace():
        end -= 1
    if start == end:
        return None
    return TextChunk(page=page, char_start=start, char_end=end, text=text[start:end])


def chunk_page(
    page: int,
    text: str,
    size: int = DEFAULT_CHUNK_CHARS,
    overlap: int = DEFAULT_OVERLAP_CHARS,
) -> list[TextChunk]:
    if not 0 <= overlap < size:
        raise ValueError("overlap must be >= 0 and smaller than size")
    sentences = _sentence_starts(text)
    chunks: list[TextChunk] = []
    start = 0
    n = len(text)
    while start < n:
        hard_end = min(start + size, n)
        if hard_end == n:
            end = n
        else:
            # Prefer ending on a sentence boundary in the second half of the window,
            # then on a word boundary, else cut at the size limit.
            floor = start + size // 2
            end = (
                _last_at_or_before(sentences, floor, hard_end)
                or _word_break_before(text, floor, hard_end)
                or hard_end
            )
        chunk = _trimmed(page, text, start, end)
        if chunk is not None:
            chunks.append(chunk)
        if end >= n:
            break
        # Start the next chunk about `overlap` chars back, on a sentence start if one is
        # in that window, else on a word start. Always move forward.
        back = max(end - overlap, start + 1)
        nxt = _first_in(sentences, back, end) or _word_start_at_or_after(text, back, end) or back
        start = nxt if overlap else end
    return chunks


def chunk_pages(
    pages: Iterable[PageText],
    size: int = DEFAULT_CHUNK_CHARS,
    overlap: int = DEFAULT_OVERLAP_CHARS,
) -> list[TextChunk]:
    return [c for p in pages for c in chunk_page(p.page, p.text, size, overlap)]
