# Decisions

A dated log. Each entry: what was decided, what else was on the table, and why.

## 2026-12-29

**1. OpenSearch as the vector store.**
Options: OpenSearch, FAISS, both behind an interface.
The brief prefers OpenSearch. It does k-NN search and metadata filtering in one query and can also hold
the per-file sync state, so there is a single datastore. FAISS would need a second store for metadata
and state. Supporting both doubles the code for no gain to the user.

**2. Service account, not OAuth user login.**
Options: service account, OAuth consent flow.
A service account needs no browser step, so it works inside Docker and on a server. It only sees the
folder that is shared with it, which is the smallest access that does the job.

**3. Read-only Drive scope.**
The service never writes to Drive, so it asks for `drive.readonly` and nothing else.

**4. Drive's REST API through httpx, not `google-api-python-client`.**
Options: Google's client library, direct REST calls.
The service needs three calls: list, download, export. Direct calls with one async client let downloads
overlap and let the tests replace Drive with a fake transport. `google-auth` still handles the token.

**5. Google Docs are exported as Markdown.**
Options: plain text, Markdown, PDF.
Markdown keeps headings as `#` lines, so the chunker knows the section of every paragraph without
guessing. Plain text loses them.

**6. pypdf for PDFs.**
Options: pypdf, PyMuPDF.
pypdf is BSD-licensed and pure Python. PyMuPDF reads complex layouts better but is AGPL. Policy
documents are single-column text, which pypdf handles.

**7. `bge-small-en-v1.5` for embeddings.**
Options: `all-MiniLM-L6-v2`, `bge-small-en-v1.5`, a hosted embedding API.
It is small enough for a CPU, trained for search, and accepts 512 tokens, so a 220-word chunk is never
cut off. MiniLM stops at 256 tokens. A hosted API would cost money and send documents out.

**8. Sentence-aware chunks of at most 220 words with 40 words of overlap, split at headings.**
Options: fixed character windows, one chunk per paragraph, sentence packing.
Fixed windows cut sentences in half. Paragraphs vary too much in size. Packing whole sentences up to a
limit keeps each chunk readable and inside the embedding model's input size. The overlap keeps a fact
that straddles two chunks findable.

**9. The embedded text starts with the file name and section.**
A chunk such as "Requests must be made within 30 days" says nothing about refunds on its own. With
"refund_policy.pdf | Eligibility" in front, the vector carries the topic.

**10. The LLM is called through the OpenAI-style chat endpoint, default local Ollama.**
Options: one provider's SDK, the common `/chat/completions` format.
The brief says "any LLM". The common format works with Ollama and most hosted providers by changing
`LLM_BASE_URL`, `LLM_API_KEY` and `LLM_MODEL`. Ollama is the default because it is free and local.

**11. Two checks against made-up answers.**
First, if no chunk scores at least `MIN_SCORE`, the service refuses without calling the LLM. Second, the
prompt tells the model to reply with a fixed sentence when the excerpts do not hold the answer.

**12. Sync state in OpenSearch, not a separate database.**
Options: SQLite, a JSON file, an OpenSearch index.
The state is one small record per file. Keeping it next to the chunks means one thing to back up, and
the two cannot drift apart silently.

**13. In-memory answer cache and job list.**
Options: Redis, in-process.
There is one API process. A dictionary with a time limit is enough and adds no service. With several
processes this must move to Redis; the cache sits behind two functions so that is a small change.

**14. An API key, although the brief does not ask for one (FR-12).**
`/ask` spends LLM time and `/sync-drive` starts work. A deployed copy must not leave those open. The key
is optional so local use stays simple.

**15. No LangChain or LlamaIndex.**
The assignment tests understanding of the pipeline. Six plain functions show it better than a framework
call.
