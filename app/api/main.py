"""The HTTP API. Each endpoint checks its input, calls one function and shapes the output."""

from fastapi import FastAPI

app = FastAPI(
    title="Drive RAG",
    version="0.1.0",
    description="Ask questions about the documents in a Google Drive folder.",
)


@app.get("/health")
def health() -> dict:
    """Tells a caller (or Docker) that the process is up and answering."""
    return {"status": "ok"}
