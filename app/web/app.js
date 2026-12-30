"use strict";

// The page uses the same endpoints as curl or a script would: /ask, /sync-drive, /documents and
// /health. Everything that comes from a document or from the model is put on the page with
// textContent, never as HTML, so text inside a file can never turn into markup or script here.

const $ = (id) => document.getElementById(id);

const FILE_TYPES = {
  "application/pdf": "PDF",
  "application/vnd.google-apps.document": "Google Doc",
  "application/vnd.openxmlformats-officedocument.wordprocessingml.document": "Word",
  "text/plain": "Text",
  "text/markdown": "Markdown",
};

let apiKey = ""; // kept in this variable only: reloading or closing the tab forgets it
let links = new Map(); // Drive file id -> the file's address in Drive, from GET /documents

// ---- small helpers -------------------------------------------------------------------------

function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

function show(node, text) {
  if (text !== undefined) node.textContent = text;
  node.hidden = false;
}

function hide(node) {
  node.hidden = true;
}

// A button shows that work is going on and cannot be pressed twice while it is.
function setBusy(button, busy) {
  button.disabled = busy;
  button.setAttribute("aria-busy", String(busy));
  button.textContent = busy ? button.dataset.busy : button.dataset.idle;
}

// One call to the API. Sending `body` makes it a POST. A reply that is not 2xx becomes an Error
// whose message is fit to show to a person.
async function api(path, body) {
  const options = { headers: {} };
  if (body !== undefined) {
    options.method = "POST";
    options.headers["Content-Type"] = "application/json";
    options.body = JSON.stringify(body);
  }
  if (apiKey) options.headers["X-API-Key"] = apiKey;

  let response;
  try {
    response = await fetch(path, options);
  } catch {
    throw new Error("Could not reach the service. Is it still running?");
  }
  const data = await response.json().catch(() => null);
  if (response.ok) return data;
  if (response.status === 401) show($("key-card"));
  throw new Error(reason(response.status, data));
}

function reason(status, data) {
  const detail = data && data.detail;
  if (status === 401) return "This server needs an API key. Enter it in the API key box.";
  if (Array.isArray(detail)) return detail.map((d) => d.msg).join(" "); // 422: one entry per field
  if (typeof detail === "string") return detail;
  return `The service answered with an error (${status}).`;
}

// A link is used only when it is an ordinary https address. Anything else, such as a
// "javascript:" address, is shown as plain text instead.
function safeLink(url) {
  try {
    return new URL(url).protocol === "https:" ? url : null;
  } catch {
    return null;
  }
}

function fileName(name, docId) {
  const url = safeLink(links.get(docId));
  if (!url) return el("span", "file", name);
  const link = el("a", "file", name);
  link.href = url;
  link.target = "_blank";
  link.rel = "noopener noreferrer"; // the opened tab gets no handle on this page
  return link;
}

// ---- service status ------------------------------------------------------------------------

async function checkHealth() {
  let state = "down";
  let text = "Service unreachable";
  try {
    const health = await api("/health");
    state = health.opensearch === "up" ? "up" : "down";
    text = state === "up" ? "Search index online" : "Search index offline";
  } catch {
    // keep "unreachable"
  }
  $("health").dataset.state = state;
  $("health-text").textContent = text;
}

// ---- documents -----------------------------------------------------------------------------

async function loadDocuments() {
  hide($("docs-error"));
  try {
    const docs = await api("/documents");
    links = new Map(docs.map((d) => [d.doc_id, d.web_link]));
    $("docs").replaceChildren(...docs.map(documentRow));
    $("docs-count").textContent = docs.length ? String(docs.length) : "";
    $("docs-empty").hidden = docs.length > 0;
  } catch (error) {
    show($("docs-error"), error.message);
  }
}

function documentRow(doc) {
  const facts = [
    FILE_TYPES[doc.mime_type] || "File",
    `${doc.chunk_count} ${doc.chunk_count === 1 ? "chunk" : "chunks"}`,
  ];
  const changed = doc.modified_time ? new Date(doc.modified_time) : null;
  if (changed && !Number.isNaN(changed.getTime())) {
    facts.push(`changed ${changed.toLocaleDateString(undefined, { dateStyle: "medium" })}`);
  }
  const row = el("li", "doc");
  row.append(fileName(doc.file_name, doc.doc_id), el("p", "doc-facts", facts.join(" · ")));
  return row;
}

// ---- asking --------------------------------------------------------------------------------

