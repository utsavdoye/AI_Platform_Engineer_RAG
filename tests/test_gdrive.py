"""FR-01: the Google Drive connector, tested against a fake Drive at the HTTP level."""

import asyncio

import httpx
import pytest

from app import config as C
from app.connectors import gdrive
from app.connectors.gdrive import DriveClient, DriveError, DriveFile
from app.filetypes import DOCX, FOLDER, GOOGLE_DOC, PDF, TEXT
from tests.fakes import FakeDrive, drive_json


def client_for(handler) -> DriveClient:
    return DriveClient(transport=httpx.MockTransport(handler))


@pytest.fixture(autouse=True)
def no_waiting(monkeypatch):
    monkeypatch.setattr(gdrive, "BACKOFF_SECONDS", 0)


def test_asks_for_the_read_only_scope_only():
    assert gdrive.SCOPES == ["https://www.googleapis.com/auth/drive.readonly"]


def test_sends_the_service_account_token_and_refreshes_it_once():
    class Creds:
        valid, token, refreshes = False, "", 0

        def refresh(self, _request):
            self.valid, self.token = True, "tok"
            self.refreshes += 1

    seen = []

    def handler(request):
        seen.append(request.headers["Authorization"])
        return httpx.Response(200, json={"files": []})

    creds = Creds()
    drive = DriveClient(credentials=creds, transport=httpx.MockTransport(handler))
    asyncio.run(drive.list_files("folder1"))
    asyncio.run(drive.list_files("folder1"))
    assert seen == ["Bearer tok", "Bearer tok"]
    assert creds.refreshes == 1


def test_missing_key_file_is_a_clear_error():
    with pytest.raises(DriveError, match="service-account key"):
        DriveClient.from_service_account("does/not/exist.json")


def test_list_follows_every_page():
    def handler(request):
        if request.url.params.get("pageToken") == "p2":
            return httpx.Response(200, json={"files": [drive_json("b", "b.txt", TEXT)]})
        return httpx.Response(200, json={"files": [drive_json("a", "a.pdf", PDF)], "nextPageToken": "p2"})

    files = asyncio.run(client_for(handler).list_files("folder1"))
    assert [f.name for f in files] == ["a.pdf", "b.txt"]


def test_list_goes_into_sub_folders_and_skips_other_file_types():
    tree = {
        "root": [
            drive_json("sub", "Policies", FOLDER),
            drive_json("1", "top.pdf", PDF),
            drive_json("2", "photo.png", "image/png"),
        ],
        "sub": [drive_json("3", "inner", GOOGLE_DOC), drive_json("4", "word.docx", DOCX)],
    }

    def handler(request):
        folder = request.url.params["q"].split("'")[1]
        return httpx.Response(200, json={"files": tree[folder]})

    files = asyncio.run(client_for(handler).list_files("root"))
    assert sorted(f.name for f in files) == ["inner", "top.pdf", "word.docx"]


def test_folders_on_the_exclude_list_are_not_entered(monkeypatch):
    monkeypatch.setattr(C, "GDRIVE_EXCLUDE_FOLDERS", ["archive", "restricted"])
    tree = {
        "root": [
            drive_json("pol", "Policies", FOLDER),
            drive_json("old", "Archive", FOLDER),
            drive_json("1", "top.pdf", PDF),
        ],
        "pol": [drive_json("sec", "RESTRICTED", FOLDER), drive_json("2", "refunds.pdf", PDF)],
        "old": [drive_json("3", "refunds_2024.pdf", PDF)],
        "sec": [drive_json("4", "salaries.txt", TEXT)],
    }
    asked = []

    def handler(request):
        asked.append(request.url.params["q"].split("'")[1])
        return httpx.Response(200, json={"files": tree[asked[-1]]})

    drive = client_for(handler)
    files = asyncio.run(drive.list_files("root"))

    assert sorted(f.name for f in files) == ["refunds.pdf", "top.pdf"]
    assert sorted(asked) == ["pol", "root"]  # Drive is never asked what the two folders hold
    assert sorted(drive.skipped_folders) == ["Archive", "RESTRICTED"]  # any depth, any letter case


