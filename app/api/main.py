"""The HTTP API. Each endpoint checks its input, calls one function and shapes the output."""

import logging
from functools import lru_cache
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse

from app import config as C
from app.api.schemas import AskRequest, AskResponse, DocumentInfo, SyncRequest
from app.connectors.gdrive import DriveClient, DriveError
from app.pipeline.sync import SyncJob, run_sync
from app.rag.answer import answer
from app.rag.llm import LLMError
from app.search.store import ChunkStore, StoreError

log = logging.getLogger(__name__)

app = FastAPI(
    title="Drive RAG",
    version="0.1.0",
    description="Ask questions about the documents in a Google Drive folder.",
)


@lru_cache
def get_store() -> ChunkStore:
    return ChunkStore()  # one shared connection pool for the whole process


async def get_drive() -> DriveClient:
    try:
        return DriveClient.from_service_account(C.GOOGLE_SERVICE_ACCOUNT_FILE)
    except DriveError as e:
        log.warning("%s", e)  # the log gets the path and the cause, the caller gets what to do
        raise HTTPException(
            503,
            "Google Drive is not set up: the service-account key file is missing or unreadable. "
            "The README lists the steps.",
        ) from e


# the tests swap these two for stand-ins through app.dependency_overrides
Store = Annotated[ChunkStore, Depends(get_store)]
Drive = Annotated[DriveClient, Depends(get_drive)]


@app.exception_handler(StoreError)
async def store_unavailable(request: Request, error: StoreError) -> JSONResponse:
    log.error("Search store failed on %s", request.url.path, exc_info=error)
    return JSONResponse(status_code=503, content={"detail": str(error)})


@app.exception_handler(LLMError)
async def llm_failed(request: Request, error: LLMError) -> JSONResponse:
    log.error("LLM failed on %s", request.url.path, exc_info=error)
    return JSONResponse(status_code=502, content={"detail": str(error)})  # 502: the service behind us


@app.get("/health")
def health(store: Store) -> dict:
    """Tells a caller (or Docker) that the process is up, and whether it can reach OpenSearch."""
    return {"status": "ok", "opensearch": "up" if store.ping() else "down"}


@app.post("/sync-drive")
async def sync_drive(drive: Drive, store: Store, options: SyncRequest | None = None) -> SyncJob:
    """Bring the index in line with the Drive folder: new and changed files are indexed, unchanged
    ones are skipped, deleted ones are removed. Send `{"full": true}` to rebuild from nothing."""
    try:
        return await run_sync(SyncJob(), drive, store, full=bool(options and options.full))
    finally:
        await drive.aclose()


@app.get("/documents")
def documents(store: Store) -> list[DocumentInfo]:
    """The documents that are indexed and can be asked about."""
    return store.list_documents()


@app.post("/ask")
async def ask(body: AskRequest, store: Store) -> AskResponse:
    """Answer a question from the indexed documents, and say which files the answer came from."""
    return await answer(body.query, store)
