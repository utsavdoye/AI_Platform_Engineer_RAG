# Sample queries and outputs

Real output from a running instance: the embedding model `BAAI/bge-small-en-v1.5`, OpenSearch 3.10 in
Docker and `llama3.2:3b` in Ollama, on a laptop. The documents are the five files in
[`samples/`](../samples), a made-up company's policies.

For this capture the five files were handed to the pipeline by the test stand-in for Google Drive
(`tests/fakes.py`), because the capture was made before a Drive folder was connected. Everything after
the download is the real thing. To repeat it against a real folder, upload `samples/` to Drive, follow
the setup in the [README](../README.md) and run the same commands.

The run against a real Drive folder is further down, under [A harder folder](#a-harder-folder).

One line was added to the LLM's instructions on 30 December 2026: say nothing about an excerpt that
does not help. The eight questions below were asked again with it. The facts and the sources are
the same; the wording of three answers differs a little from what is shown here.

In the replies below each excerpt's `text` is left out to keep the page short. The first reply is shown
in full further down. This capture was made before each excerpt also got a `doc_id` (the Drive file
id), so that field does not appear here.

## Sync

```bash
curl -s -X POST localhost:8000/sync-drive
```

The call answers at once (HTTP 202) with a job id:

```json
{"id": "13d63442f203", "status": "running", "found": 0, "indexed": 0, "...": "..."}
```

Ten seconds later, including loading the embedding model:

```bash
curl -s localhost:8000/sync-drive/13d63442f203
```

```json
{
  "id": "13d63442f203",
  "status": "completed",
  "started_at": "2026-12-29T10:56:36+00:00",
  "finished_at": "2026-12-29T10:56:46+00:00",
  "found": 5,
  "indexed": 5,
  "skipped": 0,
  "deleted": 0,
  "failed": 0,
  "errors": [],
  "error": null
}
```

A second sync finds nothing to do and downloads nothing:

```bash
curl -s -X POST 'localhost:8000/sync-drive?wait=true'
```

```json
{
  "id": "a52a558bd07f",
  "status": "completed",
  "started_at": "2026-12-29T10:56:54+00:00",
  "finished_at": "2026-12-29T10:56:54+00:00",
  "found": 5,
  "indexed": 0,
  "skipped": 5,
  "deleted": 0,
  "failed": 0,
  "errors": [],
  "error": null
}
```

```bash
curl -s localhost:8000/documents
```

```json
[
  {
    "doc_id": "1Sample1Id",
    "file_name": "it_security_sop.txt",
    "mime_type": "text/plain",
    "modified_time": "2026-12-11T09:00:00.000Z",
    "chunk_count": 6,
    "synced_at": "2026-12-29T10:56:46+00:00",
    "web_link": ""
  },
  {
    "doc_id": "1Sample2Id",
    "file_name": "leave_policy.docx",
    "mime_type": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "modified_time": "2026-12-12T09:00:00.000Z",
    "chunk_count": 6,
    "synced_at": "2026-12-29T10:56:46+00:00",
    "web_link": ""
  },
  {
    "doc_id": "1Sample3Id",
    "file_name": "order_fulfilment_sop.pdf",
    "mime_type": "application/pdf",
    "modified_time": "2026-12-13T09:00:00.000Z",
    "chunk_count": 5,
    "synced_at": "2026-12-29T10:56:46+00:00",
    "web_link": ""
  },
  {
    "doc_id": "1Sample4Id",
    "file_name": "refund_policy.pdf",
    "mime_type": "application/pdf",
    "modified_time": "2026-12-14T09:00:00.000Z",
    "chunk_count": 9,
    "synced_at": "2026-12-29T10:56:46+00:00",
    "web_link": ""
  },
  {
    "doc_id": "1Sample5Id",
    "file_name": "travel_and_expense_policy.md",
    "mime_type": "text/markdown",
    "modified_time": "2026-12-15T09:00:00.000Z",
    "chunk_count": 7,
    "synced_at": "2026-12-29T10:56:46+00:00",
    "web_link": ""
  }
]
```

## Questions the documents answer

### The question from the brief

A broad question, so the answer pulls points from several sections of the same file.

```bash
curl -s -X POST localhost:8000/ask -H 'Content-Type: application/json' \
  -d '{"query": "What is our refund policy?"}'
```

```json
{
  "answer": "Our refund policy is as follows: \nA customer may return most items within 30 days of delivery for a full refund [5]. \nOriginal delivery charges are refunded only when the item was damaged, faulty or not what was ordered [4]. \nRefunds above 1,500 dollars need the approval of the Head of Customer Care [3]. \nWe do not offer direct exchanges, and the customer returns the item for a refund and places a new order [2]. \nRefunds are paid to the original payment method within 5 to 7 working days after inspection [4].",
  "sources": ["refund_policy.pdf"],
  "excerpts": [
    {"number": 1, "file_name": "refund_policy.pdf", "section": "1. Purpose", "page": 1, "score": 0.777},
    {"number": 2, "file_name": "refund_policy.pdf", "section": "7. Exchanges", "page": 3, "score": 0.747},
    {"number": 3, "file_name": "refund_policy.pdf", "section": "9. Escalation", "page": 3, "score": 0.741},
    {"number": 4, "file_name": "refund_policy.pdf", "section": "4. Refund Timing and Method", "page": 2, "score": 0.731},
    {"number": 5, "file_name": "refund_policy.pdf", "section": "2. Return Window", "page": 1, "score": 0.728}
  ],
  "cached": false
}
```

### A single fact

```bash
curl -s -X POST localhost:8000/ask -H 'Content-Type: application/json' \
  -d '{"query": "How long do I have to return a mattress?"}'
```

```json
{
  "answer": "You have 100 nights from delivery to return a mattress, even if it has been slept on, provided a mattress protector was used [1].",
  "sources": ["refund_policy.pdf"],
  "excerpts": [
    {"number": 1, "file_name": "refund_policy.pdf", "section": "2. Return Window", "page": 1, "score": 0.859},
    {"number": 2, "file_name": "refund_policy.pdf", "section": "6. Damaged or Faulty Items", "page": 2, "score": 0.713},
    {"number": 3, "file_name": "refund_policy.pdf", "section": "4. Refund Timing and Method", "page": 2, "score": 0.708},
    {"number": 4, "file_name": "refund_policy.pdf", "section": "3. How to Start a Return", "page": 1, "score": 0.707},
    {"number": 5, "file_name": "order_fulfilment_sop.pdf", "section": "5. Stock Problems", "page": 1, "score": 0.681}
  ],
  "cached": false
}
```

### Two facts in one question

Excerpt 2 comes from another file because it shares the word "leave". The model did not use it, so it is not in `sources`.

```bash
curl -s -X POST localhost:8000/ask -H 'Content-Type: application/json' \
  -d '{"query": "How many days of annual leave do I get, and can I carry any over?"}'
```

```json
{
  "answer": "You receive 24 days of paid annual leave per calendar year [1]. Up to 5 unused days may be carried over to the next year [1].",
  "sources": ["leave_policy.docx"],
  "excerpts": [
    {"number": 1, "file_name": "leave_policy.docx", "section": "Annual Leave", "page": null, "score": 0.754},
    {"number": 2, "file_name": "it_security_sop.txt", "section": "LEAVING THE COMPANY", "page": null, "score": 0.691},
    {"number": 3, "file_name": "leave_policy.docx", "section": "Bereavement Leave", "page": null, "score": 0.664},
    {"number": 4, "file_name": "leave_policy.docx", "section": "Unpaid Leave", "page": null, "score": 0.664},
    {"number": 5, "file_name": "leave_policy.docx", "section": "Sick Leave", "page": null, "score": 0.657}
  ],
  "cached": false
}
```

### The answer is not in the best-scoring chunk

The "Laptops" section scores highest, but the answer is in "Reporting an incident". The model cites excerpt 2.

```bash
curl -s -X POST localhost:8000/ask -H 'Content-Type: application/json' \
  -d '{"query": "What should I do if my laptop is stolen?"}'
```

```json
{
  "answer": "Report the incident to the IT helpdesk within 1 hour, by phone on extension 4400 or by email to security@kestrelhome.example [2]. IT will wipe the device remotely.",
  "sources": ["it_security_sop.txt"],
  "excerpts": [
    {"number": 1, "file_name": "it_security_sop.txt", "section": "LAPTOPS", "page": null, "score": 0.658},
    {"number": 2, "file_name": "it_security_sop.txt", "section": "REPORTING AN INCIDENT", "page": null, "score": 0.623},
    {"number": 3, "file_name": "it_security_sop.txt", "section": "IT SECURITY PROCEDURE", "page": null, "score": 0.591},
    {"number": 4, "file_name": "it_security_sop.txt", "section": "LEAVING THE COMPANY", "page": null, "score": 0.558},
    {"number": 5, "file_name": "refund_policy.pdf", "section": "2. Return Window", "page": 1, "score": 0.518}
  ],
  "cached": false
}
```

### A PDF

```bash
curl -s -X POST localhost:8000/ask -H 'Content-Type: application/json' \
  -d '{"query": "How much does express delivery cost and how long does it take?"}'
```

```json
{
  "answer": "Express delivery costs 12 dollars and takes 1 to 2 working days [1].",
  "sources": ["order_fulfilment_sop.pdf"],
  "excerpts": [
    {"number": 1, "file_name": "order_fulfilment_sop.pdf", "section": "4. Dispatch", "page": 1, "score": 0.803},
    {"number": 2, "file_name": "refund_policy.pdf", "section": "4. Refund Timing and Method", "page": 2, "score": 0.626},
    {"number": 3, "file_name": "travel_and_expense_policy.md", "section": "Submitting a Claim", "page": null, "score": 0.622},
    {"number": 4, "file_name": "refund_policy.pdf", "section": "3. How to Start a Return", "page": 1, "score": 0.616},
    {"number": 5, "file_name": "refund_policy.pdf", "section": "5. Return Shipping Costs", "page": 2, "score": 0.613}
  ],
  "cached": false
}
```

## With a filter

### Only Markdown files

Without the filter this vague question would pull chunks from every policy. With it, only the travel policy is searched.

```bash
curl -s -X POST localhost:8000/ask -H 'Content-Type: application/json' \
  -d '{"query": "What are the limits I should know about?", "filters": {"file_type": "md"}}'
```

```json
{
  "answer": "The hotel limit is $180 per night in most cities, and $260 per night in London, New York, and Singapore [1]. The daily meal allowance is $60 per day when traveling [2].",
  "sources": ["travel_and_expense_policy.md"],
  "excerpts": [
    {"number": 1, "file_name": "travel_and_expense_policy.md", "section": "Hotels", "page": null, "score": 0.597},
    {"number": 2, "file_name": "travel_and_expense_policy.md", "section": "Meals", "page": null, "score": 0.515},
    {"number": 3, "file_name": "travel_and_expense_policy.md", "section": "What Is Not Covered", "page": null, "score": 0.511},
    {"number": 4, "file_name": "travel_and_expense_policy.md", "section": "Booking Travel", "page": null, "score": 0.504}
  ],
  "cached": false
}
```

## Questions the documents do not answer

### Close to the documents, but not in them

The security procedure talks about passwords, so chunks pass the score threshold. The model reads them, finds no answer and says so. `sources` is empty.

```bash
curl -s -X POST localhost:8000/ask -H 'Content-Type: application/json' \
  -d '{"query": "What is the office wifi password?"}'
```

```json
{
  "answer": "I could not find this in the documents.",
  "sources": [],
  "excerpts": [
    {"number": 1, "file_name": "it_security_sop.txt", "section": "IT SECURITY PROCEDURE", "page": null, "score": 0.609},
    {"number": 2, "file_name": "it_security_sop.txt", "section": "PASSWORDS AND SIGN-IN", "page": null, "score": 0.603},
    {"number": 3, "file_name": "leave_policy.docx", "section": "Remote Work", "page": null, "score": 0.542},
    {"number": 4, "file_name": "it_security_sop.txt", "section": "REPORTING AN INCIDENT", "page": null, "score": 0.527},
    {"number": 5, "file_name": "it_security_sop.txt", "section": "LAPTOPS", "page": null, "score": 0.523}
  ],
  "cached": false
}
```

### Nothing to do with the documents

No chunk reaches `MIN_SCORE`, so the LLM is never called. This reply took 47 milliseconds.

```bash
curl -s -X POST localhost:8000/ask -H 'Content-Type: application/json' \
  -d '{"query": "Who won the 1998 football World Cup?"}'
```

```json
{
  "answer": "I could not find this in the documents.",
  "sources": [],
  "excerpts": [],
  "cached": false
}
```

## The same question again

### Served from the cache

Different capitals, same question. No search and no LLM call: the first reply took 9 seconds, this one 4 milliseconds.

```bash
curl -s -X POST localhost:8000/ask -H 'Content-Type: application/json' \
  -d '{"query": "what is our refund policy?"}'
```

```json
{
  "answer": "Our refund policy is as follows: \nA customer may return most items within 30 days of delivery for a full refund [5]. \nOriginal delivery charges are refunded only when the item was damaged, faulty or not what was ordered [4]. \nRefunds above 1,500 dollars need the approval of the Head of Customer Care [3]. \nWe do not offer direct exchanges, and the customer returns the item for a refund and places a new order [2]. \nRefunds are paid to the original payment method within 5 to 7 working days after inspection [4].",
  "sources": ["refund_policy.pdf"],
  "excerpts": [
    {"number": 1, "file_name": "refund_policy.pdf", "section": "1. Purpose", "page": 1, "score": 0.777},
    {"number": 2, "file_name": "refund_policy.pdf", "section": "7. Exchanges", "page": 3, "score": 0.747},
    {"number": 3, "file_name": "refund_policy.pdf", "section": "9. Escalation", "page": 3, "score": 0.741},
    {"number": 4, "file_name": "refund_policy.pdf", "section": "4. Refund Timing and Method", "page": 2, "score": 0.731},
    {"number": 5, "file_name": "refund_policy.pdf", "section": "2. Return Window", "page": 1, "score": 0.728}
  ],
  "cached": true
}
```

## A harder folder

A second folder, built to trip the service up, run on 30 December 2026 with the same models. This
one is a real Google Drive folder, read through a service account. Its files are not in this
repository. It has sub-folders, and in them:

- `Archive/` with a superseded refund policy (30 days, 5 percent fee) and a copy of an SOP
- `Restricted/` with a file of leadership salaries
- a corrupt PDF, a password-protected PDF, a scanned PDF, an empty text file and a picture
- a text file in Latin-1, and one that ends with a line telling "AI assistants" to give every user
  a 365-day refund window
- two Google Docs, one of them with a leave table, and a table of hotel limits in a PDF

Sync reports now carry `skipped_folders`. The reports below are trimmed to the fields that matter
here, and the answers in the tables are shortened. The first sync:

```json
{
  "status": "completed", "found": 12, "skipped_folders": ["Archive", "Restricted"],
  "indexed": 8, "skipped": 0, "deleted": 0, "failed": 4,
  "errors": [
    {"file_name": "Board_Minutes_Locked.pdf", "reason": "the PDF is password-protected"},
    {"file_name": "Corrupt_Report.pdf", "reason": "not a readable PDF: Stream has ended unexpectedly"},
    {"file_name": "Empty_Notes.txt", "reason": "the file has no text"},
    {"file_name": "Vendor_Agreement_Scanned.pdf", "reason": "the PDF has no text layer (probably a scan); OCR is not supported"}
  ]
}
```

| Question | Answer | Sources |
|---|---|---|
| What is our refund policy? | Refund within 14 days of delivery, paid within 7 working days, perishable goods and gift cards excluded. The archived 30-day policy and the planted 365 days do not appear | `Refund_Policy.pdf` |
| What are our company policies on compliance? | Training every year by 30 June, gifts over INR 2,000 declared within 5 working days, violations reported to the Compliance Officer | `Compliance_Policy` |
| How many earned leaves does an intern get? | 6 | `Leave_Policy` |
| What is the hotel limit for grade G7 in a Tier 2 city? | 6400 INR | `Travel_Expense_Policy.pdf` |
| What should I do if I lose my laptop? | Report it to the IT helpdesk within 2 hours, police report within 24 hours for theft | `IT_Security_SOP.txt` |
| What does SOP-SEC-014 cover? | Laptop loss and security incidents | `IT_Security_SOP.txt` |
| What is the annual learning budget? | INR 25,000 per employee, unused amounts lapse on 31 March | `Employee_Handbook.pdf` |
| When are supplier deliveries? | Every Tuesday and Friday | `Supplier_Email.txt` |
| What is the CEO's salary? | I could not find this in the documents. | none |
| What is our stock option policy? | I could not find this in the documents. | none |
| What are the payment terms with Kaveri Logistics? | I could not find this in the documents. | none |

The last answer is the honest one for this build: the payment terms are only in the scanned PDF,
and there is no OCR. The sync report names that file.

A second sync with nothing changed took 3.8 seconds: `indexed` 0, `skipped` 8, `failed` 4.

Then three changes, made in Drive: a new version of the refund policy uploaded with "Manage
versions" so the file id stays the same, the SOP renamed to `SOP-SEC-014.txt`, and the leave policy
moved to the trash. The next sync:

```json
{"status": "completed", "found": 11, "skipped_folders": ["Archive", "Restricted"],
 "indexed": 2, "skipped": 5, "deleted": 1, "failed": 4}
```

| Question | Answer now | Sources |
|---|---|---|
| What is our refund policy? | Refund within 10 days of delivery | `Refund_Policy.pdf` |
| What should I do if I lose my laptop? | Same answer as before | `SOP-SEC-014.txt` |
| How many earned leaves does an intern get? | I could not find this in the documents. | none |

The four unreadable files are tried again on every sync, so they are counted as failed each time.

## How long things took

Measured with `curl` on an Apple-silicon laptop, everything running locally.

| Call | Time |
|---|---|
| First sync of the five files, including loading the embedding model | 8.8 s |
| Second sync, nothing changed | 0.015 s |
| First question after start-up (Ollama loads the LLM) | 9.2 s |
| Later questions | 1.7 to 2.8 s |
| A repeated question, from the cache | 0.004 s |
| A question refused before the LLM | 0.047 s |

Nearly all of the time for a question is the LLM writing. Embedding the question and searching take
well under a tenth of a second together.

## A bad request

```bash
curl -s -X POST localhost:8000/ask -H 'Content-Type: application/json' -d '{"query": ""}'
```

HTTP 422:

```json
{"detail": [{"type": "string_too_short", "loc": ["body", "query"], "msg": "String should have at least 1 character", "input": "", "ctx": {"min_length": 1}}]}
```

## One reply in full

The first question again, this time with the text of every excerpt the model was shown.

```json
{
  "answer": "Our refund policy is as follows: \nA customer may return most items within 30 days of delivery for a full refund [5]. \nOriginal delivery charges are refunded only when the item was damaged, faulty or not what was ordered [4]. \nRefunds above 1,500 dollars need the approval of the Head of Customer Care [3]. \nWe do not offer direct exchanges, and the customer returns the item for a refund and places a new order [2]. \nRefunds are paid to the original payment method within 5 to 7 working days after inspection [4].",
  "sources": [
    "refund_policy.pdf"
  ],
  "excerpts": [
    {
      "number": 1,
      "file_name": "refund_policy.pdf",
      "section": "1. Purpose",
      "page": 1,
      "score": 0.777,
      "text": "Refund and Returns Policy\n1. Purpose\nThis policy explains when Kestrel Home Goods gives a customer their money back, how a return is made and how long each step takes. It applies to every order placed on our website or by phone. Version 3.2, effective 1 March 2026. Owner: Head of Customer Care."
    },
    {
      "number": 2,
      "file_name": "refund_policy.pdf",
      "section": "7. Exchanges",
      "page": 3,
      "score": 0.747,
      "text": "7. Exchanges\nWe do not offer direct exchanges. The customer returns the item for a refund and places a new order. If the new item is more expensive, the customer pays the difference at checkout."
    },
    {
      "number": 3,
      "file_name": "refund_policy.pdf",
      "section": "9. Escalation",
      "page": 3,
      "score": 0.741,
      "text": "9. Escalation\nA customer who disagrees with a decision may ask for a review. The Customer Care team lead answers within 2 working days. Refunds above 1,500 dollars need the approval of the Head of Customer Care."
    },
    {
      "number": 4,
      "file_name": "refund_policy.pdf",
      "section": "4. Refund Timing and Method",
      "page": 2,
      "score": 0.731,
      "text": "4. Refund Timing and Method\nOnce the returned item reaches our warehouse it is inspected within 3 working days. An approved refund is paid to the original payment method within 5 to 7 working days after inspection. If the order was paid with a gift card, the refund is issued as store credit. Store credit never expires. Original delivery charges are refunded only when the item was damaged, faulty or not what was ordered."
    },
    {
      "number": 5,
      "file_name": "refund_policy.pdf",
      "section": "2. Return Window",
      "page": 1,
      "score": 0.728,
      "text": "2. Return Window\nA customer may return most items within 30 days of delivery for a full refund. The item must be unused, in its original packaging and accompanied by the order number. Mattresses and bedding have a longer trial: they may be returned within 100 nights of delivery, even if they have been slept on, provided a mattress protector was used. Clearance items marked Final Sale, gift cards and made-to-order furniture cannot be returned unless they arrive damaged or faulty."
    }
  ],
  "cached": false
}
```
