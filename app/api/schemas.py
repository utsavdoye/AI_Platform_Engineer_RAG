"""The shapes of the JSON bodies the API sends and receives."""

from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, StringConstraints

# spaces around a question are dropped, and one that is empty or over 1000 characters is refused
Question = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]


class SyncRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    full: bool = False  # true: forget what is indexed and rebuild everything


Name = Annotated[str, StringConstraints(min_length=1, max_length=255)]


class Filters(BaseModel):
    """Narrow a question to some of the documents. Every filter given has to match."""

    model_config = ConfigDict(extra="forbid")  # an unknown filter is an error, not silently ignored

    file_name: Name | None = None  # the exact file name, in any letter case
    doc_id: Name | None = None  # the Drive file id, as listed by GET /documents
    file_type: Literal["pdf", "gdoc", "docx", "txt", "md"] | None = None
    modified_after: datetime | None = None  # a date ("2026-06-01") or a full ISO time


class AskRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: Question
    filters: Filters | None = None


class Excerpt(BaseModel):
    """One piece of a document that the model was shown. `number` is the [n] used in the answer."""

    number: int
    doc_id: str  # the Drive file id; GET /documents lists each id with its link
    file_name: str
    section: str
    page: int | None
    score: float
    text: str


class AskResponse(BaseModel):
    answer: str
    sources: list[str]  # the files the answer cites
    excerpts: list[Excerpt]
    cached: bool  # true when this answer was reused from an earlier, identical question


class DocumentInfo(BaseModel):
    doc_id: str
    file_name: str
    mime_type: str
    modified_time: str | None
    chunk_count: int
    synced_at: str
    web_link: str
