import os

# Stand-ins for the embedding model and the LLM, so the tests run offline in seconds.
os.environ.setdefault("FAKE_MODELS", "1")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.api.main import app  # noqa: E402
from app.pipeline import jobs  # noqa: E402
from app.search.store import ChunkStore  # noqa: E402


@pytest.fixture(autouse=True)
def no_jobs_left_over():
    jobs._jobs.clear()  # the job list is module state, so each test starts with it empty


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c


@pytest.fixture
def opensearch_store():
    """A real ChunkStore on indices of its own, so real data is never touched.

    The test is skipped when OpenSearch is not running (`docker compose up -d opensearch`).
    """
    store = ChunkStore(prefix="test_gdrive")
    if not store.ping():
        pytest.skip("OpenSearch is not running")

    def drop():
        store.client.indices.delete(index=f"{store.chunks},{store.documents}", ignore_unavailable=True)

    drop()
    yield store
    drop()
