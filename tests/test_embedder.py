"""FR-04: turning text into vectors."""

import math
import os

import pytest

from app import config as C
from app.embedding import embedder


def length(vector):
    return math.sqrt(sum(x * x for x in vector))


def test_every_vector_has_length_one():
    for vector in embedder.embed_documents(["refunds take fourteen days", "annual leave is eighteen days"]):
        assert length(vector) == pytest.approx(1.0, abs=1e-5)
        assert len(vector) == embedder.dimension()


def test_the_same_text_always_gives_the_same_vector():
    assert embedder.embed_documents(["refund policy"]) == embedder.embed_documents(["refund policy"])


def test_texts_are_embedded_in_batches(monkeypatch):
    monkeypatch.setattr(C, "EMBED_BATCH_SIZE", 4)
    sizes = []
    real = embedder._encode
    monkeypatch.setattr(embedder, "_encode", lambda batch: sizes.append(len(batch)) or real(batch))
    vectors = embedder.embed_documents([f"text {i}" for i in range(10)])
    assert sizes == [4, 4, 2]
    assert len(vectors) == 10


def test_no_texts_means_no_model_call(monkeypatch):
    monkeypatch.setattr(embedder, "_encode", lambda batch: pytest.fail("should not be called"))
    assert embedder.embed_documents([]) == []


def test_a_repeated_question_reuses_its_vector(monkeypatch):
    embedder.embed_query.cache_clear()
    calls = []
    real = embedder._encode
    monkeypatch.setattr(embedder, "_encode", lambda batch: calls.append(batch) or real(batch))
    first = embedder.embed_query("what is the refund policy?")
    second = embedder.embed_query("what is the refund policy?")
    assert first == second
    assert len(calls) == 1


def test_questions_carry_the_query_prefix(monkeypatch):
    embedder.embed_query.cache_clear()
    monkeypatch.setattr(C, "EMBED_QUERY_PREFIX", "search: ")
    seen = []
    real = embedder._encode
    monkeypatch.setattr(embedder, "_encode", lambda batch: seen.extend(batch) or real(batch))
    embedder.embed_query("leave days")
    embedder.embed_documents(["leave days"])
    assert seen == ["search: leave days", "leave days"]


@pytest.mark.skipif(os.getenv("RUN_SLOW") != "1", reason="loads the real embedding model; set RUN_SLOW=1")
def test_real_model_puts_a_question_next_to_its_answer(monkeypatch):
    monkeypatch.setattr(C, "FAKE_MODELS", False)
    embedder.embed_query.cache_clear()
    refund, leave = embedder.embed_documents(
        [
            "Refunds are issued to the original payment method within 14 days.",
            "Employees receive 18 days of paid leave.",
        ]
    )
    question = embedder.embed_query("How long does a refund take?")

    def similarity(a, b):
        return sum(x * y for x, y in zip(a, b, strict=True))

    assert embedder.dimension() == 384
    assert similarity(question, refund) > similarity(question, leave) + 0.2
