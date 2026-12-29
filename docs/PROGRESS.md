# Progress

An item is marked done once its checks have passed.

| Item | Status | Checked by |
|---|---|---|
| M0 Foundation | Done | `pytest`, `ruff`, and `GET /health` on a running server |
| FR-01 Google Drive connector | Done (real Drive run pending) | 13 tests in `tests/test_gdrive.py` against a fake Drive at the HTTP level |
| FR-02 Text extraction and cleaning | Done | 16 tests in `tests/test_extract.py` and `tests/test_clean.py`, with real PDF and .docx bytes built in the tests |
| FR-03 Chunking with metadata | Done | 18 tests in `tests/test_chunker.py`; the metadata fields are attached and tested with the sync pipeline (FR-06) |
| FR-04 Embeddings | Done | 6 offline tests in `tests/test_embedder.py`, plus one with the real model (`RUN_SLOW=1`): 384 dimensions, a refund question lands next to the refund text |
| FR-05 Vector storage and search | Done | 7 tests in `tests/test_store.py`, each run against OpenSearch 3.10 in Docker and against the in-memory stand-in the other tests use |
| FR-06 Sync pipeline | Done (real Drive run pending) | 10 tests in `tests/test_sync.py` (one writes into a real OpenSearch) and 4 in `tests/test_api.py`, with a fake Drive |
| FR-07 Grounded answers | Done | 21 tests in `tests/test_answer.py` and `tests/test_llm.py`, 8 for `/ask` in `tests/test_api.py`. Run for real on the sample documents with `llama3.2:3b`: see DECISIONS 16 |
| FR-08 Incremental sync | Done | 8 tests under "incremental sync" in `tests/test_sync.py` and 1 in `tests/test_api.py`: nothing is downloaded twice, changes and renames replace the old chunks, deletions are removed |
| FR-09 Async pipeline | Done | 3 tests in `tests/test_api.py` (202 and follow the job, 409 while one runs, 404) and 3 in `tests/test_sync.py` (download limit, a bug ends the job) |
| FR-10 Metadata filtering | Done | 11 filter cases in `tests/test_store.py`, each run on OpenSearch and on the stand-in, plus 11 cases through `/ask` in `tests/test_api.py` |
| FR-11 Caching | Done | 6 tests under "caching" in `tests/test_answer.py` and 1 in `tests/test_api.py`: a repeat makes no search and no LLM call, entries expire, a sync that changes the index empties the cache |
| FR-12 API key | Done | 19 cases in `tests/test_api.py`: each protected endpoint answers 401 without the key, with a wrong one and with a near miss; `/health` stays open; the comparison goes through `hmac.compare_digest` |
| FR-13 Docker | Done | `docker compose up -d --build` on a Mac: both containers report healthy, `/health` answers `opensearch: up`, the API runs as a non-root user and reaches Ollama on the host |
| Sample documents, queries and outputs | Done | `docs/SAMPLE_QUERIES.md`: captured from a running instance with the real models, timings measured with `curl` |
| Plain-language guide | Done | `document.md`, checked against the code and the measured numbers |
| Security review | Not started | - |

## Still open

- A run against a real Google Drive folder. Everything up to the HTTP call is tested with a fake Drive;
  the real call needs the owner's service-account key.
