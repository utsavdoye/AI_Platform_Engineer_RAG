"""FR-02: turning file bytes into text."""

import io
import time
import tracemalloc
import zipfile

import pytest

from app.filetypes import DOCX, GOOGLE_DOC, MARKDOWN, PDF, TEXT
from app.processing import extract as extract_module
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


def test_pdf_with_too_many_pages_or_too_much_text_is_refused(monkeypatch):
    pdf = make_pdf(["Page one.", "Page two.", "Page three."])
    monkeypatch.setattr(extract_module, "_MAX_PDF_PAGES", 2)
    with pytest.raises(ExtractionError, match="more than 2 pages"):
        extract(pdf, PDF)

    monkeypatch.setattr(extract_module, "_MAX_PDF_PAGES", 3)
    monkeypatch.setattr(extract_module, "_MAX_PDF_CHARS", 12)
    with pytest.raises(ExtractionError, match="more text"):
        extract(pdf, PDF)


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


def test_docx_with_a_dtd_in_utf16_is_refused_too():
    # in UTF-16 every letter is two bytes, so a search for the plain bytes "<!DOCTYPE" finds nothing
    bomb = '<!DOCTYPE x [<!ENTITY a "aaaa">]>'
    with pytest.raises(ExtractionError, match="not a readable"):
        extract(make_docx([(None, "hello")], extra_xml=bomb, encoding="utf-16"), DOCX)


def test_docx_text_part_over_the_limit_is_refused(monkeypatch):
    monkeypatch.setattr(extract_module, "_MAX_DOCX_XML", 1000)
    with pytest.raises(ExtractionError, match="too large"):
        extract(make_docx([(None, "word " * 500)], compression=zipfile.ZIP_DEFLATED), DOCX)


def test_docx_that_lies_about_its_size_is_not_unzipped_in_full(monkeypatch):
    monkeypatch.setattr(extract_module, "_MAX_DOCX_XML", 1000)
    data = bytearray(make_docx([(None, "a" * 20_000_000)], compression=zipfile.ZIP_DEFLATED))
    # the zip's list of contents sits at the end; the unzipped size is 24 bytes into the entry
    entry = data.rindex(b"PK\x01\x02")
    data[entry + 24 : entry + 28] = (10).to_bytes(4, "little")  # "this part is 10 bytes long"

    tracemalloc.start()
    with pytest.raises(ExtractionError):
        extract(bytes(data), DOCX)
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    assert peak < 2_000_000  # the 20 MB inside were never unpacked


@pytest.mark.parametrize("method", [zipfile.ZIP_BZIP2, zipfile.ZIP_LZMA])
def test_docx_with_an_unusual_compression_method_is_refused(method):
    with pytest.raises(ExtractionError, match="compression"):
        extract(make_docx([(None, "hello")], compression=method), DOCX)


def test_docx_made_of_too_many_elements_is_refused(monkeypatch):
    data = make_docx([(None, "one"), (None, "two"), (None, "three")])
    assert extract(data, DOCX) == [(None, "one\n\ntwo\n\nthree")]

    monkeypatch.setattr(extract_module, "_MAX_DOCX_TAGS", 10)
    with pytest.raises(ExtractionError, match="more elements"):
        extract(data, DOCX)


def docx_with_body(body: str) -> bytes:
    """A .docx whose body is the given WordprocessingML, for shapes make_docx cannot build."""
    ns = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as z:
        z.writestr("word/document.xml", f'<w:document xmlns:w="{ns}"><w:body>{body}</w:body></w:document>')
    return buffer.getvalue()


def test_docx_paragraph_inside_a_paragraph_is_read_once():
    # A text box is a paragraph inside a paragraph. Each level used to be read again for every
    # level above it, so a file nested thousands deep cost its size squared in time and memory.
    depth = 200
    body = "<w:p><w:r><w:t>box </w:t></w:r>" * depth + "</w:p>" * depth
    ((_, text),) = extract(docx_with_body(body), DOCX)
    assert text.count("box") == depth


def test_docx_table_is_read_row_by_row():
    # In the file every cell is a paragraph. Read one after another, "Intern 6 4" no longer says
    # which number belongs to which column, and the model answers from the wrong one.
    def p(text):
        return f"<w:p><w:r><w:t>{text}</w:t></w:r></w:p>"

    def row(*cells):
        return "<w:tr>" + "".join(f"<w:tc>{p(cell)}</w:tc>" for cell in cells) + "</w:tr>"

    table = "<w:tbl>" + row("Type", "Earned", "Sick") + row("Intern", "6", "4") + "</w:tbl>"
    ((_, text),) = extract(docx_with_body(p("Days of leave") + table + p("After the table.")), DOCX)
    assert text == "Days of leave\n\n| Type | Earned | Sick |\n| Intern | 6 | 4 |\n\nAfter the table."


def test_a_docx_table_of_many_rows_is_read_in_one_pass():
    # Adding each row to the text of the table so far copies the whole table once per row:
    # these 40,000 rows took 11 seconds. The rows are collected and joined once instead.
    row = "<w:tr><w:tc><w:p><w:r><w:t>" + "x" * 500 + "</w:t></w:r></w:p></w:tc></w:tr>"
    data = docx_with_body("<w:tbl>" + row * 40_000 + "</w:tbl>")
    started = time.perf_counter()
    ((_, text),) = extract(data, DOCX)
    assert time.perf_counter() - started < 5
    assert text.count("\n") == 39_999


def test_docx_with_an_odd_heading_style_name_is_read_as_plain_text():
    # "²".isdigit() is True but int("²") fails: this style name used to crash the reader
    ((_, text),) = extract(make_docx([("Heading²", "Gifts")]), DOCX)
    assert text == "Gifts"


def test_bytes_that_are_not_a_docx_fail_with_a_reason():
    with pytest.raises(ExtractionError, match="docx"):
        extract(b"plain bytes", DOCX)


def test_unknown_file_type_is_refused():
    with pytest.raises(ExtractionError, match="unsupported"):
        extract(b"...", "image/png")
