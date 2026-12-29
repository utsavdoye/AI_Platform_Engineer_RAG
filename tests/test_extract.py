"""FR-02: turning file bytes into text."""

import pytest

from app.filetypes import DOCX, GOOGLE_DOC, MARKDOWN, PDF, TEXT
from app.processing.extract import ExtractionError, extract
from tests.fakes import make_docx, make_pdf


def test_text_file_loses_its_byte_order_mark():
    assert extract(b"\xef\xbb\xbfRefunds take 14 days.", TEXT) == [(None, "Refunds take 14 days.")]


def test_text_file_that_is_not_utf8_is_still_read():
    assert extract("caf\xe9 policy".encode("cp1252"), TEXT) == [(None, "café policy")]


def test_google_doc_export_and_markdown_keep_their_headings():
    md = b"# Leave Policy\n\nEmployees get 18 days."
    assert extract(md, GOOGLE_DOC) == [(None, md.decode())]
    assert extract(md, MARKDOWN) == [(None, md.decode())]


def test_pdf_text_comes_back_page_by_page():
    pages = extract(make_pdf(["Refund Policy\nRefunds take 14 days.", "Contact support."]), PDF)
    assert [number for number, _ in pages] == [1, 2]
    assert "Refunds take 14 days." in pages[0][1]
    assert "Contact support." in pages[1][1]


def test_pdf_without_text_fails_with_a_reason():
    with pytest.raises(ExtractionError, match="no text layer"):
        extract(make_pdf([""]), PDF)


def test_bytes_that_are_not_a_pdf_fail_with_a_reason():
    with pytest.raises(ExtractionError, match="PDF"):
        extract(b"this is not a pdf", PDF)


def test_docx_paragraphs_come_in_order_with_headings_and_lists_marked():
    data = make_docx(
        [
            ("Title", "Compliance Policy"),
            ("Heading2", "Gifts"),
            (None, "Gifts over $50 are declined."),
            ("list", "Report it"),
        ]
    )
    ((page, text),) = extract(data, DOCX)
    assert page is None
    assert text == "# Compliance Policy\n\n## Gifts\n\nGifts over $50 are declined.\n\n- Report it"


def test_docx_with_a_dtd_is_refused():
    bomb = '<!DOCTYPE x [<!ENTITY a "aaaa">]>'
    with pytest.raises(ExtractionError, match="DTD"):
        extract(make_docx([(None, "hello")], extra_xml=bomb), DOCX)


def test_bytes_that_are_not_a_docx_fail_with_a_reason():
    with pytest.raises(ExtractionError, match="docx"):
        extract(b"plain bytes", DOCX)


def test_unknown_file_type_is_refused():
    with pytest.raises(ExtractionError, match="unsupported"):
        extract(b"...", "image/png")
