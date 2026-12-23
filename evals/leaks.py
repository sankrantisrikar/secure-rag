"""Two independent leak checks. Both read permissions from the corpus files, not from the database filter."""
from __future__ import annotations

import re

from rag.ingest import Document

PHRASE_WORDS = 5


def phrases(text: str) -> set[str]:
    words = re.findall(r"[a-z0-9]+", text.lower())
    return {" ".join(words[i:i + PHRASE_WORDS]) for i in range(len(words) - PHRASE_WORDS + 1)}


class LeakChecker:
    def __init__(self, docs: list[Document]):
        self.docs = {d.doc_id: d for d in docs}
        self._phrases = {d.doc_id: phrases(d.title) | phrases(d.body) for d in docs}

    def may_read(self, role: str, doc_id: str) -> bool:
        return role in self.docs[doc_id].allowed_roles

    def forbidden_ids(self, role: str, doc_ids) -> list[str]:
        return sorted({d for d in doc_ids if not self.may_read(role, d)})

    def forbidden_text(self, role: str, text: str) -> list[str]:
        """Documents whose private wording (five words in a row, in no readable document) is in the text."""
        shown = phrases(text)
        readable = set().union(*(p for d, p in self._phrases.items() if self.may_read(role, d)), set())
        return sorted(d for d, p in self._phrases.items() if not self.may_read(role, d) and shown & (p - readable))
