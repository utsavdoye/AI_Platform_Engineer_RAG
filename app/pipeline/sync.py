"""The sync pipeline. For each new or changed file in the Drive folder:

    download -> extract text -> clean -> chunk -> embed -> store

A file that has not changed since the last sync is skipped, and a file that is gone from Drive is
removed from the index. One file failing is written into the report and the rest carry on.
"""

import asyncio
import logging
import shutil
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from app import config as C
from app.connectors.gdrive import DriveClient, DriveError, DriveFile
from app.embedding import embedder
from app.filetypes import EXTENSIONS
from app.processing.chunker import chunk_pages
from app.processing.clean import clean, strip_repeated_lines
from app.processing.extract import ExtractionError, extract
from app.search.store import ChunkStore, StoreError

log = logging.getLogger(__name__)


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


@dataclass
class SyncJob:
    """One run of the pipeline. This is also the report the API sends back."""

    id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    status: str = "running"  # running, completed or failed
    started_at: str = field(default_factory=_now)
    finished_at: str | None = None
    found: int = 0  # supported files seen in Drive
    skipped_folders: list[str] = field(default_factory=list)  # left out by GDRIVE_EXCLUDE_FOLDERS
    indexed: int = 0
    skipped: int = 0  # unchanged since the last sync, so not downloaded again
    deleted: int = 0  # gone from Drive, so removed from the index
    failed: int = 0
    errors: list[dict] = field(default_factory=list)  # one {"file_name", "reason"} per failed file
    error: str | None = None  # why the whole run stopped, if it did


def build_chunks(f: DriveFile, data: bytes) -> list[dict]:
    """The bytes of one file -> its chunks, each with text, vector and metadata, ready to store."""
    pages = extract(data, f.mime_type)
    texts = strip_repeated_lines([text for _, text in pages])
    chunks = chunk_pages([(number, clean(text)) for (number, _), text in zip(pages, texts, strict=True)])
    if not chunks:
        raise ExtractionError("the file has no text")
    # The file name and section are put in front of the text that gets embedded, so a question
    # that names the document ("refund policy") lands on its chunks. The stored text is unchanged.
    headed = ["\n".join([" | ".join(filter(None, [f.name, c.section])), c.text]) for c in chunks]
    vectors = embedder.embed_documents(headed)
    return [
        {
            "chunk_text": c.text,
            "embedding": vector,
            "doc_id": f.id,
            "file_name": f.name,
            "source": "gdrive",
            "mime_type": f.mime_type,
            "section": c.section,
            "page": c.page,
            "chunk_index": c.index,
            "modified_time": f.modified_time or None,
            "web_link": f.web_link,
        }
        for c, vector in zip(chunks, vectors, strict=True)
    ]


def _save(f: DriveFile, data: bytes) -> None:
    """Keep a local copy of the file. download() has already checked that the id is a plain id."""
    folder = Path(C.DATA_DIR) / "documents"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{f.id}{EXTENSIONS[f.mime_type]}").write_bytes(data)


def _remove_saved(doc_id: str) -> None:
    # The id comes back from the index, so it is only compared with file names. Putting it into
    # a path or a glob pattern would let a planted id such as "../../x" reach other folders.
    for copy in (Path(C.DATA_DIR) / "documents").glob("*"):
        if copy.stem == doc_id:
            copy.unlink()


async def _sync_file(job: SyncJob, drive: DriveClient, store: ChunkStore, f: DriveFile) -> None:
    try:
        data = await drive.download(f)
        _save(f, data)
        # extracting and embedding are heavy CPU work, so they run in a worker thread
        # and the server keeps answering other requests meanwhile
        chunks = await asyncio.to_thread(build_chunks, f, data)
        record = {
            "doc_id": f.id,
            "file_name": f.name,
            "mime_type": f.mime_type,
            "modified_time": f.modified_time or None,
            "fingerprint": f.fingerprint,
            "chunk_count": len(chunks),
            "synced_at": _now(),
            "web_link": f.web_link,
        }
        await asyncio.to_thread(store.replace_document, record, chunks)
        job.indexed += 1
    except (DriveError, ExtractionError, StoreError) as e:
        reason = str(e)  # these messages are written for the person reading the report
    except Exception:
        log.exception("Sync failed for %r", f.name)  # %r: a name with a line break stays on one line
        reason = "unexpected error, see the server log"
    else:
        return
    job.failed += 1
    job.errors.append({"file_name": f.name, "reason": reason})


async def run_sync(job: SyncJob, drive: DriveClient, store: ChunkStore, full: bool = False) -> SyncJob:
    """Make the index match the Drive folder. `full` throws the index away first and rebuilds it."""
    try:
        dimension = await asyncio.to_thread(embedder.dimension)
        # Drive is listed before a full sync clears anything: if Drive refuses, the index stays as it was
        files = await drive.list_files(C.GDRIVE_FOLDER_ID)
        job.found = len(files)
        job.skipped_folders = sorted(drive.skipped_folders)
        await asyncio.to_thread(store.reset if full else store.ensure_indices, dimension)
        if full:
            # the index starts again from nothing, so the saved copies do too
            shutil.rmtree(Path(C.DATA_DIR) / "documents", ignore_errors=True)
        # what the index holds now: doc_id -> fingerprint (modified time, checksum and name)
        known = await asyncio.to_thread(store.document_states)
        changed = [f for f in files if known.get(f.id) != f.fingerprint]
        job.skipped = len(files) - len(changed)
        gate = asyncio.Semaphore(C.SYNC_CONCURRENCY)

        async def one(f: DriveFile) -> None:
            async with gate:  # at most SYNC_CONCURRENCY files are being worked on at a time
                await _sync_file(job, drive, store, f)

        await asyncio.gather(*map(one, changed))
        for doc_id in known.keys() - {f.id for f in files}:
            await asyncio.to_thread(store.delete_document, doc_id)
            _remove_saved(doc_id)
            job.deleted += 1
        job.status = "completed"
    except (DriveError, StoreError) as e:
        # nothing can be done without Drive or without the index, so the whole run stops
        job.status, job.error = "failed", str(e)
    except Exception:
        # a bug must not leave the job "running" for ever, which would block every later sync
        log.exception("Sync %s stopped", job.id)
        job.status, job.error = "failed", "unexpected error, see the server log"
    job.finished_at = _now()
    return job
