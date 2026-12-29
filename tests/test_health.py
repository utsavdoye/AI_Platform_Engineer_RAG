from app.api.main import app, get_store
from tests.fakes import FakeStore


def test_health_says_the_process_is_up_and_whether_opensearch_answers(client):
    store = FakeStore()
    app.dependency_overrides[get_store] = lambda: store
    try:
        assert client.get("/health").json() == {"status": "ok", "opensearch": "up"}
        store.ping = lambda: False
        assert client.get("/health").json() == {"status": "ok", "opensearch": "down"}
    finally:
        app.dependency_overrides.clear()
