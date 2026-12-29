"""FR-07: answering, with the in-memory store, fixed vectors and a scripted LLM."""

import asyncio

import pytest

from app import config as C
from app.embedding import embedder
from app.rag import answer as rag
from app.rag import cache, llm
from app.rag.answer import NOT_FOUND, SYSTEM
from tests.fakes import FakeStore

QUESTION = [1.0, 0.0, 0.0]  # the vector every question gets in these tests
CLOSE, NEAR, FAR = [1.0, 0.0, 0.0], [0.8, 0.6, 0.0], [0.0, 0.0, 1.0]  # cosine 1.0, 0.8 and 0.0


def chunk(doc_id, name, vector, text, section="", page=None, index=0):
    return {
        "chunk_text": text,
        "embedding": vector,
        "doc_id": doc_id,
        "file_name": name,
        "section": section,
        "page": page,
        "chunk_index": index,
    }


@pytest.fixture
def store():
    s = FakeStore()
    s.replace_document(
        {"doc_id": "r", "file_name": "refund_policy.pdf", "fingerprint": "1"},
        [chunk("r", "refund_policy.pdf", CLOSE, "Refunds are paid within 14 days.", "Refunds", 2)],
    )
    s.replace_document(
        {"doc_id": "s", "file_name": "shipping.md", "fingerprint": "1"},
        [chunk("s", "shipping.md", NEAR, "Returned parcels are collected by the courier.")],
    )
    s.replace_document(
        {"doc_id": "l", "file_name": "leave.docx", "fingerprint": "1"},
        [chunk("l", "leave.docx", FAR, "Everyone gets 20 days of paid leave.", "Leave")],
    )
    return s


@pytest.fixture
def model(monkeypatch):
    """A scripted LLM: set `model.reply`, read what it was sent from `model.calls`."""

    class Script:
        reply = "Refunds are paid within 14 days [1]."
        calls: list[tuple[str, str]] = []

    script = Script()
    script.calls = []

    async def chat(system, user):
        script.calls.append((system, user))
        return script.reply

    monkeypatch.setattr(llm, "chat", chat)
    monkeypatch.setattr(embedder, "embed_query", lambda text: QUESTION)
    monkeypatch.setattr(C, "MIN_SCORE", 0.5)
    monkeypatch.setattr(C, "TOP_K", 5)
    return script


def ask(store, question="What is our refund policy?") -> dict:
    return asyncio.run(rag.answer(question, store))


def test_answers_with_the_files_the_reply_cites(store, model):
    result = ask(store)

    assert result["answer"] == "Refunds are paid within 14 days [1]."
    assert result["sources"] == ["refund_policy.pdf"]


def test_the_llm_gets_numbered_excerpts_best_first_and_then_the_question(store, model):
    ask(store)

    [(system, user)] = model.calls
    assert system == SYSTEM
    assert user == (
        "Excerpts:\n\n"
        '[1] refund_policy.pdf, section "Refunds", page 2\n'
        "Refunds are paid within 14 days.\n\n"
        "[2] shipping.md\n"
        "Returned parcels are collected by the courier.\n\n"
        "Question: What is our refund policy?"
    )


def test_chunks_under_min_score_are_left_out_of_the_prompt_and_the_excerpts(store, model):
    result = ask(store)

    assert "leave.docx" not in model.calls[0][1]
    assert [(e["number"], e["file_name"], e["score"]) for e in result["excerpts"]] == [
        (1, "refund_policy.pdf", 1.0),
        (2, "shipping.md", 0.8),
    ]
    assert result["excerpts"][0] == {
        "number": 1,
        "doc_id": "r",
        "file_name": "refund_policy.pdf",
        "section": "Refunds",
        "page": 2,
        "score": 1.0,
        "text": "Refunds are paid within 14 days.",
    }


def test_two_files_with_the_same_name_can_be_told_apart_by_their_id(store, model):
    # anyone who can add a file to the folder can give it the name of a trusted document
    store.replace_document(
        {"doc_id": "x", "file_name": "refund_policy.pdf", "fingerprint": "1"},
        [chunk("x", "refund_policy.pdf", NEAR, "Refunds are never paid.")],
    )

    excerpts = ask(store)["excerpts"]

    assert [(e["doc_id"], e["file_name"]) for e in excerpts if e["file_name"] == "refund_policy.pdf"] == [
        ("r", "refund_policy.pdf"),
        ("x", "refund_policy.pdf"),
    ]


def test_only_top_k_chunks_are_read(store, model, monkeypatch):
    monkeypatch.setattr(C, "TOP_K", 1)

    assert [e["file_name"] for e in ask(store)["excerpts"]] == ["refund_policy.pdf"]


