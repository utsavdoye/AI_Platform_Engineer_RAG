# Roadmap

Requirement IDs refer to [REQUIREMENTS.md](REQUIREMENTS.md). Status is tracked in
[PROGRESS.md](PROGRESS.md).

## M0 Foundation

Folders, settings, linting, tests, `.env.example`, and a health check that runs.

## M1 Ingest

- FR-01 Google Drive connector
- FR-02 Text extraction and cleaning
- FR-03 Chunking with metadata
- FR-04 Embeddings
- FR-05 Vector storage and search
- FR-06 Sync pipeline and `POST /sync-drive`

## M2 Ask

- FR-07 Grounded answers and `POST /ask`

## M3 Beyond the basics

- FR-08 Incremental sync
- FR-09 Async pipeline
- FR-10 Metadata filtering
- FR-11 Caching
- FR-12 API key
- FR-14 Folders left out of the index
- FR-15 Web page

## M4 Ship

- FR-13 Docker
- Sample documents, sample queries and outputs
- Plain-language guide (`document.md`)
- Security review

## Later

- A deployed version
- Hybrid keyword + vector search, and a re-ranking step
- OCR for scanned PDFs
