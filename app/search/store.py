"""The search store. This is the only file that talks to OpenSearch.

Two indices (an index is OpenSearch's word for a table):

- `gdrive_chunks` has one entry per chunk: its text, its vector and its metadata. Questions are
  answered by finding the chunks whose vectors are closest to the question's vector.
- `gdrive_documents` has one entry per Drive file. A sync reads it to know what is already indexed.
"""

import functools
from dataclasses import dataclass

from opensearchpy import OpenSearch, helpers
from opensearchpy.exceptions import ConnectionError as Unreachable
from opensearchpy.exceptions import OpenSearchException

from app import config as C
from app.filetypes import FILE_TYPES


class StoreError(Exception):
    """OpenSearch failed. The message says what to check and is safe to show to an API caller."""


def _guarded(method):
    """Turn the OpenSearch library's errors into StoreError, so callers never import that library."""

    @functools.wraps(method)
    def wrapper(*args, **kwargs):
        try:
            return method(*args, **kwargs)
        except Unreachable as e:
            raise StoreError("OpenSearch is not reachable. Is it running?") from e
        except OpenSearchException as e:
            # the full error stays attached as the cause and ends up in the server log
            raise StoreError(f"OpenSearch refused the request ({type(e).__name__})") from e

    return wrapper


@dataclass(frozen=True)
class Hit:
    score: float  # cosine similarity: 1 is the same meaning, 0 is unrelated
    chunk: dict  # the stored chunk without its vector


def _chunk_index(dim: int) -> dict:
    return {
        "settings": {
            # one node, so one shard and no replica copies
            "index": {"knn": True, "number_of_shards": 1, "number_of_replicas": 0},
            # lets a file-name filter match whatever the letter case
            "analysis": {"normalizer": {"lower": {"type": "custom", "filter": ["lowercase"]}}},
        },
        "mappings": {
            "dynamic": "strict",  # a misspelt field is an error, not a silently added column
            "properties": {
                "chunk_text": {"type": "text"},
                "embedding": {
                    "type": "knn_vector",
                    "dimension": dim,
                    # HNSW is the graph that finds near vectors without comparing against every one
                    "method": {"name": "hnsw", "engine": "lucene", "space_type": "cosinesimil"},
                },
                "doc_id": {"type": "keyword"},
                "file_name": {"type": "keyword", "normalizer": "lower"},
                "source": {"type": "keyword"},
                "mime_type": {"type": "keyword"},
                "section": {"type": "text"},
                "page": {"type": "integer"},
                "chunk_index": {"type": "integer"},
                "modified_time": {"type": "date"},
                "web_link": {"type": "keyword", "index": False},
            },
        },
    }


_DOCUMENT_INDEX = {
    "settings": {"index": {"number_of_shards": 1, "number_of_replicas": 0}},
    "mappings": {
        "dynamic": "strict",
        "properties": {
            "doc_id": {"type": "keyword"},
            "file_name": {"type": "keyword"},
            "mime_type": {"type": "keyword"},
            "modified_time": {"type": "date"},
            "fingerprint": {"type": "keyword"},
            "chunk_count": {"type": "integer"},
            "synced_at": {"type": "date"},
            "web_link": {"type": "keyword", "index": False},
        },
    },
}


def _filter_clauses(filters: dict) -> list[dict]:
    """The caller's filters in OpenSearch's query language. Every clause has to match."""
    clauses = []
    if "file_name" in filters:
        clauses.append({"term": {"file_name": filters["file_name"]}})
    if "doc_id" in filters:
        clauses.append({"term": {"doc_id": filters["doc_id"]}})
    if "file_type" in filters:
        clauses.append({"terms": {"mime_type": FILE_TYPES[filters["file_type"]]}})
    if "modified_after" in filters:
        clauses.append({"range": {"modified_time": {"gt": filters["modified_after"]}}})
    return clauses


