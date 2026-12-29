import os

# Stand-ins for the embedding model and the LLM, so the tests run offline in seconds.
os.environ.setdefault("FAKE_MODELS", "1")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.api.main import app  # noqa: E402


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c
