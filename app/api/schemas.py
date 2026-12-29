"""The shapes of the JSON bodies the API sends and receives."""

from pydantic import BaseModel


class DocumentInfo(BaseModel):
    doc_id: str
    file_name: str
    mime_type: str
    modified_time: str | None
    chunk_count: int
    synced_at: str
    web_link: str
