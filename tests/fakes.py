"""Stand-ins for the outside world, so the tests need no Google account and no OpenSearch."""

from datetime import UTC, datetime

import httpx

from app.connectors.gdrive import DriveClient
from app.filetypes import FILE_TYPES, FOLDER, GOOGLE_DOC
from app.search.store import Hit, StoreError


def drive_json(file_id, name, mime, modified="2026-01-01T00:00:00.000Z", **extra):
    """One file the way Drive's list call describes it."""
    return {"id": file_id, "name": name, "mimeType": mime, "modifiedTime": modified, **extra}


class FakeDrive:
    """A pretend Google Drive that answers the three calls the connector makes."""

    def __init__(self):
        self.meta: dict[str, dict] = {}
        self.content: dict[str, bytes] = {}
        self.parent: dict[str, str] = {}  # id -> the sub-folder it is in; absent means the top folder
        self.downloads: list[str] = []  # ids, in the order they were downloaded

    def add(self, file_id, name, mime, data: bytes, modified="2026-01-01T00:00:00.000Z", folder=None):
        self.meta[file_id] = drive_json(file_id, name, mime, modified, size=str(len(data)))
        self.content[file_id] = data
        if folder:
            self.parent[file_id] = folder

    def add_folder(self, folder_id, name, folder=None):
        self.meta[folder_id] = drive_json(folder_id, name, FOLDER)
        if folder:
            self.parent[folder_id] = folder

    def remove(self, file_id):
        del self.meta[file_id], self.content[file_id]

    def handler(self, request: httpx.Request) -> httpx.Response:
        parts = request.url.path.removeprefix("/drive/v3/files").strip("/").split("/")
        if parts == [""]:
            asked = request.url.params["q"].split("'")[1]
            inside = asked if asked in self.meta else None  # any other id is the top folder
            files = [meta for file_id, meta in self.meta.items() if self.parent.get(file_id) == inside]
            return httpx.Response(200, json={"files": files})
        file_id = parts[0]
        if file_id not in self.content:
            return httpx.Response(404, json={"error": {"message": f"File not found: {file_id}"}})
        exporting = parts[1:] == ["export"]
        if exporting != (self.meta[file_id]["mimeType"] == GOOGLE_DOC):
            return httpx.Response(400, json={"error": {"message": "wrong call for this file type"}})
        self.downloads.append(file_id)
        return httpx.Response(200, content=self.content[file_id])

    def client(self) -> DriveClient:
        return DriveClient(transport=httpx.MockTransport(self.handler))


class FakeStore:
    """ChunkStore kept in memory, with the same methods. tests/test_store.py runs one set of tests
    against both, which is what keeps this stand-in honest."""

    def __init__(self):
        self.dim = None
        self.docs: dict[str, dict] = {}
        self.chunks: dict[str, list[dict]] = {}

    def ping(self) -> bool:
        return True

    def ensure_indices(self, dim: int) -> None:
        if self.dim not in (None, dim):
            raise StoreError(f"The index holds vectors of {self.dim} numbers, not {dim}.")
        self.dim = dim

    def reset(self, dim: int) -> None:
        self.docs, self.chunks, self.dim = {}, {}, dim

    def replace_document(self, doc: dict, chunks: list[dict]) -> None:
        self.docs[doc["doc_id"]] = doc
        self.chunks[doc["doc_id"]] = list(chunks)

    def delete_document(self, doc_id: str) -> None:
        self.docs.pop(doc_id, None)
        self.chunks.pop(doc_id, None)

    def list_documents(self) -> list[dict]:
        return sorted(self.docs.values(), key=lambda d: d["file_name"].lower())

    def document_states(self) -> dict[str, str]:
        return {d["doc_id"]: d["fingerprint"] for d in self.docs.values()}

    def search(self, vector: list[float], k: int, filters: dict | None = None) -> list[Hit]:
        hits = []
        for chunk in (c for chunks in self.chunks.values() for c in chunks):
            if not _matches(chunk, filters or {}):
                continue
            cosine = sum(a * b for a, b in zip(vector, chunk["embedding"], strict=True))
            hits.append(Hit(cosine, {key: v for key, v in chunk.items() if key != "embedding"}))
        return sorted(hits, key=lambda h: -h.score)[:k]


def _utc(moment: str) -> datetime:
    parsed = datetime.fromisoformat(moment)
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def _matches(chunk: dict, filters: dict) -> bool:
    """The same four filters ChunkStore turns into an OpenSearch query."""
    if "file_name" in filters and chunk["file_name"].lower() != filters["file_name"].lower():
        return False
    if "doc_id" in filters and chunk["doc_id"] != filters["doc_id"]:
        return False
    if "file_type" in filters and chunk["mime_type"] not in FILE_TYPES[filters["file_type"]]:
        return False
    after = filters.get("modified_after")
    return not after or _utc(chunk["modified_time"]) > _utc(after)


def make_pdf(pages: list[str]) -> bytes:
    """A tiny but valid PDF with one block of text per page. Lines are split on newlines."""

    def esc(s: str) -> str:
        return s.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")

    kids = " ".join(f"{4 + 2 * i} 0 R" for i in range(len(pages)))
    objs = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        f"<< /Type /Pages /Kids [{kids}] /Count {len(pages)} >>",
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    for i, text in enumerate(pages):
        stream = (
            "BT /F1 12 Tf 14 TL 72 720 Td " + " T* ".join(f"({esc(x)}) Tj" for x in text.split("\n")) + " ET"
        )
        objs.append(
            "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            f"/Resources << /Font << /F1 3 0 R >> >> /Contents {5 + 2 * i} 0 R >>"
        )
        objs.append(f"<< /Length {len(stream)} >>\nstream\n{stream}\nendstream")
    out, offsets = b"%PDF-1.4\n", []
    for number, body in enumerate(objs, start=1):
        offsets.append(len(out))
        out += f"{number} 0 obj\n{body}\nendobj\n".encode("latin-1")
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode()
    out += b"".join(f"{o:010d} 00000 n \n".encode() for o in offsets)
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return out


def make_docx(
    paragraphs: list[tuple[str | None, str]],
    extra_xml: str = "",
    encoding: str = "utf-8",
    compression: int = 0,
) -> bytes:
    """A minimal .docx: (style, text) pairs, where style is None, 'Heading1', 'Title' or 'list'.

    `compression` is a zipfile constant; 0 is ZIP_STORED.
    """
    import io
    import zipfile

    ns = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    body = ""
    for style, text in paragraphs:
        props = ""
        if style == "list":
            props = '<w:pPr><w:numPr><w:numId w:val="1"/></w:numPr></w:pPr>'
        elif style:
            props = f'<w:pPr><w:pStyle w:val="{style}"/></w:pPr>'
        body += f"<w:p>{props}<w:r><w:t>{text}</w:t></w:r></w:p>"
    xml = f'<?xml version="1.0"?>{extra_xml}<w:document xmlns:w="{ns}"><w:body>{body}</w:body></w:document>'
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression) as z:
        z.writestr("word/document.xml", xml.encode(encoding))
    return buffer.getvalue()
