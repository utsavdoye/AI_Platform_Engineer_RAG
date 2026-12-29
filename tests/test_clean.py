"""FR-02: cleaning and normalising extracted text."""

from app.processing.clean import clean, strip_repeated_lines


def test_ligatures_and_odd_spaces_become_plain_characters():
    assert clean("The ﬁnal\u00a0oﬃce policy") == "The final office policy"


def test_invisible_and_control_characters_are_removed():
    assert clean("re\u200bfund\x00 pol\u00adicy\x0c") == "refund policy"


def test_a_word_hyphenated_across_a_line_break_is_rejoined():
    assert clean("our compli-\nance rules") == "our compliance rules"


def test_whitespace_is_collapsed_but_paragraph_breaks_survive():
    assert clean("one   two\t three  \r\n\r\n\n\n  four ") == "one two three\n\nfour"


def test_a_very_long_run_without_spaces_is_broken_into_pieces():
    blob = "A1b2" * 100_000  # 400,000 characters, no space

    words = clean("Normal words first. " + blob).split()

    assert max(map(len, words)) == 100
    assert "".join(words[3:]) == blob  # nothing was lost, only spaces were added
    assert clean("https://example.com/a-normal-link") == "https://example.com/a-normal-link"


def test_lines_repeating_on_most_pages_are_dropped():
    pages = [
        "Acme Confidential\nRefunds take 14 days.\nPage 1 of 3",
        "Acme Confidential\nReturns need a receipt.\nPage 2 of 3",
        "Acme Confidential\nContact support.\nPage 3 of 3",
    ]
    assert strip_repeated_lines(pages) == [
        "Refunds take 14 days.",
        "Returns need a receipt.",
        "Contact support.",
    ]


def test_short_documents_are_left_alone():
    pages = ["Same line\nA", "Same line\nB"]
    assert strip_repeated_lines(pages) == pages


def test_page_number_lines_are_dropped_even_from_a_one_page_file():
    pages = ["Refunds are paid within 14 days.\nPage 1 of 1", "See page 4 for details.\npage 2"]

    assert strip_repeated_lines(pages) == ["Refunds are paid within 14 days.", "See page 4 for details."]