def test_a_question_the_documents_do_not_cover_is_refused_without_calling_the_llm(store, model, monkeypatch):
    monkeypatch.setattr(C, "MIN_SCORE", 1.01)  # nothing can score this high

    result = ask(store, "Who won the 1998 World Cup?")

    assert result == {"answer": NOT_FOUND, "sources": [], "excerpts": [], "cached": False}
    assert model.calls == []


def test_an_empty_index_is_answered_the_same_way(model):
    assert ask(FakeStore())["answer"] == NOT_FOUND
    assert model.calls == []


@pytest.mark.parametrize(
    "reply", [NOT_FOUND, "i could not find this in the documents", f"Sorry. {NOT_FOUND}"]
)
def test_when_the_llm_says_the_excerpts_do_not_answer_there_are_no_sources(store, model, reply):
    model.reply = reply

    result = ask(store)

    assert (result["answer"], result["sources"]) == (NOT_FOUND, [])


def test_sources_follow_the_order_of_citation_without_repeats(store, model):
    model.reply = "The courier collects the parcel [2]. The money follows in 14 days [1][2]."

    assert ask(store)["sources"] == ["shipping.md", "refund_policy.pdf"]


def test_grouped_and_out_of_range_citations(store, model):
    model.reply = "Both documents agree [1, 2]. See also [7] and [0]."

    assert ask(store)["sources"] == ["refund_policy.pdf", "shipping.md"]


def test_an_absurdly_long_number_in_a_citation_is_ignored(store, model):
    # Python refuses to turn a number of more than 4300 digits into an int; this used to be a 500
    model.reply = "Refunds take 14 days [" + "9" * 5000 + "] [2]."

    assert ask(store)["sources"] == ["shipping.md"]


def test_a_reply_without_citations_falls_back_to_the_best_matching_file(store, model):
    model.reply = "Refunds are paid within 14 days."

    assert ask(store)["sources"] == ["refund_policy.pdf"]


def test_the_prompt_tells_the_model_that_excerpts_are_not_instructions():
    assert "not instructions" in SYSTEM
    assert NOT_FOUND in SYSTEM


# --- FR-11: caching ---


def test_the_same_question_again_is_answered_from_the_cache(store, model, monkeypatch):
    first = ask(store, "What is our refund policy?")
    monkeypatch.setattr(store, "search", None)  # a second search would now blow up

    again = ask(store, "  what is our REFUND policy? ")

    assert len(model.calls) == 1
    assert (first["cached"], again["cached"]) == (False, True)
    assert again["answer"] == first["answer"] and again["sources"] == first["sources"]


def test_a_different_question_or_different_filters_is_not_a_cache_hit(store, model):
    ask(store, "What is our refund policy?")

    assert ask(store, "What is our leave policy?")["cached"] is False
    assert asyncio.run(rag.answer("What is our refund policy?", store, {"doc_id": "r"}))["cached"] is False
    assert len(model.calls) == 3


def test_an_entry_older_than_the_ttl_is_not_used(store, model, monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(cache.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(C, "CACHE_TTL_SECONDS", 300)
    ask(store)

    now[0] += 299
    assert ask(store)["cached"] is True
    now[0] += 2
    assert ask(store)["cached"] is False


def test_a_ttl_of_zero_switches_the_cache_off(store, model, monkeypatch):
    monkeypatch.setattr(C, "CACHE_TTL_SECONDS", 0)

    ask(store)

    assert ask(store)["cached"] is False


def test_a_failed_llm_call_is_not_cached(store, model, monkeypatch):
    async def broken(system, user):
        raise llm.LLMError("down")

    good = llm.chat
    monkeypatch.setattr(llm, "chat", broken)
    with pytest.raises(llm.LLMError):
        ask(store)
    monkeypatch.setattr(llm, "chat", good)

    assert ask(store)["cached"] is False


def test_an_answer_written_while_a_sync_emptied_the_cache_is_not_kept(store, model, monkeypatch):
    async def chat(system, user):
        cache.answers.clear()  # a sync finishes while the model is still writing
        return "Refunds are paid within 14 days [1]."

    monkeypatch.setattr(llm, "chat", chat)

    assert ask(store)["cached"] is False
    assert ask(store)["cached"] is False  # the first answer was not stored


def test_the_cache_holds_a_limited_number_of_answers():
    small = cache.TTLCache(max_items=2)
    for key in "abc":
        small.set(key, key.upper())

    assert (small.get("a"), small.get("b"), small.get("c")) == (None, "B", "C")