def test_an_excluded_folder_is_found_in_any_unicode_form_of_its_name(monkeypatch):
    # "é" can be one character, or "e" followed by an accent mark (the form a Mac writes). A name
    # can also carry a character that takes no space. Each looks the same as the listed name.
    monkeypatch.setattr(C, "GDRIVE_EXCLUDE_FOLDERS", ["caf\u00e9", "stra\u00dfe", "restricted"])
    tree = {
        "root": [
            drive_json("a", "Cafe\u0301", FOLDER),
            drive_json("b", "STRASSE", FOLDER),
            drive_json("c", "Restricted\u200b", FOLDER),
            drive_json("1", "top.pdf", PDF),
        ],
        "a": [],
        "b": [],
        "c": [],
    }
    asked = []

    def handler(request):
        asked.append(request.url.params["q"].split("'")[1])
        return httpx.Response(200, json={"files": tree[asked[-1]]})

    drive = client_for(handler)
    files = asyncio.run(drive.list_files("root"))

    assert asked == ["root"]  # none of the three folders is opened
    assert len(drive.skipped_folders) == 3
    assert [f.name for f in files] == ["top.pdf"]


def test_an_empty_exclude_list_reads_every_folder(monkeypatch):
    monkeypatch.setattr(C, "GDRIVE_EXCLUDE_FOLDERS", [])
    tree = {"root": [drive_json("old", "Archive", FOLDER)], "old": [drive_json("3", "refunds_2024.pdf", PDF)]}
    drive = client_for(
        lambda request: httpx.Response(200, json={"files": tree[request.url.params["q"].split("'")[1]]})
    )

    assert [f.name for f in asyncio.run(drive.list_files("root"))] == ["refunds_2024.pdf"]
    assert drive.skipped_folders == []


def test_google_docs_are_exported_as_markdown_and_other_files_downloaded():
    calls = []

    def handler(request):
        calls.append((request.url.path, dict(request.url.params)))
        return httpx.Response(200, content=b"data")

    drive = client_for(handler)
    asyncio.run(drive.download(DriveFile("d1", "Doc", GOOGLE_DOC, "t")))
    asyncio.run(drive.download(DriveFile("p1", "a.pdf", PDF, "t")))
    assert calls[0] == ("/drive/v3/files/d1/export", {"mimeType": "text/markdown"})
    assert calls[1][0] == "/drive/v3/files/p1"
    assert calls[1][1]["alt"] == "media"


def test_a_file_over_the_size_limit_is_refused_before_any_download(monkeypatch):
    monkeypatch.setattr(C, "MAX_FILE_MB", 1)
    fake = FakeDrive()
    fake.add("big", "big.pdf", PDF, b"x")
    too_big = DriveFile("big", "big.pdf", PDF, "t", size=2 * 1024 * 1024)
    with pytest.raises(DriveError, match="over the 1 MB limit"):
        asyncio.run(fake.client().download(too_big))
    assert fake.downloads == []


def test_not_found_explains_what_to_check():
    def handler(_request):
        return httpx.Response(404, json={"error": {"message": "File not found: abc"}})

    with pytest.raises(DriveError, match="shared with the service account"):
        asyncio.run(client_for(handler).list_files("abc"))


def test_rate_limit_is_retried():
    answers = [
        httpx.Response(429, json={"error": {"message": "Rate limit exceeded"}}),
        httpx.Response(
            403, json={"error": {"message": "x", "errors": [{"reason": "userRateLimitExceeded"}]}}
        ),
        httpx.Response(200, json={"files": [drive_json("a", "a.txt", TEXT)]}),
    ]
    files = asyncio.run(client_for(lambda _r: answers.pop(0)).list_files("folder1"))
    assert len(files) == 1
    assert answers == []


def test_gives_up_after_four_tries():
    tries = []

    def handler(_request):
        tries.append(1)
        return httpx.Response(503, text="backend error")

    with pytest.raises(DriveError, match="503"):
        asyncio.run(client_for(handler).list_files("folder1"))
    assert len(tries) == 4


@pytest.mark.parametrize("bad", ["a' or name contains 'x", "../etc", "id with space"])
def test_a_strange_folder_id_is_rejected(bad):
    with pytest.raises(DriveError, match="GDRIVE_FOLDER_ID"):
        asyncio.run(FakeDrive().client().list_files(bad))


def test_a_missing_folder_id_is_refused_before_drive_is_asked_anything():
    drive = FakeDrive()
    drive.add("x1", "shared by a stranger.txt", "text/plain", b"hello")

    with pytest.raises(DriveError, match="GDRIVE_FOLDER_ID is not set"):
        asyncio.run(drive.client().list_files(""))
