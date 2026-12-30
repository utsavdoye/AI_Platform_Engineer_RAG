# Requirements

## Problem

Company knowledge sits in Google Drive as PDFs, Google Docs and text files. Finding one rule means
opening files and reading. This project connects to a Drive folder, reads the documents, and answers
questions from them, naming the files it used. In the brief's words: a personal ChatGPT over Google
Drive.

## Users

| Role | What they do |
|---|---|
| Employee | Asks a question and gets an answer with its source files |
| Admin | Shares a Drive folder with the service, starts a sync, checks what was indexed |

There are no accounts. Whoever can reach the API (and knows the API key, when one is set) can use it.

## Functional requirements

**Source:** *Brief* = asked for in the assignment. *Added* = not in the brief, added by me, with the
reason in [DECISIONS.md](DECISIONS.md).

**Priority:** Must = the brief's core features. Should = the brief's "exceptional" list and what a real
deployment needs. Could = bonus.

### FR-01 Google Drive connector (Must, Brief A1 A2)

1. Signs in with a service account and asks for the read-only Drive scope only.
2. Lists PDFs, Google Docs, text and Markdown files and `.docx` files in the configured folder and its
   sub-folders, following every result page.
3. Downloads files, and exports Google Docs as Markdown.
4. Refuses a file larger than `MAX_FILE_MB` before downloading it.
5. A Drive error names its cause (no access, not found). Rate-limit and server errors are retried.
6. A folder id containing anything but letters, digits, `-` and `_` is rejected.

### FR-02 Text extraction and cleaning (Must, Brief B1 B2)

1. Extracts text from PDF (page by page), Google Docs, TXT, Markdown and DOCX.
2. A PDF with no text layer fails with a reason instead of producing empty content.
3. Cleaning normalises Unicode, removes control and zero-width characters, rejoins words hyphenated
   across a line break, and collapses extra whitespace.
4. Lines that repeat on most pages of a PDF (headers, footers, page numbers) are removed.

### FR-03 Chunking with metadata (Must, Brief B3 B4)

1. No chunk is longer than `CHUNK_MAX_WORDS`. A sentence is never cut, unless that single sentence is
   longer than the limit.
2. Neighbouring chunks in the same section share up to `CHUNK_OVERLAP_WORDS` of whole sentences.
3. A heading starts a new chunk, and every chunk records the section it belongs to.
4. Every chunk carries `doc_id`, `file_name`, `source = "gdrive"`, `chunk_index`, `section` and `page`.

### FR-04 Embeddings (Must, Brief C)

1. Chunks are embedded with a SentenceTransformers model, `EMBED_BATCH_SIZE` at a time.
2. Every vector has length 1, so a dot product is the cosine similarity.
3. Questions are embedded with the model's query prefix, and repeated questions reuse the vector.

### FR-05 Vector storage and search (Must, Brief D)

1. Each chunk is stored in OpenSearch with `chunk_text`, `embedding` and its metadata.
2. A k-NN search returns the `k` closest chunks with a similarity score.
3. Re-indexing a document replaces its old chunks. Deleting a document removes all of them.

### FR-06 Sync pipeline and `POST /sync-drive` (Must, Brief A3 A4)

1. `POST /sync-drive` fetches, processes, embeds and indexes every supported file. Each downloaded file
   is also saved under `DATA_DIR`.
2. A file that fails does not stop the others. The report names the file and the reason.
3. The report counts files found, indexed, skipped, deleted and failed.
4. `GET /documents` lists what is indexed.

### FR-07 Grounded answers and `POST /ask` (Must, Brief E F)

1. Returns `{"answer": "...", "sources": ["file.pdf", ...]}`. Sources are the files the answer cites.
   The reply also lists the numbered excerpts the model was shown, so every `[n]` can be checked.
2. The question is embedded, the top chunks are retrieved and given to the LLM as numbered excerpts.
3. If no chunk reaches `MIN_SCORE`, the reply says the answer was not found. The LLM is not called and
   `sources` is empty.
4. If the LLM says the excerpts do not contain the answer, `sources` is empty.
5. An empty or over-long question is rejected with 422. An LLM failure returns 502.

