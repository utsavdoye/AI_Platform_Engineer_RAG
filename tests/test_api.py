"""The HTTP endpoints, with Drive and OpenSearch swapped for stand-ins."""

import pytest

from app import config as C
from app.api.main import app, get_drive, get_store
from app.filetypes import TEXT
from app.search.store import StoreError
from tests.fakes import FakeDrive, FakeStore


@pytest.fixture
def drive():
    return FakeDrive()


@pytest.fixture
def store():
    return FakeStore()


@pytest.fixture
def api(client, drive, store, monkeypatch, tmp_path):
    monkeypatch.setattr(C, "DATA_DIR", str(tmp_path))
    app.dependency_overrides[get_drive] = drive.client
    app.dependency_overrides[get_store] = lambda: store
    yield client
    app.dependency_overrides.clear()


def test_sync_drive_indexes_the_folder_and_reports_the_counts(api, drive):
    drive.add("t1", "refunds.txt", TEXT, b"Refunds are paid within 14 days.")
    drive.add("t0", "blank.txt", TEXT, b"")

    response = api.post("/sync-drive")

    assert response.status_code == 200
    report = response.json()
    assert report["status"] == "completed"
    assert {k: report[k] for k in ("found", "indexed", "skipped", "deleted", "failed")} == {
        "found": 2,
        "indexed": 1,
        "skipped": 0,
        "deleted": 0,
        "failed": 1,
    }
    assert report["errors"] == [{"file_name": "blank.txt", "reason": "the file has no text"}]


def test_documents_lists_what_is_indexed(api, drive):
    drive.add("t1", "refunds.txt", TEXT, b"Refunds are paid within 14 days.")
    api.post("/sync-drive")

    [doc] = api.get("/documents").json()

    assert doc["synced_at"]
    del doc["synced_at"]
    assert doc == {
        "doc_id": "t1",
        "file_name": "refunds.txt",
        "mime_type": "text/plain",
        "modified_time": "2026-01-01T00:00:00.000Z",
        "chunk_count": 1,
        "web_link": "",
    }


def test_without_a_service_account_key_sync_answers_503_with_what_to_do(client, monkeypatch):
    monkeypatch.setattr(C, "GOOGLE_SERVICE_ACCOUNT_FILE", "/nowhere/secret-place/key.json")

    response = client.post("/sync-drive")

    assert response.status_code == 503
    assert "service-account key file is missing" in response.json()["detail"]
    assert "secret-place" not in response.text  # paths on the server stay in the log


def test_when_opensearch_is_down_the_api_answers_503(api, store, monkeypatch):
    def down():
        raise StoreError("OpenSearch is not reachable. Is it running?")

    monkeypatch.setattr(store, "list_documents", down)

    response = api.get("/documents")

    assert response.status_code == 503
    assert response.json() == {"detail": "OpenSearch is not reachable. Is it running?"}
