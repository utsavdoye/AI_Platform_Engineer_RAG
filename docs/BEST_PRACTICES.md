# Conventions

## Structure

- One job per file. The folder says which stage of the pipeline it belongs to.
- Only one file talks to each outside system: `connectors/gdrive.py` (Drive), `search/store.py`
  (OpenSearch), `rag/llm.py` (LLM).
- `processing/` has no network calls and no global state.
- The API layer checks input and shapes output. Logic lives below it.

## Settings

- Every tunable value is in `app/config.py` and can be set with an environment variable.
- Code reads `config.NAME` at call time, never copies it at import, so tests can change it.
- Secrets come from the environment or from `credentials/`, which git ignores.

## Naming

- Modules and functions: `snake_case`, a verb for functions (`list_files`, `embed_documents`).
- Constants: `UPPER_CASE`.
- Metadata field names match the brief: `doc_id`, `file_name`, `source`, `chunk_text`.

## Errors

- Each outside system has its own exception (`DriveError`, `LLMError`). The API maps them to a status
  code in one place.
- A failure in one file during sync is recorded and the sync goes on.
- Error messages say what to do next ("share the folder with ...") when that is known.
- Nothing is silently truncated or skipped. Skips are counted and reported.

## Tests

- Each acceptance criterion in REQUIREMENTS.md has at least one test.
- Unit tests run offline: Drive is a fake HTTP transport, OpenSearch is an in-memory stand-in, and
  `FAKE_MODELS=1` swaps the embedding model and the LLM for deterministic stand-ins.
- Tests that need a running OpenSearch are skipped when it is not reachable.
- `ruff check` and `ruff format --check` must pass.

## Comments

- A docstring on every module says what it is for.
- Inline comments explain why, not what.

## Git

- Small commits, one change each, pushed as they are made.
- The docs a change touches are updated in the same piece of work.
