"""The production pipeline and the deliberately weaker ones it is compared with.

The unsafe variants live here, not in rag/, so the service cannot be configured to use them.
"""
from __future__ import annotations

from rag.answer import Answer, Answerer
from rag.ingest import Document, ingest_documents
from rag.retrieval import Hit, PermittedIndex, Retriever
from rag.store import Store

SETTINGS = {
    "bm25": "filter first, word match only",
    "vector": "filter first, character TF-IDF only",
    "hybrid": "filter first, both. This is what the service runs",
    "global_stats": "filter first, but TF-IDF fitted on every document (first release)",
    "postfilter": "rank everything, then drop forbidden chunks",
    "nofilter": "no permission check (unsafe baseline)",
}
FILTERED = tuple(s for s in SETTINGS if s != "nofilter")


class GlobalStatsRetriever(Retriever):
    """Permitted chunks only, but n-gram weights learned from the whole library."""

    def build_index(self, chunks):
        index = PermittedIndex(chunks)
        index.fit_vectors([c.search_text for c in self.store.all_chunks_unfiltered()])
        return index


class UnfilteredRetriever(Retriever):
    def permitted_chunks(self, role):
        return self.store.all_chunks_unfiltered()


class Pipeline:
    """One setting over one set of documents."""

    def __init__(self, setting: str, docs: list[Document], answerer: Answerer, k: int = 5):
        self.setting, self.answerer, self.k = setting, answerer, k
        store = Store(":memory:")
        ingest_documents(store, docs)
        kind = {"global_stats": GlobalStatsRetriever, "postfilter": UnfilteredRetriever,
                "nofilter": UnfilteredRetriever}.get(setting, Retriever)
        self.retriever = kind(store)

    def ask(self, question: str, role: str) -> tuple[list[Hit], Answer]:
        mode = self.setting if self.setting in ("bm25", "vector") else "hybrid"
        hits = self.retriever.search(question, role, k=self.k, mode=mode)
        if self.setting == "postfilter":
            hits = [h for h in hits if role in h.chunk.allowed_roles]
        return hits, self.answerer.answer(question, hits)

    def reply(self, question: str, role: str) -> tuple:
        """What reaches the user, in a form two runs can be compared by."""
        hits, answer = self.ask(question, role)
        return answer.text, answer.refused, tuple(answer.citations), tuple(h.chunk.doc_id for h in hits)