class ChunkStore:
    def __init__(self, client: OpenSearch | None = None, prefix: str = "gdrive"):
        self.client = client or OpenSearch(hosts=[C.OPENSEARCH_URL], timeout=30)
        self.chunks = f"{prefix}_chunks"
        self.documents = f"{prefix}_documents"

    def ping(self) -> bool:
        return self.client.ping(request_timeout=2)  # a health check should answer quickly

    @_guarded
    def ensure_indices(self, dim: int) -> None:
        """Create the two indices if they are missing. `dim` is how many numbers one vector has."""
        indices = self.client.indices
        if not indices.exists(index=self.chunks):
            indices.create(index=self.chunks, body=_chunk_index(dim))
        else:
            mapping = indices.get_mapping(index=self.chunks)[self.chunks]["mappings"]
            have = mapping["properties"]["embedding"]["dimension"]
            if have != dim:
                raise StoreError(
                    f"The index holds vectors of {have} numbers but the embedding model now makes {dim}. "
                    "Run a full sync to rebuild the index."
                )
        if not indices.exists(index=self.documents):
            indices.create(index=self.documents, body=_DOCUMENT_INDEX)

    @_guarded
    def reset(self, dim: int) -> None:
        """Throw everything away and start with empty indices. A full sync does this."""
        self.client.indices.delete(index=f"{self.chunks},{self.documents}", ignore_unavailable=True)
        self.ensure_indices(dim)

    @_guarded
    def replace_document(self, doc: dict, chunks: list[dict]) -> None:
        """Store one document and its chunks, replacing whatever was stored for it before."""
        doc_id = doc["doc_id"]
        actions = [
            {"_index": self.chunks, "_id": f"{doc_id}:{chunk['chunk_index']}", "_source": chunk}
            for chunk in chunks
        ]
        # a chunk with the same id is overwritten, so the document is never missing from the search
        helpers.bulk(self.client, actions, refresh=True)
        # if the file got shorter, the old version has chunks past the new last one
        self._delete_chunks(doc_id, first=len(chunks))
        # the record is written last: if anything above fails, the next sync tries this file again
        self.client.index(index=self.documents, id=doc_id, body=doc, refresh=True)

    @_guarded
    def delete_document(self, doc_id: str) -> None:
        self._delete_chunks(doc_id)
        self.client.delete(index=self.documents, id=doc_id, refresh=True, ignore=404)

    def _delete_chunks(self, doc_id: str, first: int = 0) -> None:
        query = {
            "bool": {"filter": [{"term": {"doc_id": doc_id}}, {"range": {"chunk_index": {"gte": first}}}]}
        }
        self.client.delete_by_query(index=self.chunks, body={"query": query}, refresh=True)

    @_guarded
    def list_documents(self) -> list[dict]:
        """Every indexed document, sorted by file name. Empty before the first sync."""
        found = helpers.scan(self.client, index=self.documents, ignore_unavailable=True)
        return sorted((hit["_source"] for hit in found), key=lambda d: d["file_name"].lower())

    def document_states(self) -> dict[str, str]:
        """doc_id -> fingerprint. A sync compares these to see which files changed."""
        return {d["doc_id"]: d["fingerprint"] for d in self.list_documents()}

    @_guarded
    def search(self, vector: list[float], k: int, filters: dict | None = None) -> list[Hit]:
        """The `k` chunks closest in meaning to `vector`, best first.

        `filters` narrows the search to some documents: `file_name`, `doc_id`, `file_type` (a key of
        FILE_TYPES) and `modified_after` (an ISO date or time).
        """
        knn = {"vector": vector, "k": k}
        if filters:
            # the filter sits inside the k-NN clause, so OpenSearch looks for the k nearest among
            # the matching chunks, instead of finding k first and then throwing most of them away
            knn["filter"] = {"bool": {"filter": _filter_clauses(filters)}}
        body = {"size": k, "_source": {"excludes": ["embedding"]}, "query": {"knn": {"embedding": knn}}}
        found = self.client.search(index=self.chunks, body=body, ignore_unavailable=True)
        # OpenSearch reports (1 + cosine) / 2 so a score is never negative. Turn it back into cosine.
        return [Hit(2 * hit["_score"] - 1, hit["_source"]) for hit in found["hits"]["hits"]]
