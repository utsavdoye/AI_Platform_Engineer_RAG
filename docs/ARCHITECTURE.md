# Architecture

## Components

| Folder | Job | Talks to |
|---|---|---|
| `app/connectors/` | List and download files from Google Drive | Google Drive API |
| `app/processing/` | Bytes to text, clean the text, cut it into chunks | Nothing outside |
| `app/embedding/` | Text to vectors, in batches | The local embedding model |
| `app/search/` | Store chunks and vectors, find the closest chunks, keep per-file sync state | OpenSearch |
| `app/rag/` | Build the prompt, call the LLM, work out the sources, cache answers | The LLM endpoint |
| `app/pipeline/` | Run one sync from start to finish, in the background, one at a time | The four folders above |
| `app/api/` | HTTP endpoints, input checks, API key, and serving the web page | `pipeline` and `rag` |
| `app/web/` | The web page: `index.html`, `styles.css`, `app.js` | The API, from the browser |
| `app/config.py` | Every setting, read from the environment | - |
| `app/filetypes.py` | The file types the pipeline reads, and their short names for filtering | - |

```mermaid
flowchart TD
    subgraph Sync["POST /sync-drive"]
        D[Google Drive] -->|list + download| C[connectors/gdrive]
        C --> X[processing/extract]
        X --> N[processing/clean]
        N --> K[processing/chunker]
        K --> E[embedding/embedder]
        E --> S[(OpenSearch)]
    end
    subgraph Ask["POST /ask"]
        Q[Question] --> EQ[embedding/embedder]
        EQ --> R[search/store k-NN + filters]
        S --> R
        R --> P[rag/answer builds the prompt]
        P --> L[LLM]
        L --> A[Answer + sources]
    end
```

## Data

**Chunk** (OpenSearch index `gdrive_chunks`, id `{doc_id}:{chunk_index}`)

| Field | Type | Note |
|---|---|---|
| `chunk_text` | text | What the LLM reads |
| `embedding` | knn_vector, 384 | Cosine similarity, HNSW |
| `doc_id` | keyword | The Drive file id |
| `file_name` | keyword, lower-cased for matching | Shown as the source |
| `source` | keyword | Always `gdrive` |
| `mime_type` | keyword | Used by the `file_type` filter |
| `section` | text | The heading the chunk sits under |
| `page` | integer | PDFs only |
| `chunk_index` | integer | Position inside the document |
| `modified_time` | date | Used by the `modified_after` filter |
| `web_link` | keyword | Link back to the file in Drive |

**Document** (OpenSearch index `gdrive_documents`, id `doc_id`): `file_name`, `mime_type`,
`modified_time`, `fingerprint`, `chunk_count`, `synced_at`, `web_link`. One document has many chunks,
joined by `doc_id`. The fingerprint is what incremental sync compares.

**Sync job** (in memory): `id`, `status`, `started_at`, `finished_at`, `skipped_folders`, counts for found, indexed, skipped,
deleted and failed, and a list of per-file errors.

## Request lifecycles

**Sync**

1. The API checks that no job is running and that the credentials file exists, then answers 202.
2. The job lists the folder (and sub-folders) in Drive. A sub-folder named in
   `GDRIVE_EXCLUDE_FOLDERS` is not entered, and the report names it.
3. It reads the stored fingerprints. Unchanged files are skipped. Files gone from Drive are deleted from
   the index.
4. Changed files are downloaded, a few at a time. Each one is saved to disk, turned into text, cleaned,
   chunked, embedded and written to OpenSearch, replacing its old chunks.
5. If anything changed, the answer cache is emptied.

**Ask**

1. The request body is validated. A cached answer is returned if there is one.
2. The question is embedded.
3. OpenSearch returns the closest chunks, restricted by the filters.
4. Chunks under `MIN_SCORE` are dropped. If none are left, the service says it could not find an answer.
5. The remaining chunks go to the LLM as numbered excerpts with their file and section.
6. The numbers the model cites become the `sources` list.

## Module boundaries

- Only `connectors/gdrive.py` knows Google's API. Only `search/store.py` knows OpenSearch. Only
  `rag/llm.py` knows the LLM endpoint. Swapping one of them touches one file.
- `processing/` is pure: text in, text out, no network. That is why it is the easiest part to test.
- `api/` holds no pipeline logic. It checks input, calls one function, shapes the output.
- `web/` is a caller of the API like any other. It holds no data: everything it shows comes from an
  endpoint, and it can do nothing that curl could not.

## Failure scenarios

| What fails | What happens |
|---|---|
| Credentials file missing | `POST /sync-drive` answers 503 with the reason, before any job starts |
| `GDRIVE_FOLDER_ID` not set | The job fails and names the setting. Nothing is listed or downloaded |
| Folder not shared with the service account | The job fails with Drive's 404 or 403 explained |
| Drive rate limit or a 5xx | Retried with exponential backoff, then reported |
| Drive cannot be read during a full sync | The job fails and the index is left as it was |
| A folder holds old versions or restricted files | Its name goes on `GDRIVE_EXCLUDE_FOLDERS` (default `Archive,Restricted`): nothing in it is read |
| One file is corrupt, scanned or too large | That file is listed under `errors`, the rest are indexed |
| OpenSearch is down | `/health` reports it, sync and ask answer 503 |
| LLM is down or slow | `/ask` answers 502. Nothing is cached |
| The question is not covered by the documents | A fixed "not found" reply, no sources |
| A request body over 64 KB, or sent in chunks | 413, before the body is read |
| A request addressed to a host name not in `ALLOWED_HOSTS` | 400 |
| The API restarts during a sync | The job record is lost. The next sync continues from the stored fingerprints |

## Risks

- **Small local LLM.** `llama3.2:3b` sometimes forgets to cite, and the service then names the
  best-matching file as the source. It can also pull in an excerpt that only shares a word with the
  question. A larger model is three environment variables away.
- **Heading detection in PDFs is a heuristic.** A wrong guess makes a section label wrong, never loses
  text.
- **In-memory cache and job list.** Fine for one process, wrong for several. See DECISIONS.md.
- **Prompt injection through documents.** The prompt tells the model that excerpts are data, which
  lowers the risk but cannot remove it.
- **Files are parsed inside the API process.** A crafted file is held back by size, page and text
  limits, not by a time limit. Parsing in a separate process that can be stopped would close this.
- **The bundled OpenSearch has no login.** It is reachable from this machine only, which is right for
  development and wrong for a server.