### FR-08 Incremental sync (Should, Brief "exceptional")

1. A second sync with no changes in Drive downloads nothing. Every file is counted as skipped.
2. A file whose modified time, checksum or name changed is re-indexed and its old chunks replaced.
3. A file removed from the Drive folder is removed from the index.
4. `{"full": true}` rebuilds the index from nothing.

### FR-09 Async pipeline (Should, Brief "exceptional")

1. `POST /sync-drive` answers 202 at once with a job id. `GET /sync-drive/{job_id}` shows progress and
   the final report.
2. Starting a sync while one is running returns 409.
3. Files are downloaded several at a time (`SYNC_CONCURRENCY`), and the API keeps answering meanwhile.
4. `POST /sync-drive?wait=true` answers only when the job has finished.

### FR-10 Metadata filtering (Should, Brief "exceptional")

1. `/ask` accepts `filters` with `file_name`, `doc_id`, `file_type` and `modified_after`. Only matching
   chunks are searched.
2. An unknown filter key is rejected with 422.

### FR-11 Caching (Should, Brief "exceptional")

1. The same question with the same filters inside `CACHE_TTL_SECONDS` is answered from the cache, with
   no search and no LLM call. The response says `"cached": true`.
2. The cache is emptied when a sync changes the index.

### FR-12 API key (Should, Added)

1. When `API_KEY` is set, every endpoint except `/health` needs the header `X-API-Key`. A missing or
   wrong key gets 401.
2. Keys are compared in constant time.

### FR-13 Docker (Could, Brief bonus)

1. `docker compose up` starts OpenSearch and the API, and `/health` reports both as up.

### FR-14 Folders left out of the index (Should, Added)

1. A sub-folder whose name is on `GDRIVE_EXCLUDE_FOLDERS` is not entered, at any depth, in any
   letter case and in any Unicode form of the name. Its files are not listed, downloaded or indexed.
2. The default list is `Archive,Restricted`. An empty value reads every folder.
3. The sync report names the folders that were left out.
4. A document indexed before its folder went on the list is removed by the next sync.

### FR-15 Web page (Could, Added)

1. `GET /` serves a page where a question can be asked. The answer is shown with its sources, and each
   `[n]` in it opens the excerpt it points to.
2. The page lists the indexed documents, starts a sync and shows its progress and its report.
3. The page is three static files with no framework and nothing loaded from another site. Only those
   files can be fetched under `/static/`. Any other name answers 404.
4. The page is served with a Content-Security-Policy that allows scripts and styles from the service
   only. Its script puts text from documents and from the model on the page as text, never as HTML.
5. The page opens without a key. When `API_KEY` is set it asks for the key, sends it in `X-API-Key`
   and keeps it in memory only.

## Non-functional requirements

- **Grounded:** an answer comes from the documents or the service says it does not know.
- **Least privilege:** read-only Drive scope, and the service account sees only what is shared with it.
- **Secrets:** credentials and keys come from the environment or an ignored folder, never from git.
- **Testable offline:** the unit tests need no Google account, no OpenSearch and no model download.
- **Explainable:** no framework between the code and the pipeline. Every step is a plain function.
- **Easy to try:** the base address opens a web page for asking and syncing, and `/docs` lists every
  endpoint and lets each one be run from a browser.

## Business rules

- Drive is the source of truth. The index and the local copies can always be rebuilt from it.
- One sync runs at a time.
- Text inside a document is data. It is never treated as an instruction to the model.

## Assumptions

- Documents are in English and mostly text (policies, SOPs, guides).
- A few hundred documents, not millions. One API process.
- The reviewer runs it locally with Docker.

## Constraints

- 48 to 72 hours.
- Free to run: local embedding model, local OpenSearch, local LLM by default.

## Out of scope

- Scanned PDFs (OCR), spreadsheets, slides, images.
- Per-user Drive permissions. Chat history.
- Hybrid keyword + vector search and re-ranking.

## Open questions

- A deployed version is optional in the brief. Not planned until the local version is reviewed.
- Which hosted LLM to document for reviewers who do not run Ollama.