async function ask(event) {
  event.preventDefault();
  const button = $("ask-button");
  if (button.disabled) return; // Enter was pressed again while an answer is on its way
  hide($("ask-error"));

  const query = $("question").value.trim();
  if (!query) {
    show($("ask-error"), "Type a question first.");
    $("question").focus();
    return;
  }
  const type = $("file-type").value;

  setBusy(button, true);
  const started = performance.now();
  const clock = showWaiting(query, started);
  try {
    const reply = await api("/ask", type ? { query, filters: { file_type: type } } : { query });
    showAnswer(reply, (performance.now() - started) / 1000);
  } catch (error) {
    hide($("answer"));
    show($("ask-error"), error.message);
  } finally {
    clearInterval(clock);
    setBusy(button, false);
  }
}

// While the answer is on its way the question is already shown as its heading, with grey lines
// where the text will be and a count of the seconds. A slow first answer then does not look like
// a page that has stopped working.
function showWaiting(query, started) {
  hide($("intro"));
  hide($("answer-body"));
  hide($("wait-note"));
  $("answer-title").textContent = query;
  $("wait-seconds").textContent = "";
  show($("answer-wait"));
  show($("answer"));
  return setInterval(() => {
    const seconds = Math.round((performance.now() - started) / 1000);
    $("wait-seconds").textContent = `${seconds} s`;
    if (seconds >= 6) show($("wait-note"));
  }, 1000);
}

function showAnswer(reply, seconds) {
  const numbers = new Set(reply.excerpts.map((e) => e.number));
  const cited = new Set();

  // The answer names its sources as [1], [2]. Each number that matches an excerpt becomes a
  // button that opens it; the rest of the answer stays plain text.
  const isNumber = (piece) => /^\[\d+\]$/.test(piece || "");
  const pieces = reply.answer.split(/(\[\d+\])/).filter(Boolean);
  const nodes = [];
  let keep = null; // a number and the word before it, held together so no line starts with a number
  pieces.forEach((words, i) => {
    let piece = words;
    if (isNumber(piece)) {
      const number = Number(piece.slice(1, -1));
      let node = document.createTextNode(piece); // a number that matches no excerpt stays as written
      if (numbers.has(number)) {
        cited.add(number);
        node = el("button", "cite", String(number));
        node.type = "button";
        node.setAttribute("aria-label", `Open excerpt ${number}`);
        node.addEventListener("click", () => openExcerpt(number));
      }
      if (keep) keep.append(node);
      else nodes.push(node);
      return;
    }
    if (keep && !piece.trim() && isNumber(pieces[i + 1])) {
      keep.append("\u202f"); // only a space between two numbers: they stay together
      return;
    }
    const mark = keep && piece.match(/^[.,;:!?)]+/); // a full stop right after a number stays with it
    if (mark) {
      keep.append(mark[0]);
      piece = piece.slice(mark[0].length);
    }
    // The last word is found by stepping back from the end, 25 letters at most. A search with a
    // pattern would start again at every letter of a very long answer and freeze the page.
    const text = piece.trimEnd();
    let cut = text.length; // where the last word starts
    while (cut > 0 && text.length - cut <= 24 && text[cut - 1].trim()) cut -= 1;
    const lastWord = text.slice(cut);
    if (!isNumber(pieces[i + 1]) || lastWord.length > 24) {
      keep = null;
      nodes.push(document.createTextNode(piece));
      return;
    }
    // the words before a number: the last one moves into a span that cannot be split over two lines
    keep = el("span", "keep", lastWord + (text.length < piece.length ? "\u202f" : ""));
    nodes.push(document.createTextNode(text.slice(0, cut)), keep);
  });
  $("answer-text").replaceChildren(...nodes);
  $("answer-meta").textContent = `${seconds.toFixed(1)} s${reply.cached ? " · from the cache" : ""}`;

  // a source is linked through an excerpt the answer cites, so that of two files with the same
  // name the link opens the one the answer came from
  const citedOnes = reply.excerpts.filter((e) => cited.has(e.number));
  const idOf = new Map(citedOnes.map((e) => [e.file_name, e.doc_id]));
  const sources = reply.sources.map((name) => {
    const chip = el("li", "chip");
    chip.append(fileName(name, idOf.get(name)));
    return chip;
  });
  $("sources").replaceChildren(...sources);
  $("no-sources").hidden = sources.length > 0;

  $("excerpts").replaceChildren(...reply.excerpts.map((e) => excerptBox(e, cited.has(e.number))));
  $("excerpts-block").hidden = reply.excerpts.length === 0;

  hide($("intro"));
  hide($("answer-wait"));
  show($("answer-body"));
  show($("answer"));
  $("answer-title").focus(); // moves a screen reader, and the view, to the new answer
}

