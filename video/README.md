# Demo video

A screen recording of the service running on a laptop, against a real Google Drive folder. It has
no sound.

**[Watch it on Google Drive](https://drive.google.com/file/d/1wOFutvn83A6-P1-0VTFAXuychHdlIxkF/view?usp=sharing)**
(`AI_PLATFORM_RAG_VIDEO.mov`)

The file is on Drive and not in this repository because of its size.

## What it shows

1. A sync of the Drive folder, started from the web page.
2. Questions typed into the page. Each answer comes with numbered citations and the files it was
   taken from.

## Reading the sync report

The report at the start says Found 11, Unchanged 7, Failed 4.

| Number | Meaning |
|---|---|
| Found 11 | Files seen in the Drive folder |
| Unchanged 7 | Files already in the index and not modified since, so they are not downloaded again |
| Failed 4 | Files that are broken on purpose, to test the service: a password-protected PDF, a corrupt PDF, an empty text file and a scanned PDF with no text layer. The page lists each one with its reason |

Two sub-folders, `Archive` and `Restricted`, are left out of the index by a setting. The report
names them.

The same folder, with questions and their output as text, is in
[docs/SAMPLE_QUERIES.md](../docs/SAMPLE_QUERIES.md) under "A harder folder".
