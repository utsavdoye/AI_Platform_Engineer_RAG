"""FR-03: cutting text into chunks."""

import time

import pytest

from app import config as C
from app.processing import chunker
from app.processing.chunker import chunk_pages, is_heading


@pytest.fixture(autouse=True)
def small_chunks(monkeypatch):
    monkeypatch.setattr(C, "CHUNK_MAX_WORDS", 50)
    monkeypatch.setattr(C, "CHUNK_OVERLAP_WORDS", 12)
    monkeypatch.setattr(C, "CHUNK_MIN_WORDS", 15)


def sentences(n, topic="rule"):
    return [f"Sentence {i} explains {topic} number {i} in plain simple words." for i in range(n)]


def words(text):
    return len(text.split())


def test_no_chunk_is_over_the_limit_and_no_sentence_is_cut():
    source = sentences(40)
    chunks = chunk_pages([(None, " ".join(source))])
    assert len(chunks) > 5
    for chunk in chunks:
        assert words(chunk.text) <= 50
        for piece in chunk.text.replace(". ", ".|").split("|"):
            assert piece in source


def test_neighbouring_chunks_share_whole_sentences_up_to_the_overlap_limit():
    source = sentences(40)
    chunks = chunk_pages([(None, " ".join(source))])
    for before, after in zip(chunks, chunks[1:], strict=False):
        last_sentence = before.text.replace(". ", ".|").split("|")[-1]
        assert after.text.startswith(last_sentence)
        shared = [s for s in source if s in before.text and s in after.text]
        assert 1 <= sum(words(s) for s in shared) <= 12


def test_a_heading_starts_a_new_chunk_and_names_the_section():
    text = (
        "# Refunds\n\n"
        + " ".join(sentences(3, "refund"))
        + "\n\n# Returns\n\n"
        + " ".join(sentences(3, "return"))
    )
    first, second = chunk_pages([(None, text)])
    assert (first.section, second.section) == ("Refunds", "Returns")
    assert first.text.startswith("Refunds\n")
    assert "refund" not in second.text  # no overlap across a section boundary


def test_a_tiny_section_is_not_cut_off_into_its_own_chunk():
    chunks = chunk_pages([(None, "# Scope\n\nAll staff.\n\n# Refunds\n\nRefunds take 14 days.")])
    assert len(chunks) == 1
    assert "All staff." in chunks[0].text and "Refunds take 14 days." in chunks[0].text


def test_one_sentence_longer_than_the_limit_is_split_by_words():
    text = " ".join(f"word{i}" for i in range(130))
    chunks = chunk_pages([(None, text)])
    assert [words(c.text) for c in chunks] == [50, 50, 30]


def test_nothing_is_lost():
    text = (
        "POLICY OVERVIEW\n"
        + " ".join(sentences(12))
        + "\n- first bullet item\n- second bullet item\n\n2.1 Final Notes\nThe end."
    )
    joined = " ".join(c.text for c in chunk_pages([(None, text)]))
    for word in text.split():
        assert word in joined


def test_empty_text_gives_no_chunks():
    assert chunk_pages([(None, "  \n\n ")]) == []
    assert chunk_pages([]) == []


def test_chunks_are_numbered_and_remember_their_page():
    pages = [(1, "# Intro\n\n" + " ".join(sentences(4))), (2, "# Details\n\n" + " ".join(sentences(4)))]
    chunks = chunk_pages(pages)
    assert [c.index for c in chunks] == list(range(len(chunks)))
    assert chunks[0].page == 1 and chunks[-1].page == 2


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        ("# Leave Policy", "Leave Policy"),
        ("## **Carry Over**", "Carry Over"),
        ("## Carry Over ##", "Carry Over"),
        ("# ###", None),
        ("REFUND POLICY", "REFUND POLICY"),
        ("2.1 Refund Eligibility", "2.1 Refund Eligibility"),
        ("Refund Eligibility", "Refund Eligibility"),
        ("Refunds are processed within 14 days.", None),
        ("1. Purpose", "1. Purpose"),
        ("3. How to Start a Return", "3. How to Start a Return"),
        ("1. Submit the form online", None),
        ("a) Annual Leave", None),
        ("Employees may carry over five unused days into the next calendar year", None),
        ("- Annual Leave", None),
        ("14", None),
    ],
)
def test_heading_detection(line, expected):
    assert is_heading(line) == expected


def test_a_huge_line_is_handled_at_once():
    # the first heading pattern took time that grew with the square of the line length:
    # a line like this one would have kept the server busy for hours
    line = "# " + "#" * 1_000_000 + "a"
    started = time.perf_counter()

    assert is_heading(line) is None
    assert len(chunk_pages([(None, line)])) == 1
    assert time.perf_counter() - started < 2


