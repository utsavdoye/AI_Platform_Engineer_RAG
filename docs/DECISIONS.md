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

**16. `MIN_SCORE` is 0.5, measured on the sample documents.**
With `bge-small-en-v1.5` and the five files in `samples/`: 14 real questions scored 0.60 to 0.86 on
their best chunk, and all 14 found the right file first. Questions about nothing in the documents
(football, baking, physics) scored 0.42 to 0.47. Questions that sound close but have no answer ("what is
the office wifi password?") scored 0.52 to 0.67, so no threshold can catch those: the LLM's own "not
found" rule does, and did in every trial. 0.5 sits between the two clear groups and leans towards
answering.

**17. A section of one sentence is still its own chunk (`CHUNK_MIN_WORDS` = 12).**
The first value was 30. Policy documents are full of two-line sections, and those were being glued to
the next section under the wrong heading: "Can I work from home?" missed the Remote Work section because
it sat inside the Bereavement Leave chunk. At 12 the same question scores 0.70 on the right section.

**18. `/ask` also returns the excerpts.**
The brief asks for `answer` and `sources`. The answer contains markers like `[2]`, and they only mean
something if the reader can see excerpt 2, so the reply lists the excerpts with file, section, page and
score. It is also the quickest way to see why an answer came out the way it did.

**19. Filters are applied inside the vector search.**
Options: filter the results afterwards, filter inside the k-NN query.
Filtering afterwards can leave one chunk out of five, or none, although matching chunks exist further
down the ranking. Inside the query, OpenSearch returns the five nearest among the chunks that match.

**20. The cache key is the question (lower-cased, spaces squeezed) plus the filters, and a sync that
changes the index empties the whole cache.**
Options: expire by time only, clear per document, clear everything.
Time alone would serve an answer from a policy that has just been replaced. Clearing per document needs
a record of which answers used which chunks. The cache is small and cheap to refill, so it is cleared
in full after every sync except one that skipped every file. A sync in which a file failed counts as a
change, because the failure may have come after the index was already written to. An answer that was
still being written when the cache was emptied is not stored.

**21. In Docker, the LLM stays on the host.**
Options: an Ollama container in the compose file, Ollama on the host.
An Ollama container would download a 2 GB model on first start and, on a Mac, run without the GPU. The
API container reaches the host's Ollama through `host.docker.internal`. A hosted LLM needs no change to
the compose file, only the three `LLM_*` settings.

**22. A sync needs a folder id.**
Options: an empty `GDRIVE_FOLDER_ID` means "every file shared with the service account", or a sync
without it is refused.
The first was the original behaviour and looked convenient. But anyone who learns the service
account's address can share a file with it, and that file would then be indexed and quoted in answers.
With a folder, only the people who can edit that folder decide what the service reads.

**23. The API checks the Host header and the body size itself.**
Options: leave both to a reverse proxy, or do them in the app.
The normal way to run this is on one machine with no proxy and no API key, so the app is the only
place these checks can be. The Host check stops a web page from reaching the local API through a
domain that points at 127.0.0.1. The size check is there because FastAPI reads a request body before
the API-key check runs. Both are a few lines and cost nothing when a proxy is added later.

**24. Three findings of the security review are accepted, not fixed.**
Options for each: fix it now, or accept it as a known limit of a service that runs on one machine.
- The bundled OpenSearch has no login. It listens on 127.0.0.1 only, so the risk is another program
  on the same machine. Turning its security plugin on means certificates and a password in the
  compose file, which makes the setup harder for no gain on a laptop. The README says to turn it on,
  or to use a managed cluster, before the service goes on a server.
- There is no time limit per file. Size, page and text limits already stop a crafted file from
  exhausting memory. A time limit that really stops a stuck parser needs the parser in a separate
  process: a timeout around a thread leaves the thread running. The people who can add files to the
  folder are trusted (decision 22), so this waits until files come from people who are not.
- A document can contain text that tries to instruct the model. The prompt tells the model that
  excerpts are data, and an answer can only name files that were retrieved for the question. No
  prompt removes the risk fully. The damage stops at a wrong answer: the model has no tools and
  cannot change anything.

**25. Folders named Archive or Restricted are not read.**
Options: index everything in the folder, mark old or confidential files with metadata and filter
them when answering, or leave whole folders out at sync time.
Indexing everything gave two wrong results on a test folder. A question about the refund policy was
answered from the current policy and a superseded one in `Archive/` mixed together, and a question
about salaries was answered from a file in `Restricted/`. The service has no user accounts, so it
cannot decide who may see what: anything in the index can be read by every caller. A filter at
answer time would still store the restricted text, and the model would still have to be trusted to
tell an old version from a new one. Leaving the folder out is one check in the listing code and
nothing from it ever leaves Drive. The names are a setting, `GDRIVE_EXCLUDE_FOLDERS`, and the sync
report lists every folder that was left out, so the skip is never silent. Text such as
"Confidential" inside a file is not used as the signal: ordinary policies carry that word too.

**26. A table row is stored with its column names.**
Options: keep a table as the text the reader gives, keep it as Markdown rows, or write every value
next to the name of its column.
Measured with `llama3.2:3b` on a leave table: from loose cell text and from the Markdown row
`| Intern | 6 | 4 | 4 |` it answered 4 earned leaves, the number of another column. From
`Employment type: Intern | Earned: 6 | Casual: 4 | Sick: 4` it answered 6. A named row also stays
readable when a long table is split over two chunks, because it no longer needs the header row.
This works where the columns are known: Word tables and the Markdown tables of a Google Doc. A PDF
gives a table as lines of numbers with no cell borders, so those lines are only kept one per row
and are not taken for headings.
Every column name is written into every row, so naming has limits. A first-row cell longer than 60
characters is not used as a name, and naming stops once it has added 1,000,000 characters to one
document. Rows past a limit keep their own text, and so does a row that its names would make longer
than a chunk. A row that is longer than a chunk by itself is cut like ordinary text. Without these,
a file of 1 MB with one long "column name" above many short rows would ask for gigabytes of memory.

**27. The web page is three plain files, served by the API itself.**
Options: no page (the docs page and curl only), a page built with a framework such as React, or
plain HTML, CSS and JavaScript.
The brief asks for an API, so the page is an extra and must not get in its way. A framework would
add a build step, a second set of dependencies and code the owner did not write. Three plain files
need none of that, load nothing from another site and can be read from top to bottom.
The page is a caller like any other. It holds no data and uses `/ask`, `/sync-drive`, `/documents`
and `/health`. Answers, file names and excerpts come from documents and from the model, so the
script writes them as text and never as HTML, and the page is served with a
Content-Security-Policy that allows scripts and styles from the service only. Each of the two stops
a script hidden in a document, so a mistake in one is still caught by the other. The API key, when
one is set, is typed into the page and kept in memory only: anything in browser storage can be read
by every script that ever runs on the page.

**28. The page looks like a marked-up document, not like a chat app.**
Options: the usual look of an AI product (dark purple, glowing gradients, rounded cards), a plain
unstyled page, or a look taken from what the service does.
The service finds text and shows where an answer came from, which is what a person does with a
highlighter on a printout. So the page uses ink, paper and one highlighter yellow, and the yellow
has one job: it marks the citation numbers and the excerpt a number points to. Words from the
documents are set in a serif and the page's own words in the system font, so the two are never
mixed up. The layout is the familiar one for this kind of tool, a side panel for the index and a
work area for asking, because a reviewer should not have to learn where things are. Fonts come
from the computer itself, which keeps the rule of decision 27: nothing is loaded from another site.