function excerptBox(excerpt, cited) {
  const where = [
    excerpt.section,
    excerpt.page === null ? "" : `page ${excerpt.page}`,
    `match ${excerpt.score.toFixed(2)}`,
  ];
  const head = el("span", "excerpt-head");
  head.append(
    el("span", "excerpt-file", excerpt.file_name),
    el("span", "excerpt-where", where.filter(Boolean).join(" · ")),
  );
  const summary = el("summary");
  summary.append(el("span", "cite still", String(excerpt.number)), head);
  if (cited) summary.append(el("span", "tag", "cited"));

  // the text sits in a span of its own so the highlighter can follow its lines
  const text = el("p", "excerpt-text");
  text.append(el("span", "", excerpt.text));

  const box = el("details", cited ? "excerpt cited" : "excerpt");
  box.id = `excerpt-${excerpt.number}`;
  box.open = cited; // what the answer rests on is open from the start, the rest is one click away
  box.append(summary, text);
  return box;
}

function openExcerpt(number) {
  const box = $(`excerpt-${number}`);
  const calm = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  // only the excerpt the pressed number points to is marked with the highlighter
  for (const other of document.querySelectorAll(".excerpt.active")) other.classList.remove("active");
  void box.offsetWidth; // lets the highlighter run again when the same number is pressed twice
  box.classList.add("active");
  box.open = true;
  box.scrollIntoView({ behavior: calm ? "auto" : "smooth", block: "center" });
  box.querySelector("summary").focus({ preventScroll: true });
}

// ---- syncing -------------------------------------------------------------------------------

async function sync() {
  const button = $("sync-button");
  hide($("sync-error"));
  setBusy(button, true);
  try {
    // The API answers at once with a job. The page then asks once a second how it is going.
    let job = await api("/sync-drive", { full: $("full").checked });
    showJob(job);
    while (job.status === "running") {
      await new Promise((done) => setTimeout(done, 1000));
      job = await api(`/sync-drive/${encodeURIComponent(job.id)}`);
      showJob(job);
    }
    await loadDocuments();
  } catch (error) {
    show($("sync-error"), error.message);
  } finally {
    setBusy(button, false);
  }
}

function showJob(job) {
  const seconds = job.finished_at ? (new Date(job.finished_at) - new Date(job.started_at)) / 1000 : null;
  const status = {
    running: "Reading the folder",
    completed: seconds === null ? "Finished" : `Finished in ${seconds.toFixed(1)} s`,
    failed: `Stopped: ${job.error || "the sync failed"}`,
  };
  $("sync-status").textContent = status[job.status] || job.status;
  $("sync-status").dataset.state = job.status;

  const counts = [
    ["Found", job.found],
    ["Indexed", job.indexed],
    ["Unchanged", job.skipped],
    ["Removed", job.deleted],
    ["Failed", job.failed],
  ];
  const boxes = counts.map(([label, value]) => {
    const box = el("div", "stat");
    if (label === "Failed" && value > 0) box.dataset.warn = ""; // shown in the warning colour
    box.append(el("dt", "", label), el("dd", "", String(value)));
    return box;
  });
  $("sync-stats").replaceChildren(...boxes);

  $("sync-folders").textContent = `Folders left out: ${job.skipped_folders.join(", ")}`;
  $("sync-folders").hidden = job.skipped_folders.length === 0;

  const problems = job.errors.map((problem) => {
    const row = el("li");
    row.append(el("strong", "", problem.file_name), document.createTextNode(`: ${problem.reason}`));
    return row;
  });
  $("sync-errors").replaceChildren(...problems);
  $("sync-errors-title").hidden = problems.length === 0;
  show($("sync-report"));
}

// ---- API key -------------------------------------------------------------------------------

function useKey(event) {
  event.preventDefault();
  apiKey = $("api-key").value;
  $("api-key").value = "";
  hide($("key-card"));
  hide($("ask-error"));
  loadDocuments();
}

// ---- start ---------------------------------------------------------------------------------

$("ask-form").addEventListener("submit", ask);
$("question").addEventListener("keydown", (event) => {
  if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
    event.preventDefault();
    $("ask-form").requestSubmit();
  }
});
$("sync-button").addEventListener("click", sync);
$("docs-refresh").addEventListener("click", loadDocuments);
$("key-form").addEventListener("submit", useKey);

checkHealth();
loadDocuments();
