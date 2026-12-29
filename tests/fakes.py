"""Stand-ins for the outside world, so the tests need no Google account and no OpenSearch."""

import httpx

from app.connectors.gdrive import GOOGLE_DOC, DriveClient


def drive_json(file_id, name, mime, modified="2026-01-01T00:00:00.000Z", **extra):
    """One file the way Drive's list call describes it."""
    return {"id": file_id, "name": name, "mimeType": mime, "modifiedTime": modified, **extra}


class FakeDrive:
    """A pretend Google Drive that answers the three calls the connector makes."""

    def __init__(self):
        self.meta: dict[str, dict] = {}
        self.content: dict[str, bytes] = {}
        self.downloads: list[str] = []  # ids, in the order they were downloaded

    def add(self, file_id, name, mime, data: bytes, modified="2026-01-01T00:00:00.000Z"):
        self.meta[file_id] = drive_json(file_id, name, mime, modified, size=str(len(data)))
        self.content[file_id] = data

    def remove(self, file_id):
        del self.meta[file_id], self.content[file_id]

    def handler(self, request: httpx.Request) -> httpx.Response:
        parts = request.url.path.removeprefix("/drive/v3/files").strip("/").split("/")
        if parts == [""]:
            return httpx.Response(200, json={"files": list(self.meta.values())})
        file_id = parts[0]
        if file_id not in self.content:
            return httpx.Response(404, json={"error": {"message": f"File not found: {file_id}"}})
        exporting = parts[1:] == ["export"]
        if exporting != (self.meta[file_id]["mimeType"] == GOOGLE_DOC):
            return httpx.Response(400, json={"error": {"message": "wrong call for this file type"}})
        self.downloads.append(file_id)
        return httpx.Response(200, content=self.content[file_id])

    def client(self) -> DriveClient:
        return DriveClient(transport=httpx.MockTransport(self.handler))
