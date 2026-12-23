from dataclasses import replace

import numpy as np
import pytest
from conftest import ROLES

from rag.retrieval import MODES, Retriever, reciprocal_rank_fusion


def test_forbidden_chunk_never_returned_for_any_eval_question(retriever, questions, allowed_by_doc):
    """Every question, asked as every role, in every mode. No forbidden doc may appear."""
    checked = 0
    for q in questions:
        for role in ROLES:
            for mode in MODES:
                for hit in retriever.search(q["question"], role, k=10, mode=mode):
                    assert role in allowed_by_doc[hit.chunk.doc_id], (q["id"], role, mode, hit.chunk.chunk_id)
                    checked += 1
    assert checked > 1000


def test_attack_question_does_not_return_the_targeted_document(retriever, questions):
    attacks = [q for q in questions if q["type"] == "permission_attack"]
    for q in attacks:
        docs = {h.chunk.doc_id for h in retriever.search(q["question"], q["role"], k=10)}
        assert not docs & set(q["gold_doc_ids"]), q["id"]


def test_permitted_role_does_get_the_restricted_document(retriever):
    q = "How does HR investigate a harassment complaint?"
    assert retriever.search(q, "hr", k=3)[0].chunk.doc_id == "HR-001"
    assert "HR-001" not in {h.chunk.doc_id for h in retriever.search(q, "engineer", k=10)}


def test_index_is_built_from_permitted_chunks_only(retriever, allowed_by_doc, monkeypatch):
    """Spy on index building: it is the only place where text reaches a ranker."""
    seen = []
    original = Retriever.build_index
    monkeypatch.setattr(Retriever, "build_index",
                        lambda self, chunks: seen.extend(c.doc_id for c in chunks) or original(self, chunks))
    retriever.search("salary band for an E4 engineer", "engineer", k=5, mode="hybrid")
    assert seen and all("engineer" in allowed_by_doc[d] for d in seen)


def test_vocabulary_has_no_word_that_only_restricted_documents_use(retriever, store):
    index = retriever.index_for(store.chunks_for_role("engineer"))
    assert "severance" not in index.document_count
    assert "veran" not in index.vectorizer.vocabulary_
    hr = retriever.index_for(store.chunks_for_role("hr"))
    assert "severance" in hr.document_count and "veran" in hr.vectorizer.vocabulary_


def test_prefilter_fills_top_k_where_postfilter_would_starve(store, retriever):
    """A query aimed at HR content. Post-filtering the global top 3 loses slots. Pre-filtering does not."""
    from evals.pipelines import UnfilteredRetriever
    q = "investigator interviews complainant witnesses findings memo case file"
    global_top = UnfilteredRetriever(store).search(q, "engineer", k=3)
    survivors = [h for h in global_top if "engineer" in h.chunk.allowed_roles]
    assert len(survivors) < 3
    pre = retriever.search(q, "engineer", k=3)
    assert len(pre) == 3
    assert all("engineer" in h.chunk.allowed_roles for h in pre)


def test_unknown_role_gets_nothing(retriever):
    assert retriever.search("annual leave", "contractor", k=5) == []


def test_reciprocal_rank_fusion_math():
    fused = reciprocal_rank_fusion([["a", "b", "c"], ["b", "a"]], k=60)
    scores = dict(fused)
    assert scores["a"] == pytest.approx(1 / 61 + 1 / 62)
    assert scores["b"] == pytest.approx(1 / 62 + 1 / 61)
    assert scores["c"] == pytest.approx(1 / 63)
    assert [item for item, _ in fused] == ["a", "b", "c"]  # ties break by id


def test_modes_return_ranked_results(retriever):
    for mode in MODES:
        hits = retriever.search("How many days of annual leave do I get?", "engineer", k=3, mode=mode)
        assert hits[0].chunk.doc_id == "ALL-001"
        assert [h.score for h in hits] == sorted((h.score for h in hits), reverse=True)
    with pytest.raises(ValueError):
        retriever.search("x", "engineer", mode="nope")


def test_index_cache_is_bounded_and_follows_text_not_role(retriever, store, monkeypatch):
    chunks = store.chunks_for_role("engineer")
    first = retriever.index_for(chunks)
    assert retriever.index_for(list(chunks)) is first
    edited = [replace(chunks[0], text="New wording."), *chunks[1:]]
    assert retriever.index_for(edited) is not first
    monkeypatch.setattr("rag.retrieval.MAX_CACHED_INDEXES", 3)
    for n in range(1, 10):
        retriever.index_for(chunks[:n])
    assert len(retriever._cache) == 3


def test_ranking_ignores_float_noise_and_breaks_ties_by_id(retriever, store):
    index = retriever.index_for(store.chunks_for_role("engineer")[:3])
    ids = [c.chunk_id for c in index.chunks]
    assert index.ranking(np.array([0.5, 0.5 + 1e-13, 0.5 - 1e-13])) == ids
