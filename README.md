# Drive RAG

Ask questions about the documents in a Google Drive folder and get answers with their sources.

The service connects to Google Drive, reads PDFs, Google Docs and text files, cuts them into chunks,
turns the chunks into vectors, stores them in OpenSearch, and answers questions from them with an LLM.

> Work in progress. [docs/PROGRESS.md](docs/PROGRESS.md) shows what is built so far.

## Run it

You need Python 3.13 and Docker.

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt
docker compose up -d opensearch
uvicorn app.api.main:app --reload
```

Then open http://127.0.0.1:8000/health. The API docs page is at http://127.0.0.1:8000/docs.

## Endpoints

| Call | What it does |
|---|---|
| `GET /health` | Says the service is up and whether it can reach OpenSearch |
| `POST /sync-drive` | Brings the index in line with the Drive folder: indexes new and changed files, skips unchanged ones, removes deleted ones. `{"full": true}` rebuilds everything |
| `GET /documents` | Lists the indexed documents |
| `POST /ask` | Answers `{"query": "..."}` from the documents, with the source files |

## Test it

```bash
ruff check . && ruff format --check .
pytest -q
```

The tests need no Google account and no model download. The storage tests use the OpenSearch
container when it is running and are skipped when it is not.

## Docs

| File | What it holds |
|---|---|
| [docs/REQUIREMENTS.md](docs/REQUIREMENTS.md) | What the system must do, with acceptance criteria |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | Components, data, request flow, failure cases |
| [docs/TECH_STACK.md](docs/TECH_STACK.md) | Each tool and why it was chosen |
| [docs/DECISIONS.md](docs/DECISIONS.md) | Decision log |
| [docs/ROADMAP.md](docs/ROADMAP.md) | Milestones |
| [docs/PROGRESS.md](docs/PROGRESS.md) | What is done and verified |
| [docs/BEST_PRACTICES.md](docs/BEST_PRACTICES.md) | Coding conventions |
