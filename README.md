# Drive RAG

Ask questions about the documents in a Google Drive folder and get answers that name their sources.
A small "ChatGPT over your own Drive", built for teams who keep policies and procedures there.

```bash
curl -s -X POST localhost:8000/ask -H 'Content-Type: application/json' \
  -d '{"query": "How long do I have to return a mattress?"}'
```

```json
{
  "answer": "You have 100 nights from delivery to return a mattress, even if it has been slept on, provided a mattress protector was used [1].",
  "sources": ["refund_policy.pdf"],
  "excerpts": [{"number": 1, "doc_id": "1AbC...", "file_name": "refund_policy.pdf", "section": "2. Return Window", "page": 1, "score": 0.859, "text": "..."}],
  "cached": false
}
```

New to the project? [document.md](document.md) explains every part in plain language. To see it
running first, there is a short screen recording in [video/](video/README.md).

## How it works

```mermaid
flowchart LR
    subgraph sync["POST /sync-drive"]
        direction LR
        D[Google Drive] --> X[extract text] --> K[clean and chunk] --> E[embed] --> S[(OpenSearch)]
    end
    subgraph ask["POST /ask"]
        direction LR
        Q[question] --> EQ[embed] --> R[find nearest chunks] --> L[LLM] --> A[answer + sources]
    end
    S -.-> R
```

1. **Sync.** The service lists the Drive folder, downloads PDFs, Google Docs, Word, text and Markdown
   files, turns them into clean text, cuts the text into chunks, turns each chunk into a vector and
   stores it in OpenSearch with its metadata.
2. **Ask.** The question is turned into a vector too. OpenSearch returns the chunks closest in meaning.
   Those go to an LLM as numbered excerpts, and the LLM answers from them and cites the numbers. The
   cited files become `sources`.

More detail: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## What you need

