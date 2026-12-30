"""The only file that talks to Google Drive. It lists and downloads, and never writes.

Drive's REST API is called directly with httpx. We need three calls (list, download, export), and an
async client lets several downloads overlap. google-auth turns the service-account key into a token.
"""

import asyncio
import random
import re
import unicodedata
from dataclasses import dataclass

import httpx

from app import config as C
from app.filetypes import FOLDER, GOOGLE_DOC, MARKDOWN, SUPPORTED

API = "https://www.googleapis.com/drive/v3"
SCOPES = ["https://www.googleapis.com/auth/drive.readonly"]  # read-only: the smallest scope that works

BACKOFF_SECONDS = 1.0  # first wait before a retry; it doubles each time
_TRIES = 4
_FIELDS = "nextPageToken, files(id, name, mimeType, modifiedTime, md5Checksum, size, webViewLink)"
_ID = re.compile(r"[A-Za-z0-9_-]+")  # what a Drive id looks like
_HINTS = {
    401: "the service-account key was rejected",
    403: "access denied: enable the Drive API and share the folder with the service account's email",
    404: "not found: check GDRIVE_FOLDER_ID and that the folder is shared with the service account",
}


class DriveError(Exception):
    """Drive refused or failed. The message says what to check."""


def _folder_key(name: str) -> str:
    """The form in which a folder name is compared with the exclude list.

    Names that look the same on screen can be different characters: "é" is one character or "e"
    plus an accent mark, capitals differ from small letters, and a zero-width space shows nothing.
    """
    name = unicodedata.normalize("NFKC", name)
    name = "".join(ch for ch in name if unicodedata.category(ch) != "Cf")  # characters with no width
    return name.strip().casefold()


@dataclass(frozen=True)
class DriveFile:
    id: str
    name: str
    mime_type: str
    modified_time: str
    md5: str = ""  # Drive gives a checksum for uploaded files, not for Google Docs
    size: int = 0  # bytes; 0 for Google Docs, which have no fixed size
    web_link: str = ""

    @property
    def fingerprint(self) -> str:
        """Changes whenever the file's content or name changes. Stored with the indexed document."""
        return f"{self.modified_time}|{self.md5}|{self.name}"


class DriveClient:
    def __init__(self, credentials=None, transport: httpx.AsyncBaseTransport | None = None):
        self._creds = credentials  # None only in tests, where a fake transport needs no token
        self._refreshing = asyncio.Lock()
        self.skipped_folders: list[str] = []  # left out by GDRIVE_EXCLUDE_FOLDERS in the last listing
        self._http = httpx.AsyncClient(base_url=API, transport=transport, timeout=60)

    @classmethod
    def from_service_account(cls, path: str) -> "DriveClient":
        from google.oauth2 import service_account

        try:
            creds = service_account.Credentials.from_service_account_file(path, scopes=SCOPES)
        except (OSError, ValueError) as e:
            raise DriveError(f"Cannot read the service-account key at {path}: {e}") from e
        return cls(creds)

    async def aclose(self) -> None:
        await self._http.aclose()

    async def _auth(self) -> dict:
        if self._creds is None:
            return {}
        async with self._refreshing:  # several downloads start together; refresh the token once
            if not self._creds.valid:
                from google.auth.exceptions import GoogleAuthError
                from google.auth.transport.requests import Request

                try:
                    await asyncio.to_thread(self._creds.refresh, Request())
                except GoogleAuthError as e:
                    raise DriveError(f"Google rejected the service-account key: {e}") from e
        return {"Authorization": f"Bearer {self._creds.token}"}

    async def _get(self, path: str, params: dict) -> httpx.Response:
        """One GET with retries. Google asks clients to back off on rate limits and server errors."""
        for attempt in range(_TRIES):
            try:
                r = await self._http.get(path, params=params, headers=await self._auth())
            except httpx.HTTPError as e:
                raise DriveError(f"Could not reach Google Drive: {e}") from e
            rate_limited = r.status_code == 429 or (r.status_code == 403 and "ateLimitExceeded" in r.text)
            if not (rate_limited or r.status_code >= 500) or attempt == _TRIES - 1:
                break
            # 1s, 2s, 4s, each with up to a second of jitter so clients do not retry in step
            await asyncio.sleep(BACKOFF_SECONDS * (2**attempt + random.random()))  # noqa: S311
        if r.status_code == 200:
            return r
        try:
            detail = r.json()["error"]["message"]
        except (ValueError, KeyError, TypeError):
            detail = r.text[:200]
        hint = _HINTS.get(r.status_code)
        raise DriveError(f"Google Drive answered {r.status_code}{f' ({hint})' if hint else ''}: {detail}")

    async def list_files(self, folder_id: str) -> list[DriveFile]:
        """Every supported file in the folder and its sub-folders, except excluded sub-folders."""
        if not folder_id:
            # Without a folder, Drive would list every file anyone has shared with the service
            # account, and anybody who learns its address can share a file with it.
            raise DriveError("GDRIVE_FOLDER_ID is not set. Put the id of the Drive folder to read in .env.")
        if not _ID.fullmatch(folder_id):
            # the id goes into Drive's query string, so anything unusual is refused
            raise DriveError("GDRIVE_FOLDER_ID may only contain letters, digits, '-' and '_'")
        found: dict[str, DriveFile] = {}
        self.skipped_folders = []
        excluded = {_folder_key(name) for name in C.GDRIVE_EXCLUDE_FOLDERS}
        folders, visited = [folder_id], {folder_id}
        while folders:
            folder = folders.pop()
            params = {
                "q": f"'{folder}' in parents and trashed = false",
                "fields": _FIELDS,
                "pageSize": 200,
                "supportsAllDrives": "true",
                "includeItemsFromAllDrives": "true",
            }
            while True:
                page = (await self._get("/files", params)).json()
                for f in page.get("files", []):
                    if f["mimeType"] == FOLDER:
                        if _folder_key(f["name"]) in excluded:
                            # not entered, so nothing below it is listed, downloaded or indexed
                            self.skipped_folders.append(f["name"])
                        elif f["id"] not in visited and _ID.fullmatch(f["id"]):
                            visited.add(f["id"])
                            folders.append(f["id"])
                    elif f["mimeType"] in SUPPORTED:
                        found[f["id"]] = DriveFile(
                            id=f["id"],
                            name=f["name"],
                            mime_type=f["mimeType"],
                            modified_time=f.get("modifiedTime", ""),
                            md5=f.get("md5Checksum", ""),
                            size=int(f.get("size", 0)),
                            web_link=f.get("webViewLink", ""),
                        )
                if not page.get("nextPageToken"):
                    break
                params["pageToken"] = page["nextPageToken"]
        return list(found.values())

    async def download(self, f: DriveFile) -> bytes:
        """The file's bytes. A Google Doc has no bytes of its own, so Drive exports it as Markdown."""
        limit = C.MAX_FILE_MB * 1024 * 1024
        too_big = f"{f.name} is over the {C.MAX_FILE_MB} MB limit"
        if f.size > limit:
            raise DriveError(too_big)
        if not _ID.fullmatch(f.id):
            raise DriveError(f"{f.name} has an unexpected file id")
        if f.mime_type == GOOGLE_DOC:
            # Markdown keeps headings as '#' lines, which the chunker uses as section names
            r = await self._get(f"/files/{f.id}/export", {"mimeType": MARKDOWN})
        else:
            r = await self._get(f"/files/{f.id}", {"alt": "media", "supportsAllDrives": "true"})
        if len(r.content) > limit:  # Google Docs report no size up front (Drive caps exports at 10 MB)
            raise DriveError(too_big)
        return r.content
