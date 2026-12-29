"""Step 2 of processing: tidy the text without changing what it says."""

import re
import unicodedata
from collections import Counter

_MAX_WORD = 100


def clean(text: str) -> str:
    # NFKC folds look-alike characters into plain ones: the "fi" ligature becomes f + i,
    # a non-breaking space becomes a normal space
    text = unicodedata.normalize("NFKC", text)
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    # drop control and invisible characters (Unicode category C), keeping newlines and tabs
    text = "".join(ch for ch in text if ch in "\n\t" or unicodedata.category(ch)[0] != "C")
    text = re.sub(r"([a-z])-\n([a-z])", r"\1\2", text)  # "compli-\nance" -> "compliance"
    text = re.sub(r"[^\S\n]+", " ", text)  # runs of spaces and tabs -> one space
    text = re.sub(r" ?\n ?", "\n", text)  # no spaces around a line break
    text = re.sub(r"\n{3,}", "\n\n", text)  # at most one blank line
    # Chunks are measured in words. A megabyte with no space in it (a pasted key, a data blob)
    # would count as one word and make one enormous chunk, so a space goes in every 100 characters.
    text = re.sub(rf"(\S{{{_MAX_WORD}}})(?=\S)", r"\1 ", text)
    return text.strip()


_PAGE_NUMBER = re.compile(r"page \d+(?: of \d+)?", re.IGNORECASE)


def strip_repeated_lines(pages: list[str]) -> list[str]:
    """Drop page-number lines, and lines that repeat on most pages of a PDF (headers and footers)."""
    pages = [
        "\n".join(line for line in page.splitlines() if not _PAGE_NUMBER.fullmatch(line.strip()))
        for page in pages
    ]
    if len(pages) < 3:  # too few pages to tell a running header from ordinary text
        return pages

    def key(line: str) -> str:
        # digits become '#', so "Page 1 of 9" and "Page 2 of 9" count as the same line
        return re.sub(r"\d+", "#", line.strip().lower())

    counts = Counter()
    for page in pages:
        counts.update({key(line) for line in page.splitlines() if line.strip() and len(line) <= 80})
    repeated = {k for k, n in counts.items() if n >= max(3, 0.6 * len(pages))}
    return ["\n".join(line for line in page.splitlines() if key(line) not in repeated) for page in pages]