- Docker
- Python 3.13 (only for running without Docker, or for the tests)
- [Ollama](https://ollama.com) with one model pulled, or an API key for a hosted LLM
- A Google account

## Setup

### 1. Give the service read access to a Drive folder

The service signs in as a *service account*: a robot Google account that can see only what you share
with it.

1. Open [console.cloud.google.com](https://console.cloud.google.com) and create a project.
2. **APIs & Services → Library**, search for **Google Drive API**, press **Enable**.
3. **IAM & Admin → Service Accounts → Create service account**. Give it a name. It needs no roles.
4. Open the new account, **Keys → Add key → Create new key → JSON**. A file downloads.
5. Save that file in this project as `credentials/service-account.json`. Git ignores this folder.
6. In Google Drive, put your documents in a folder (the files in [`samples/`](samples) work well),
   press **Share** on the folder and add the service account's email address
   (`name@project.iam.gserviceaccount.com`) as **Viewer**.
7. Open the folder. Its id is the last part of the address:
   `https://drive.google.com/drive/folders/THIS_PART`.

If step 4 is refused by an organisation policy, use a project under a personal Google account.

### 2. Settings

```bash
cp .env.example .env
```

Open `.env` and set `GDRIVE_FOLDER_ID` to the id from step 7. Every other value has a working default.

### 3. An LLM

The default is a small model running on your own machine, which costs nothing and sends no data out:

```bash
ollama pull llama3.2:3b
```

To use a hosted model instead, set `LLM_BASE_URL`, `LLM_API_KEY` and `LLM_MODEL` in `.env`. Any
provider with an OpenAI-style `/chat/completions` endpoint works.

## Run it

Everything in Docker:

```bash
docker compose up -d --build
```

Or OpenSearch in Docker and the API from source, which is handier while changing code:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt
docker compose up -d opensearch
uvicorn app.api.main:app --env-file .env --reload
```

Either way the service is at http://localhost:8000. Opening that address in a browser shows a web
page where you can ask questions, run a sync and see the indexed documents. The interactive API docs
are at http://localhost:8000/docs.

## Use it

```bash
# is everything up?
curl -s localhost:8000/health

# index the Drive folder (answers at once with a job id)
curl -s -X POST localhost:8000/sync-drive

# follow the job, or see what is indexed
curl -s localhost:8000/sync-drive/JOB_ID
curl -s localhost:8000/documents

# ask
curl -s -X POST localhost:8000/ask -H 'Content-Type: application/json' \
  -d '{"query": "What is our refund policy?"}'

# ask, looking only at PDFs changed since June
curl -s -X POST localhost:8000/ask -H 'Content-Type: application/json' \
  -d '{"query": "What is our refund policy?", "filters": {"file_type": "pdf", "modified_after": "2026-06-01"}}'
```

[docs/SAMPLE_QUERIES.md](docs/SAMPLE_QUERIES.md) has real questions with their full output.

## Endpoints

| Call | What it does |
|---|---|
| `GET /` | The web page: ask a question, run a sync, see the documents. Its files are under `/static/` |
| `GET /health` | Says the service is up and whether it can reach OpenSearch |
| `POST /sync-drive` | Starts a sync in the background and answers 202 with a job id. New and changed files are indexed, unchanged ones skipped, deleted ones removed. Body `{"full": true}` rebuilds everything. `?wait=true` answers with the finished report instead |
| `GET /sync-drive/{job_id}` | How a sync is going, and its final report |
| `GET /documents` | The indexed documents |
| `POST /ask` | Answers `{"query": "..."}` from the documents. Optional `filters`: `file_name`, `doc_id`, `file_type` (`pdf`, `gdoc`, `docx`, `txt`, `md`), `modified_after` |

Status codes: 401 wrong or missing API key, 409 a sync is already running, 422 a bad request body,
502 the LLM failed, 503 OpenSearch or the Drive credentials are not available.

## Beyond the basics

| Feature | What it means here |
|---|---|
| Incremental sync | A file is downloaded again only if its modified time, checksum or name changed. Files removed from Drive are removed from the index |
| Async pipeline | The sync runs as a background job, several files at a time, while the API keeps answering |
| Metadata filtering | `/ask` can be limited by file name, file id, file type and modified date. The filter is applied inside the vector search |
| Caching | A repeated question is answered from memory in milliseconds. The cache is emptied when a sync changes the index |
| Guard against made-up answers | Weak matches never reach the LLM, and the LLM is told to say "not found" instead of guessing |
| API key | Set `API_KEY` and every endpoint except `/health` needs it in an `X-API-Key` header |
| Docker | One command starts OpenSearch and the API |
| Web page | A page at the base address for asking, syncing and listing documents. Plain HTML, CSS and JavaScript, with nothing loaded from another site |

## Settings

All settings are environment variables with defaults, listed with comments in
[.env.example](.env.example) and defined in [app/config.py](app/config.py). The ones you are most
likely to touch:

| Variable | Default | Meaning |
|---|---|---|
| `GDRIVE_FOLDER_ID` | empty | The folder to read. Required: a sync without it fails and says so |
| `GDRIVE_EXCLUDE_FOLDERS` | `Archive,Restricted` | Sub-folders with these names are not read at all. The sync report lists them under `skipped_folders`. Empty reads every folder |
| `LLM_MODEL` | `llama3.2:3b` | The model that writes the answers |
| `TOP_K` | `5` | How many chunks the LLM reads per question |
| `MIN_SCORE` | `0.5` | Chunks less similar than this are ignored |
| `CACHE_TTL_SECONDS` | `300` | How long an answer is remembered. `0` switches the cache off |
| `API_KEY` | empty | When set, callers must send it as `X-API-Key` |
| `ALLOWED_HOSTS` | `localhost,127.0.0.1` | The host names the API answers to. Any other `Host` header gets 400 |

## Test it

```bash
ruff check . && ruff format --check .
pytest -q
```

The tests need no Google account, no LLM and no model download: Drive is faked at the HTTP level and
the models are swapped for small deterministic stand-ins. The storage tests run against the OpenSearch
container when it is up and are skipped when it is not. CI runs all of this, with OpenSearch, on every
push.

## Layout

```
app/
  config.py            every setting
  filetypes.py         the file types the pipeline understands
  connectors/gdrive.py list and download from Google Drive
  processing/          extract.py, clean.py, chunker.py: bytes -> text -> chunks
  embedding/embedder.py text -> vectors, in batches
  search/store.py      OpenSearch: store chunks, vector search, sync state
  pipeline/            sync.py runs one sync, jobs.py runs it in the background
  rag/                 answer.py builds the prompt and the sources, llm.py calls the LLM, cache.py
  api/                 main.py (endpoints), schemas.py (request and reply shapes), security.py (API key)
  web/                 the web page: index.html, styles.css, app.js
tests/                 one file per module, plus fakes.py with the stand-ins
samples/               five made-up policy documents to try it with
docs/                  requirements, architecture, decisions, sample queries
video/                 a link to a screen recording of the service running
document.md            the whole project explained in plain language
```

## Before putting it on a server

The defaults are meant for one machine. Before other people can reach the API:

- Set `API_KEY` to a long random value and `ALLOWED_HOSTS` to the server's own name plus
  `localhost`, for example `api.example.com,localhost`. The container's health check calls the API
  as `localhost`, and without it Docker reports a working container as unhealthy.
- Put a reverse proxy with HTTPS in front of it (Caddy, nginx, or the hosting platform's own). The
  API speaks plain HTTP, so without one the key and the answers cross the network readable.
- Give OpenSearch a login: switch its security plugin back on or use a managed cluster, put the login
  in `OPENSEARCH_URL`, and do not publish port 9200.

## Known limits

- Scanned PDFs are reported as failed: there is no OCR. Sheets, slides and images are ignored.
- Folders named `Archive` or `Restricted` are not read (`GDRIVE_EXCLUDE_FOLDERS`). The service has
  no user accounts, so it cannot show a restricted file to some callers and hide it from others.
- A table in a PDF arrives as lines of numbers without column names. The row is found, but the
  model has to work out which number is which column.
- The default LLM is small. It sometimes uses an excerpt that only shares a word with the question.
  A larger model is a change of three settings.
- The embedding model is English-only.
- The job list and the answer cache live in the memory of one API process.
- The bundled OpenSearch runs without logins and listens on this machine only. It is a development
  setup, not a production one: any program on the machine can read and change the index.
- The people who can add files to the Drive folder are trusted. Size, page and text limits stop a
  crafted file from exhausting memory, but there is no time limit per file, so a PDF built to be slow
  can keep one sync busy for a long time.
- A document in the folder can contain text that tries to instruct the model. The prompt tells the
  model to treat excerpts as data, which lowers the risk but cannot remove it.
- `/docs` and the web page stay open when an API key is set. They show the shape of the API, not its
  data: the page has to be given the key before it can load anything.

## Docs

| File | What it holds |
|---|---|
| [document.md](document.md) | The whole project in plain language, step by step |
| [docs/SAMPLE_QUERIES.md](docs/SAMPLE_QUERIES.md) | Real questions and their output |
| [docs/REQUIREMENTS.md](docs/REQUIREMENTS.md) | What the system must do, with acceptance criteria |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | Components, data, request flow, failure cases |
| [docs/TECH_STACK.md](docs/TECH_STACK.md) | Each tool and why it was chosen |
| [docs/DECISIONS.md](docs/DECISIONS.md) | Decision log |
| [docs/ROADMAP.md](docs/ROADMAP.md) | Milestones |
| [docs/PROGRESS.md](docs/PROGRESS.md) | What is done and how it was checked |
| [docs/BEST_PRACTICES.md](docs/BEST_PRACTICES.md) | Coding conventions |
