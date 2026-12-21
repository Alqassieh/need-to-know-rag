import itertools

import pytest

from needtoknow.domains.ingestion.chunker import PageText, chunk_page, chunk_pages

PAGE_1 = " ".join(f"Page one sentence {i} covers the finance plan in detail." for i in range(80))
PAGE_2 = " ".join(f"Page two sentence {i} is about legal review steps!" for i in range(60))
PAGES = [PageText(1, PAGE_1), PageText(2, PAGE_2)]


def test_offsets_match_the_source_text() -> None:
    chunks = chunk_pages(PAGES)

    assert chunks
    for c in chunks:
        assert PAGES[c.page - 1].text[c.char_start : c.char_end] == c.text


def test_chunks_respect_the_size_limit_and_end_on_sentences() -> None:
    chunks = chunk_page(1, PAGE_1)

    assert len(chunks) > 1
    assert all(len(c.text) <= 1200 for c in chunks)
    # Every chunk ends at a sentence end and starts at a sentence start.
    assert all(c.text.endswith(".") for c in chunks)
    assert all(c.text.startswith("Page one sentence") for c in chunks)


def test_consecutive_chunks_overlap() -> None:
    chunks = chunk_page(1, PAGE_1)

    for previous, current in itertools.pairwise(chunks):
        overlap = previous.char_end - current.char_start
        assert 0 < overlap <= 200


def test_chunks_cover_all_text() -> None:
    chunks = chunk_page(1, PAGE_1)

    covered: set[int] = set()
    for c in chunks:
        covered.update(range(c.char_start, c.char_end))
    assert all(i in covered for i, ch in enumerate(PAGE_1) if not ch.isspace())


def test_pages_are_kept_and_chunks_never_span_pages() -> None:
    chunks = chunk_pages(PAGES)

    assert {c.page for c in chunks} == {1, 2}
    assert all("Page two" not in c.text for c in chunks if c.page == 1)
    assert all("Page one" not in c.text for c in chunks if c.page == 2)
    # Ordered by page.
    assert [c.page for c in chunks] == sorted(c.page for c in chunks)


def test_text_without_boundaries_is_cut_at_the_limit_with_exact_overlap() -> None:
    text = "x" * 3000

    chunks = chunk_page(1, text)

    assert [(c.char_start, c.char_end) for c in chunks] == [(0, 1200), (1000, 2200), (2000, 3000)]


def test_short_and_blank_pages() -> None:
    assert chunk_page(1, "") == []
    assert chunk_page(1, "   \n  ") == []
    (only,) = chunk_page(3, "  One short sentence.  ")
    assert (only.page, only.text, only.char_start, only.char_end) == (
        3,
        "One short sentence.",
        2,
        21,
    )


def test_overlap_must_be_smaller_than_size() -> None:
    with pytest.raises(ValueError, match="overlap"):
        chunk_page(1, "text", size=100, overlap=100)
