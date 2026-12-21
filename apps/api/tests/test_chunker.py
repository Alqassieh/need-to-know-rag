import itertools

import pytest

from needtoknow.domains.ingestion.chunker import (
    PageText,
    chunk_page,
    chunk_pages,
    strip_repeated_lines,
)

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


# --- running headers and footers ----------------------------------------------------------


def _page(n: int, *body: str) -> PageText:
    return PageText(n, "\n".join(["CONFIDENTIAL - Northwind", f"Page {n}", *body, "Footer  text"]))


def test_lines_repeated_on_half_the_pages_are_removed() -> None:
    pages = [
        _page(1, "Title", "Intro sentence.", "Appendix A"),
        _page(2, "Body two.", "Appendix A"),
        _page(3, "Body three."),
        _page(4, "Body four.", "Only here."),
    ]

    cleaned = strip_repeated_lines(pages)

    assert [p.page for p in cleaned] == [1, 2, 3, 4]
    assert [p.text for p in cleaned] == [
        "Title\nIntro sentence.",  # "Appendix A" is on 2 of 4 pages: half, so removed
        "Body two.",
        "Body three.",
        "Body four.\nOnly here.",
    ]


def test_page_numbers_and_spacing_do_not_hide_a_repeat() -> None:
    pages = [PageText(i, f"Page  {i} of 3\nText {'abc'[i - 1]}.") for i in (1, 2, 3)]

    # Includes the last page, where "Page 3 of 3" has the page number twice.
    assert [p.text for p in strip_repeated_lines(pages)] == ["Text a.", "Text b.", "Text c."]


def test_numbers_inside_words_are_not_page_numbers() -> None:
    pages = [PageText(i, f"Part{i} begins here.") for i in (1, 2, 3)]

    assert strip_repeated_lines(pages) == pages


def test_lines_on_fewer_than_half_the_pages_are_kept() -> None:
    pages = [PageText(i, f"Body {'abcd'[i - 1]}.") for i in range(1, 5)]
    pages[0] = PageText(1, "Note\nBody a.")

    assert strip_repeated_lines(pages) == pages


def test_content_lines_that_differ_only_in_other_numbers_are_kept() -> None:
    pages = [PageText(i, f"Q{i + 4} total {i * 100}\nRows: 42") for i in range(1, 4)]

    cleaned = strip_repeated_lines(pages)

    # "Rows: 42" repeats on every page and is removed; the totals are content.
    assert [p.text for p in cleaned] == ["Q5 total 100", "Q6 total 200", "Q7 total 300"]


def test_a_single_page_is_left_alone() -> None:
    pages = [_page(1, "Body.")]

    assert strip_repeated_lines(pages) == pages


def test_chunk_offsets_refer_to_the_cleaned_text() -> None:
    cleaned = strip_repeated_lines([_page(1, PAGE_1), _page(2, PAGE_2)])

    chunks = chunk_pages(cleaned)

    assert all("CONFIDENTIAL" not in c.text and "Footer" not in c.text for c in chunks)
    for c in chunks:
        assert cleaned[c.page - 1].text[c.char_start : c.char_end] == c.text
