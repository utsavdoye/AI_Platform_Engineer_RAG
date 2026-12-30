"""Step 1 of processing: file bytes in, text out. One small reader per file type."""

import io
import zipfile
from xml.etree import ElementTree

from app.filetypes import DOCX, GOOGLE_DOC, MARKDOWN, MARKDOWN_OLD, PDF, TEXT

Page = tuple[int | None, str]  # (page number, text). Only PDFs have page numbers.

_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"  # Word's XML namespace
_MAX_DOCX_XML = 50 * 1024 * 1024  # refuse a .docx whose text part unzips to more than this
# Every XML element becomes an object in memory, far larger than its few bytes of text. A thousand
# pages of real writing stay under this; a file made of millions of empty elements does not.
_MAX_DOCX_TAGS = 1_000_000
# A small PDF can be built to unpack into a huge one. Real documents stay far below both limits.
_MAX_PDF_PAGES = 5000
_MAX_PDF_CHARS = 20_000_000  # about three million words


class ExtractionError(Exception):
    """The file could not be turned into text. The message goes into the sync report."""


def extract(data: bytes, mime_type: str) -> list[Page]:
    if mime_type == PDF:
        return _pdf(data)
    if mime_type == DOCX:
        return [(None, _docx(data))]
    if mime_type in (GOOGLE_DOC, TEXT, MARKDOWN, MARKDOWN_OLD):
        # a Google Doc arrives already exported as Markdown, so it is plain text by now
        return [(None, _text(data))]
    raise ExtractionError(f"unsupported file type: {mime_type}")


def _text(data: bytes) -> str:
    try:
        return data.decode("utf-8-sig")  # "-sig" also drops the invisible mark some editors add
    except UnicodeDecodeError:
        return data.decode("cp1252", errors="replace")  # older Windows text files


def _pdf(data: bytes) -> list[Page]:
    from pypdf import PdfReader
    from pypdf.errors import PyPdfError

    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted and not reader.decrypt(""):
            raise ExtractionError("the PDF is password-protected")
        if len(reader.pages) > _MAX_PDF_PAGES:
            raise ExtractionError(f"the PDF has more than {_MAX_PDF_PAGES} pages")
        pages, total = [], 0
        for number, page in enumerate(reader.pages, start=1):
            text = page.extract_text() or ""
            total += len(text)
            if total > _MAX_PDF_CHARS:
                raise ExtractionError("the PDF holds more text than the service accepts")
            pages.append((number, text))
    except PyPdfError as e:
        raise ExtractionError(f"not a readable PDF: {e}") from e
    if not any(text.strip() for _, text in pages):
        raise ExtractionError("the PDF has no text layer (probably a scan); OCR is not supported")
    return pages


def _blocks(root):
    """Paragraphs and table rows that are not inside another one, in document order.

    A text box is a paragraph inside a paragraph, and a table cell holds paragraphs. Their text is
    read with the paragraph or row around them, so every element is visited once however deep a
    file nests them.
    """
    stack = [root]
    while stack:
        node = stack.pop()
        if node.tag in (f"{_W}p", f"{_W}tr"):
            yield node
        else:
            stack.extend(reversed(node))


def _docx_text(node) -> str:
    parts = []
    for child in node.iter():
        if child.tag == f"{_W}t":
            parts.append(child.text or "")
        elif child.tag in (f"{_W}tab", f"{_W}p"):  # a paragraph inside a cell or a text box starts a new word
            parts.append(" ")
        elif child.tag == f"{_W}br":
            parts.append("\n")
    return "".join(parts).strip()


def _docx(data: bytes) -> str:
    """A .docx is a zip file. The text is in word/document.xml as paragraphs (w:p) of runs (w:t)."""
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            info = z.getinfo("word/document.xml")
            if info.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
                # Word only uses these two, and the others cannot be told to stop after N bytes
                raise ExtractionError("the .docx uses a compression method Word never writes")
            # The size written in the zip is whatever its author typed, so the real bytes are
            # counted instead: unzipping stops one byte past the limit.
            with z.open(info) as part:
                raw = part.read(_MAX_DOCX_XML + 1)
        if len(raw) > _MAX_DOCX_XML:
            raise ExtractionError("the .docx is too large when unzipped")
        # Word writes UTF-8. Decoding here means the DTD check below reads the same characters
        # as the parser (a UTF-16 file would otherwise slip a DTD past a search for plain bytes).
        xml = raw.decode("utf-8-sig")
    except (zipfile.BadZipFile, KeyError, UnicodeDecodeError) as e:
        raise ExtractionError("not a readable .docx file") from e
    if "<!DOCTYPE" in xml or "<!ENTITY" in xml:
        # Word never writes a DTD. One here means a crafted file built to exhaust memory.
        raise ExtractionError("the .docx contains a DTD and was refused")
    if xml.count("<") > _MAX_DOCX_TAGS:
        raise ExtractionError("the .docx has more elements than the service accepts")
    try:
        root = ElementTree.fromstring(xml)  # noqa: S314 - DTDs are refused just above
    except ElementTree.ParseError as e:
        raise ExtractionError("not a readable .docx file") from e

    paragraphs = []
    table: list[str] = []  # the rows of the table being read

    def end_table() -> None:
        # Joined once here. Adding each row to the text so far copies the whole table per row.
        if table:
            paragraphs.append("\n".join(table))  # the rows of one table stay together
            table.clear()

    for p in _blocks(root):
        if p.tag == f"{_W}tr":
            # A row becomes one line of a Markdown table, the form a Google Doc is exported in.
            # Cell by cell, "Intern 6 4" would lose which number belongs to which column.
            cells = [_docx_text(cell).replace("\n", " ") for cell in p.findall(f"{_W}tc")]
            if any(cells):
                table.append("| " + " | ".join(cells) + " |")
            continue
        end_table()
        text = _docx_text(p)
        if not text:
            continue
        # Mark headings and list items the Markdown way, so every file type looks alike downstream
        style = p.find(f"{_W}pPr/{_W}pStyle")
        name = style.get(f"{_W}val", "") if style is not None else ""
        if name == "Title":
            text = "# " + text
        elif name.startswith("Heading") and name[-1] in "123456789":
            text = "#" * int(name[-1]) + " " + text
        elif p.find(f"{_W}pPr/{_W}numPr") is not None:
            text = "- " + text
        paragraphs.append(text)
    end_table()
    return "\n\n".join(paragraphs)
