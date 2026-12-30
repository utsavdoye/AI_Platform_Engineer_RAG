"""Step 3 of processing: cut clean text into chunks.

A chunk is what gets embedded and what the LLM later reads, so it should be one readable piece of
text about one thing. The rules:

1. Whole sentences are packed together until the next one would pass CHUNK_MAX_WORDS.
2. The next chunk repeats the last sentences of the previous one (up to CHUNK_OVERLAP_WORDS), so a
   fact that sits on the border is still found.
3. A heading starts a new chunk and gives the chunk its section name.
4. Nothing is dropped. A heading we wrongly detect only mislabels a section.
"""

import re
from dataclasses import dataclass, replace

from app import config as C
from app.processing.extract import Page


@dataclass
class Chunk:
    text: str
    section: str  # the heading this chunk sits under, "" before the first heading
    page: int | None  # PDFs only
    index: int  # position in the document, starting at 0


@dataclass
class _Unit:
    """The smallest piece we never cut: a sentence, a heading or a table row. Never empty."""

    text: str
    page: int | None
    section: str
    heading: bool = False
    new_line: bool = False  # first sentence of a paragraph, so it starts on its own line
    repeat: bool = False  # copied from the previous chunk as overlap


_MD_HEADING = re.compile(r"^#{1,6}\s+(.+)$")
_MAX_HEADING_CHARS = 200  # no real heading is longer than this
_BULLET = re.compile(r"^(?:[-*•–]|\(?[a-z0-9]{1,2}[.)])\s")
_NUMBERING = re.compile(r"^\d+(?:\.\d+)*[.)]?\s+")
_TABLE_RULE = re.compile(r"\|[\s:|-]+")  # the "| --- | --- |" line under a Markdown table's header
_MAX_COLUMN_NAME_CHARS = 60  # a longer cell in the first row is a sentence, not a column name
_MAX_NAMING_CHARS = 1_000_000  # the most that naming table rows may add to one document
# a sentence ends at . ! or ? followed by a space and a capital letter, digit or opening quote
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+(?=[\"'(\[]?[A-Z0-9])")


def is_heading(line: str) -> str | None:
    """The heading text if this line looks like a heading, otherwise None.

    Markdown headings are certain (Google Docs and Word files arrive with them). For PDFs and text
    files we guess: a short line with no closing punctuation, written in capitals or Title Case.
    """
    if len(line) > _MAX_HEADING_CHARS:
        # also keeps the checks below cheap: a document can hold one line of several megabytes
        return None
    markdown = _MD_HEADING.match(line)
    if markdown:
        # "## Title ##" is a heading too, so closing '#' marks are dropped
        return markdown.group(1).rstrip("# \t").strip("*_ ") or None
    words = _NUMBERING.sub("", line).split()
    numbered = bool(_NUMBERING.match(line))
    # "1. Purpose" can be a heading or a list item, so a numbered line goes on to the Title Case
    # check below. Lines that start with a dash or a letter ("- item", "a) item") are list items.
    if _BULLET.match(line) and not numbered:
        return None
    if not words or len(words) > 8 or len(line) > 70 or line[-1] in ".,;:!?":
        return None
    if not any(ch.isalpha() for ch in line):
        return None
    if line == line.upper() and sum(ch.isalpha() for ch in line) >= 3:
        return line
    # Title Case: every longer word starts with a capital ("Refund Eligibility", not "Submit the form")
    if all(w[0].isupper() or w[0].isdigit() for w in words if len(w) > 3) and words[0][0].isupper():
        if numbered or len(words) <= 6:
            return line
    return None


def _is_table_row(line: str) -> bool:
    """A line cut from a table: a Markdown row, or a line that is mostly numbers.

    pypdf gives a table as one line per row, such as "G7, Tier 2 6400 1450 1020". That line is short
    and capitalised, so without this check it passes for a heading.
    """
    words = line.split()
    if len(words) > C.CHUNK_MAX_WORDS:
        # A row is never cut, so one longer than a whole chunk is not treated as a row: it goes
        # the way of ordinary text, which is cut by word count.
        return False
    if line.startswith("|"):  # from a Google Doc or a Word table
        return True
    if len(line) > _MAX_HEADING_CHARS:
        return False
    numbers = sum(w.replace(",", "").replace(".", "").strip("%()+-").isdigit() for w in words)
    return numbers >= 2 and numbers * 2 >= len(words)


def _named_cells(row: str, header: list[str]) -> tuple[str, list[str]]:
    """A Markdown table row with each value next to its column name: "Type: Intern | Earned: 6".

    "| Intern | 6 | 4 |" does not say what its numbers are, and a small model reads the wrong
    column. The first row of a table names the columns: it is kept as it is and returned as the
    header for the rows after it.
    """
    cells = [cell.strip() for cell in row.strip("|").split("|")]
    if not header:
        return row, cells
    if len(cells) != len(header):  # a merged cell or a stray '|': better left alone than mislabelled
        return row, header
    if any(len(name) > _MAX_COLUMN_NAME_CHARS for name in header):
        # every name is written into every row, so a long one would multiply the size of the table
        return row, header
    named = [f"{name}: {cell}" if name else cell for name, cell in zip(header, cells, strict=True)]
    return " | ".join(named), header


def _sentences(text: str) -> list[str]:
    out = []
    for sentence in _SENTENCE_END.split(text):
        words = sentence.split()
        # a "sentence" longer than a whole chunk (a table, a run-on) is cut by word count
        for start in range(0, len(words), C.CHUNK_MAX_WORDS):
            out.append(" ".join(words[start : start + C.CHUNK_MAX_WORDS]))
    return out


def _units(pages: list[Page]) -> list[_Unit]:
    """Walk the lines and turn them into headings and sentences, remembering page and section."""
    units: list[_Unit] = []
    section = ""

    def close(paragraph: list[str], page: int | None) -> None:
        for i, sentence in enumerate(_sentences(" ".join(paragraph))):
            units.append(_Unit(sentence, page, section, new_line=i == 0))
        paragraph.clear()

    header: list[str] = []  # the column names of the Markdown table being read
    added = 0  # characters that naming table rows has added to this document so far
    for page, text in pages:
        paragraph: list[str] = []
        for line in text.split("\n"):
            line = line.strip()
            row = _is_table_row(line)
            heading = is_heading(line) if line and not row else None
            if not line.startswith("|"):
                header = []  # a Markdown table ends at the first line that is not one of its rows
            if not line:
                close(paragraph, page)
            elif row:
                # Each row keeps its own line. Joined like ordinary lines, the rows run together
                # and the columns can no longer be told apart.
                close(paragraph, page)
                if _TABLE_RULE.fullmatch(line):
                    continue
                # A named row is longer than the row it came from. Past _MAX_NAMING_CHARS the
                # remaining rows keep their own text, so a table of very many short rows
                # cannot grow into many times the size of its file.
                if line.startswith("|") and added <= _MAX_NAMING_CHARS:
                    named, header = _named_cells(line, header)
                    if len(named.split()) <= C.CHUNK_MAX_WORDS:  # else the names make it too long
                        added += len(named) - len(line)
                        line = named
                if not line:
                    # Empty cells under columns with no name: nothing is left of the row. It is
                    # left out, because chunk_pages counts words to know when a chunk is full and
                    # a piece with no words would never fill one.
                    continue
                units.append(_Unit(line, page, section, new_line=True))
            elif heading:
                close(paragraph, page)
                section = heading
                units.append(_Unit(heading, page, section, heading=True))
            else:
                if _BULLET.match(line):  # each list item is its own paragraph
                    close(paragraph, page)
                paragraph.append(line)  # other lines are joined: PDFs break lines mid-sentence
        close(paragraph, page)
    return units


def _words(units: list[_Unit]) -> int:
    return sum(len(u.text.split()) for u in units)


def chunk_pages(pages: list[Page]) -> list[Chunk]:
    chunks: list[Chunk] = []
    current: list[_Unit] = []

    def emit(keep_overlap: bool) -> None:
        fresh = [u for u in current if not u.repeat]
        if not fresh:  # only overlap left over: there is nothing new to say
            current.clear()
            return
        text = "".join(("\n" if u.new_line or u.heading else " ") + u.text for u in current).strip()
        first = next((u for u in fresh if not u.heading), fresh[0])
        chunks.append(Chunk(text, first.section, first.page, len(chunks)))
        tail: list[_Unit] = []
        if keep_overlap:
            for u in reversed(current):
                if u.heading or _words(tail) + _words([u]) > C.CHUNK_OVERLAP_WORDS:
                    break
                tail.insert(0, replace(u, repeat=True))
        current[:] = tail

    for unit in _units(pages):
        if _words(current) + _words([unit]) > C.CHUNK_MAX_WORDS:
            emit(keep_overlap=True)
            if _words(current) + _words([unit]) > C.CHUNK_MAX_WORDS:
                current.clear()  # the overlap does not fit next to this unit
        if unit.heading:
            body = _words([u for u in current if not u.repeat and not u.heading])
            if body >= C.CHUNK_MIN_WORDS:
                emit(keep_overlap=False)  # a new section starts clean, with no overlap
            elif body == 0:
                current[:] = [u for u in current if not u.repeat]
            # otherwise the section so far is tiny: keep it together with the next one
        current.append(unit)
    emit(keep_overlap=False)
    return chunks
