# Progress

An item is marked done once its checks have passed.

| Item | Status | Checked by |
|---|---|---|
| M0 Foundation | Done | `pytest`, `ruff`, and `GET /health` on a running server |
| FR-01 Google Drive connector | Done | 17 tests in `tests/test_gdrive.py` against a fake Drive at the HTTP level. Run on a real Drive folder through a service account on 30 Dec 2026: sub-folders, PDFs, text files and Google Docs |
| FR-02 Text extraction and cleaning | Done | 29 tests in `tests/test_extract.py` and `tests/test_clean.py`, with real PDF and .docx bytes built in the tests |
| FR-03 Chunking with metadata | Done | 32 tests in `tests/test_chunker.py`; the metadata fields are attached and tested with the sync pipeline (FR-06) |
| FR-04 Embeddings | Done | 6 offline tests in `tests/test_embedder.py`, plus one with the real model (`RUN_SLOW=1`): 384 dimensions, a refund question lands next to the refund text |
| FR-05 Vector storage and search | Done | 7 tests in `tests/test_store.py`, each run against OpenSearch 3.10 in Docker and against the in-memory stand-in the other tests use |
| FR-06 Sync pipeline | Done | 10 tests in `tests/test_sync.py` (one writes into a real OpenSearch) and 4 in `tests/test_api.py`, with a fake Drive. On the real Drive folder: a first sync, a sync with nothing changed, then a new file version, a rename and a delete (`docs/SAMPLE_QUERIES.md`, "A harder folder") |
| FR-07 Grounded answers | Done | 21 tests in `tests/test_answer.py` and `tests/test_llm.py`, 8 for `/ask` in `tests/test_api.py`. Run for real on the sample documents with `llama3.2:3b`: see DECISIONS 16 |
| FR-08 Incremental sync | Done | 8 tests under "incremental sync" in `tests/test_sync.py` and 1 in `tests/test_api.py`: nothing is downloaded twice, changes and renames replace the old chunks, deletions are removed |
| FR-09 Async pipeline | Done | 3 tests in `tests/test_api.py` (202 and follow the job, 409 while one runs, 404) and 3 in `tests/test_sync.py` (download limit, a bug ends the job) |
| FR-10 Metadata filtering | Done | 11 filter cases in `tests/test_store.py`, each run on OpenSearch and on the stand-in, plus 11 cases through `/ask` in `tests/test_api.py` |
| FR-11 Caching | Done | 6 tests under "caching" in `tests/test_answer.py` and 1 in `tests/test_api.py`: a repeat makes no search and no LLM call, entries expire, a sync that changes the index empties the cache |
| FR-12 API key | Done | 19 cases in `tests/test_api.py`: each protected endpoint answers 401 without the key, with a wrong one and with a near miss; `/health` stays open; the comparison goes through `hmac.compare_digest` |
| FR-13 Docker | Done | `docker compose up -d --build` on a Mac: both containers report healthy, `/health` answers `opensearch: up`, the API runs as a non-root user and reaches Ollama on the host |
| FR-14 Folders left out of the index | Done | 3 tests in `tests/test_gdrive.py` and 1 in `tests/test_sync.py`: an excluded folder is never listed, the report names it, and a document indexed from it earlier is removed |
| FR-15 Web page | Done | 16 tests in `tests/test_web.py`: what is served, the browser policy, that only the page's own files can be fetched, that the stylesheet fetches nothing, that the script has no text pattern that slows down on a very long answer, and that the script never writes HTML or stores the key. Tried by hand in a browser on the real Drive folder: asking, opening a citation, a cached answer, the file-type filter, a sync, light and dark, 375 px wide, a server with an API key, and markup in an answer staying text |
| Sample documents, queries and outputs | Done | `docs/SAMPLE_QUERIES.md`: captured from a running instance with the real models, timings measured with `curl`. A second folder with traps in it, in a real Google Drive (old versions, a restricted file, broken files, tables, a planted instruction) and an edit, a rename and a delete: all 11 questions answered as they should be |
| Demo video | Done | A screen recording on the real Drive folder: a sync, then questions typed into the web page. The link in `video/README.md` opens without signing in (checked 30 Dec 2026) |
| Plain-language guide | Done | `document.md`, checked against the code and the measured numbers |
| Security review | Done; three findings accepted as known limits (DECISIONS 24) | A full audit with independent second checks: 17 findings (6 medium, 11 low, none higher). 14 are fixed, each code fix with a test that fails on the old code. The other three are design limits (no login on the bundled OpenSearch, no time limit per file, prompt injection) listed under Known limits in the README. A repeat of the review for the code added on 30 Dec 2026 (tables, excluded folders) found four more, and the check of those fixes a fifth (2 medium, 3 low): all five are fixed, each with a test that failed first. The report is kept out of Git |

## Still open

- Nothing the brief requires. The optional deployed version is not done: the service runs on one
  machine, directly or in Docker.
