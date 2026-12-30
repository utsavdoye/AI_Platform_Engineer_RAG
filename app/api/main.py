"""The HTTP API. Each endpoint checks its input, calls one function and shapes the output."""

import asyncio
import logging
from functools import lru_cache
from pathlib import Path
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.responses import FileResponse, JSONResponse

from app import config as C
from app.api.schemas import AskRequest, AskResponse, DocumentInfo, SyncRequest
from app.api.security import require_api_key
from app.connectors.gdrive import DriveClient, DriveError
from app.pipeline import jobs
from app.pipeline.sync import SyncJob
from app.rag.answer import answer
from app.rag.llm import LLMError
from app.search.store import ChunkStore, StoreError

log = logging.getLogger(__name__)

app = FastAPI(
    title="Drive RAG",
    version="0.1.0",
    description="Ask questions about the documents in a Google Drive folder.",
)
# A web page can point its own domain at 127.0.0.1 and then talk to a service on this machine
# as if it were its own site. Such a request still carries the page's domain in its Host header,
# so anything not addressed to one of our own names is answered with 400.
app.add_middleware(TrustedHostMiddleware, allowed_hosts=C.ALLOWED_HOSTS)

_WEB = Path(__file__).parent.parent / "web"  # the web page: one HTML file, one script, one stylesheet
# the only files of the page that can be fetched, each with the type the browser is told it has
_WEB_FILES = {"app.js": "text/javascript", "styles.css": "text/css", "favicon.svg": "image/svg+xml"}
# What a browser may do on the page: load scripts and styles from this service only, and call this
# API only. So even if text from a document ever reached the page as markup, a script in it would
# not run and could not send anything to another site.
_PAGE_HEADERS = {
    "Content-Security-Policy": (
        "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; "
        "connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
    ),
    "X-Content-Type-Options": "nosniff",  # a file is only ever treated as the type named above
    "Referrer-Policy": "no-referrer",  # a link to a file in Drive does not say where it was clicked
    "Cache-Control": "no-cache",  # the browser asks again each time, so a new version shows at once
}

_MAX_BODY_BYTES = 64 * 1024  # the largest valid request, a 1000-character question with filters, is a few KB


@app.middleware("http")
async def limit_body_size(request: Request, call_next):
    """Refuse a large request body before it is read.

    FastAPI reads the whole body before it checks the API key, so without this anyone who can
    reach the port could make the server hold as much memory as they care to send.
    """
    try:
        fits = 0 <= int(request.headers.get("content-length", "0")) <= _MAX_BODY_BYTES
    except ValueError:
        fits = False
    # a body sent in chunks does not say how long it is, so it is refused as well
    if not fits or "transfer-encoding" in request.headers:
        return JSONResponse(
            status_code=413,
            content={"detail": f"The request body may be at most {_MAX_BODY_BYTES // 1024} KB."},
        )
    return await call_next(request)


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
Protected = [Depends(require_api_key)]  # on every endpoint except /health


@app.exception_handler(StoreError)
async def store_unavailable(request: Request, error: StoreError) -> JSONResponse:
    log.error("Search store failed on %s", request.url.path, exc_info=error)
    return JSONResponse(status_code=503, content={"detail": str(error)})


@app.exception_handler(LLMError)
async def llm_failed(request: Request, error: LLMError) -> JSONResponse:
    log.error("LLM failed on %s", request.url.path, exc_info=error)
    return JSONResponse(status_code=502, content={"detail": str(error)})  # 502: the service behind us


@app.get("/", include_in_schema=False)  # the page is not an endpoint of the API, so it is left off /docs
def home() -> FileResponse:
    """The web page. It holds no data: it asks the endpoints below, like any other caller."""
    return FileResponse(_WEB / "index.html", media_type="text/html", headers=_PAGE_HEADERS)


@app.get("/static/{name}", include_in_schema=False)
def page_file(name: str) -> FileResponse:
    """One of the page's own files. The name is looked up in a fixed list, never used as a path."""
    if name not in _WEB_FILES:
        raise HTTPException(404, "Not Found")
    return FileResponse(_WEB / name, media_type=_WEB_FILES[name], headers=_PAGE_HEADERS)


@app.get("/health")
def health(store: Store) -> dict:
    """Tells a caller (or Docker) that the process is up, and whether it can reach OpenSearch."""
    return {"status": "ok", "opensearch": "up" if store.ping() else "down"}


@app.post("/sync-drive", status_code=202, dependencies=Protected)
async def sync_drive(
    drive: Drive, store: Store, response: Response, options: SyncRequest | None = None, wait: bool = False
) -> SyncJob:
    """Bring the index in line with the Drive folder: new and changed files are indexed, unchanged
    ones are skipped, deleted ones are removed. Send `{"full": true}` to rebuild from nothing.

    Answers 202 straight away with a job id to follow at `GET /sync-drive/{job_id}`.
    With `?wait=true` it answers 200 with the finished report instead.
    """
    try:
        job, task = jobs.start(drive, store, full=bool(options and options.full))
    except jobs.SyncAlreadyRunning as running:
        await drive.aclose()
        raise HTTPException(
            409, f"Sync {running} is still running. Follow it at GET /sync-drive/{running}."
        ) from running
    if wait:
        await asyncio.wait({task})  # unlike `await task`, this never cancels the job if the caller leaves
        response.status_code = 200
    return job


@app.get("/sync-drive/{job_id}", dependencies=Protected)
def sync_status(job_id: str) -> SyncJob:
    """How a sync is going, and its report once it has finished."""
    job = jobs.get(job_id)
    if job is None:
        raise HTTPException(404, "No sync job with this id. Only the most recent jobs are kept.")
    return job


@app.get("/documents", dependencies=Protected)
def documents(store: Store) -> list[DocumentInfo]:
    """The documents that are indexed and can be asked about."""
    return store.list_documents()


@app.post("/ask", dependencies=Protected)
async def ask(body: AskRequest, store: Store) -> AskResponse:
    """Answer a question from the indexed documents, and say which files the answer came from.

    `filters` can limit the search by `file_name`, `doc_id`, `file_type` or `modified_after`.
    """
    # mode="json" turns the date into text; exclude_none leaves out the filters that were not sent
    filters = body.filters.model_dump(mode="json", exclude_none=True) if body.filters else None
    return await answer(body.query, store, filters or None)
