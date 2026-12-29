"""The file types the pipeline understands, named by the MIME type Google Drive reports."""

FOLDER = "application/vnd.google-apps.folder"
GOOGLE_DOC = "application/vnd.google-apps.document"
PDF = "application/pdf"
DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
TEXT = "text/plain"
MARKDOWN = "text/markdown"
MARKDOWN_OLD = "text/x-markdown"  # some uploads carry this older label

SUPPORTED = {GOOGLE_DOC, PDF, DOCX, TEXT, MARKDOWN, MARKDOWN_OLD}