def test_table_rows_stay_on_their_own_lines():
    # A Google Doc is exported with Markdown tables. Joined into one paragraph like ordinary
    # lines, the rows run together and the columns can no longer be told apart.
    table = "| Type | Earned | Sick |\n| :---- | :---- | :---- |\n| Intern | 6 | 4 |\n| HR | 12 | 6 |"
    text = "Days of leave a year.\n\n" + table
    (chunk,) = chunk_pages([(None, text)])
    assert chunk.text.splitlines() == [
        "Days of leave a year.",
        "| Type | Earned | Sick |",  # the |----| line under the header is dropped: it has no words
        "Type: Intern | Earned: 6 | Sick: 4",  # each value sits next to the name of its column
        "Type: HR | Earned: 12 | Sick: 6",
    ]
    assert chunk.section == ""


def test_table_row_with_a_different_number_of_cells_is_left_as_it_is():
    (chunk,) = chunk_pages([(None, "| Type | Earned |\n| Intern | 6 | 4 |\n\n| A | B |\n| HR | INR |")])
    assert chunk.text.splitlines() == [
        "| Type | Earned |",
        "| Intern | 6 | 4 |",  # three cells under two column names: not guessed at
        "| A | B |",  # a blank line ends a table, so this is the header of a new one
        "A: HR | B: INR",  # all capitals, but a table row is never a heading
    ]
    assert chunk.section == ""


def test_a_long_column_name_is_not_copied_into_every_row():
    # The cells of the first row go into every row below it. A "name" of 5,000 characters above
    # 1,000 rows would turn a file of 20 KB into 5 MB of chunks.
    text = "\n".join(["| " + "x" * 5000 + " | Days |"] + ["| Intern | 6 |"] * 1000)
    chunks = chunk_pages([(None, text)])
    assert sum(len(c.text) for c in chunks) < 2 * len(text)
    assert chunks[-1].text.endswith("| Intern | 6 |")  # rows under such a header keep their own text


def test_naming_stops_once_it_has_added_too_much_to_one_document(monkeypatch):
    # Every named row is longer than the row it came from. The total is capped per document, so
    # a table of a million short rows cannot grow into many times the size of its file.
    monkeypatch.setattr(chunker, "_MAX_NAMING_CHARS", 100, raising=False)
    text = "\n".join(["| Employment type | Earned leave |"] + ["| Intern | 6 |"] * 40)
    lines = "\n".join(c.text for c in chunk_pages([(None, text)])).splitlines()
    assert lines[1] == "Employment type: Intern | Earned leave: 6"
    assert lines[-1] == "| Intern | 6 |"


def test_a_table_row_longer_than_a_chunk_is_cut_like_other_text():
    # one line of 2,000 cells: kept whole, it would be a single chunk eighty times the limit
    row = "| " + " | ".join(["cell"] * 2000) + " |"
    chunks = chunk_pages([(None, row)])
    assert max(words(c.text) for c in chunks) <= 50
    assert sum(c.text.count("cell") for c in chunks) >= 2000  # nothing is dropped


def test_a_row_that_naming_would_push_over_the_chunk_size_keeps_its_own_text():
    header = "| " + " | ".join(f"Column{i}" for i in range(20)) + " |"
    row = "| " + " | ".join(str(i) for i in range(20)) + " |"  # 41 words; with names it is 59
    chunks = chunk_pages([(None, header + "\n" + row)])
    assert max(words(c.text) for c in chunks) <= 50
    assert chunks[-1].text == row


def test_table_rows_with_nothing_in_them_are_left_out():
    # A line of just "|" is a row of one empty cell. Under a header with no name it is named to an
    # empty string. A piece with no words never fills a chunk, so the chunker went on recounting
    # every piece before it: time grew with the square of the number of such lines.
    text = "Days of leave.\n\n" + "|\n" * 300 + "\nAfter the table."
    (chunk,) = chunk_pages([(None, text)])
    assert chunk.text.splitlines() == ["Days of leave.", "|", "After the table."]


def test_number_rows_of_a_pdf_table_keep_their_lines_and_are_not_headings():
    # pypdf gives a table as one line per row. "G7, Tier 2 6400 1450" is short and capitalised, so
    # it passed for a heading: the table was cut off from its column header, and the text after
    # it was filed under a section named after a row.
    intro = (
        "Claims must be sent within thirty days with receipts, and the daily limits depend on grade and city."
    )
    rows = "Grade and city tier Hotel Meals\nG6, Tier 1 5950 1350\nG7, Tier 2 6400 1450"
    (chunk,) = chunk_pages([(1, f"{intro}\n{rows}\nAsk the travel desk about other grades.")])
    assert chunk.text.splitlines() == [
        f"{intro} Grade and city tier Hotel Meals",
        "G6, Tier 1 5950 1350",
        "G7, Tier 2 6400 1450",
        "Ask the travel desk about other grades.",
    ]
    assert chunk.section == ""
