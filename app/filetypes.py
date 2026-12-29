"""The file types the pipeline understands, named by the MIME type Google Drive reports."""

FOLDER = "application/vnd.google-apps.folder"
GOOGLE_DOC = "application/vnd.google-apps.document"
PDF = "application/pdf"
DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
TEXT = "text/plain"
MARKDOWN = "text/markdown"
MARKDOWN_OLD = "text/x-markdown"  # some uploads carry this older label

# the extension a downloaded copy is saved with (a Google Doc arrives exported as Markdown)
EXTENSIONS = {
    GOOGLE_DOC: ".md",
    PDF: ".pdf",
    DOCX: ".docx",
    TEXT: ".txt",
    MARKDOWN: ".md",
    MARKDOWN_OLD: ".md",
}
SUPPORTED = set(EXTENSIONS)

# the short names a caller may filter by (`"filters": {"file_type": "pdf"}`)
FILE_TYPES = {
    "pdf": [PDF],
    "gdoc": [GOOGLE_DOC],
    "docx": [DOCX],
    "txt": [TEXT],
    "md": [MARKDOWN, MARKDOWN_OLD],
}
