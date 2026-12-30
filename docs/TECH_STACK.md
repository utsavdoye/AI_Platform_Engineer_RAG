# Tech stack

Every tool here is tied to a requirement in [REQUIREMENTS.md](REQUIREMENTS.md). Versions are the ones
installed and tested. Limits and prices were read from the official pages on 2026-12-29.

| Tool | Version | Needed for | Alternatives weighed | Why this one | What would change the choice |
|---|---|---|---|---|---|
| Python | 3.13 | Everything | - | The brief suggests it, and the PDF, embedding and search libraries are all Python | - |
| FastAPI + Uvicorn | 0.170 / 0.58 | FR-06, FR-07, FR-09 | Flask, Django | Checks request bodies for us, writes the API docs page, and is async, which the sync job needs | - |
| httpx | 0.29 | FR-01, FR-07 | `google-api-python-client`, `requests` | One async HTTP client for both Drive and the LLM. Async lets several downloads overlap, and `MockTransport` lets the tests fake Drive at the HTTP level | Needing many more Drive features than list, download and export |
| google-auth (+ requests) | 2.63 | FR-01 | Hand-written JWT signing | Google's own library turns the service-account key into an access token and refreshes it. `requests` is only its transport for that one call | - |
| pypdf | 7.4 | FR-02 | PyMuPDF, pdfplumber | BSD licence and pure Python. PyMuPDF extracts a little better but is AGPL, which is awkward for a company codebase | Multi-column or scanned PDFs: then PyMuPDF or an OCR step |
| sentence-transformers | 6.3 | FR-04 | OpenAI embeddings, Ollama embeddings | Named in the brief. Runs on a laptop CPU, costs nothing, no data leaves the machine, batches built in | A corpus too large to embed on CPU |
| `BAAI/bge-small-en-v1.5` | - | FR-04 | `all-MiniLM-L6-v2`, `bge-base` | 384 numbers per vector, 33M parameters, MIT licence, reads up to 512 tokens so a whole chunk fits. Trained for search rather than general similarity | Non-English documents: a multilingual model |
| OpenSearch | 3.10.1 | FR-05, FR-08, FR-10 | FAISS, Chroma, pgvector | The brief prefers it. k-NN search and metadata filters in one query, and it also holds the per-file sync state, so there is one datastore. Apache 2.0 | A single-file deployment with no Docker: then FAISS |
| opensearch-py | 3.2 | FR-05 | Raw HTTP | The official client, with a bulk helper | - |
| Ollama + `llama3.2:3b` | - | FR-07 | Any hosted LLM | Free, local, nothing to sign up for. The code speaks the OpenAI-style `/chat/completions` format, so another provider is three environment variables | Answer quality: a larger or hosted model |
| pytest | 9.2 | All | unittest | Standard, short tests | - |
| Ruff | 0.17 | Code quality | flake8 + black + isort | One fast tool for linting and formatting | - |
| Docker Compose | - | FR-05, FR-13 | Manual installs | One command starts OpenSearch and the API the same way on any machine | - |

## Not used, on purpose

- **LangChain / LlamaIndex.** The pipeline is six plain steps. A framework would hide exactly the parts
  this assignment is meant to show.
- **A second database.** Sync state lives in an OpenSearch index.
- **Redis.** The answer cache is a small in-process dictionary. One API process does not need more.
- **A front-end framework or a CSS library.** The web page is one HTML file, one stylesheet and one
  script, with no build step and nothing fetched from another site (DECISIONS 27).
- **Celery or a queue.** The sync job is an asyncio task. One job at a time does not need a broker.

## Limits that shaped the code

| Limit | Value | Where it shows up |
|---|---|---|
| Google Docs export size | 10 MB of exported content | A larger Google Doc fails with Google's own error and is reported per file |
| Drive API quota | 325,000 quota units per minute per user, no charge on the standard tier | Rate-limit answers (403 or 429) are retried with exponential backoff |
| Drive scope | `drive.readonly` is enough for list, download and export | The only scope requested |
| Embedding model input | 512 tokens | Chunks are capped at 220 words, about 300 tokens, plus a short header |
| Ollama API key | Ignored locally | `LLM_API_KEY` may stay empty for Ollama |

Sources: Google Drive API "Usage limits", "files.export" and "Export MIME types" pages, the
`BAAI/bge-small-en-v1.5` model card, and Ollama's "OpenAI compatibility" page.
