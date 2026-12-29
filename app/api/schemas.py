"""The shapes of the JSON bodies the API sends and receives."""

from typing import Annotated

from pydantic import BaseModel, ConfigDict, StringConstraints

# spaces around a question are dropped, and one that is empty or over 1000 characters is refused
Question = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]


class SyncRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    full: bool = False  # true: forget what is indexed and rebuild everything


class AskRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")  # a misspelt field is an error, not silently ignored

    query: Question


class Excerpt(BaseModel):
    """One piece of a document that the model was shown. `number` is the [n] used in the answer."""

    number: int
    file_name: str
    section: str
    page: int | None
    score: float
    text: str


class AskResponse(BaseModel):
    answer: str
    sources: list[str]  # the files the answer cites
    excerpts: list[Excerpt]


class DocumentInfo(BaseModel):
    doc_id: str
    file_name: str
    mime_type: str
    modified_time: str | None
    chunk_count: int
    synced_at: str
    web_link: str
