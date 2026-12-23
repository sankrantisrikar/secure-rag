"""The ask pipeline: filter, retrieve, answer, write the audit row, then reply."""
from __future__ import annotations

import hashlib
import hmac
import uuid
from dataclasses import dataclass

from .answer import Answer, Answerer
from .auth import User
from .retrieval import Hit, Retriever
from .store import Chunk, Store


@dataclass
class AskResult:
    answer: Answer
    hits: list[Hit]
    request_id: str


class Assistant:
    def __init__(self, store: Store, retriever: Retriever, answerer: Answerer, mode: str = "hybrid", top_k: int = 5,
                 audit_key: str = "", audit_question_text: bool = False):
        self.store, self.retriever, self.answerer = store, retriever, answerer
        self.mode, self.top_k = mode, top_k
        self.audit_key, self.audit_question_text = audit_key.encode(), audit_question_text

    def ask(self, user: User, question: str, k: int | None = None) -> AskResult:
        # The role comes from the authenticated user, never from the question text.
        permitted = self.retriever.permitted_chunks(user.role)
        hits = self.retriever.rank(question, permitted, k=k or self.top_k, mode=self.mode)
        answer = self.answerer.answer(question, hits)
        # Written before the reply. If the log cannot be written, nobody gets an answer.
        request_id = self.log(
            "ask", 200, user, **self.describe_question(question),
            permitted_doc_ids=unique(c.doc_id for c in permitted),
            retrieved_chunk_ids=[h.chunk.chunk_id for h in hits],
            retrieved_doc_ids=unique(h.chunk.doc_id for h in hits),
            cited_doc_ids=unique(c.doc_id for c in answer.citations),
            refused=answer.refused, answerer=self.answerer.name)
        return AskResult(answer, hits, request_id)

    def read_document(self, user: User, doc_id: str, is_valid_id: bool) -> list[Chunk]:
        """[] for a missing document and for a forbidden one. The caller cannot tell them apart."""
        chunks = self.store.document_for_role(user.role, doc_id)
        self.log("document", 200 if chunks else 404, user, retrieved_doc_ids=unique(c.doc_id for c in chunks),
                 requested_doc_id=doc_id if is_valid_id else "(malformed)")  # never store free text here
        return chunks

    def log(self, event: str, status: int, user: User | None = None, **fields) -> str:
        # Random, so a user cannot count other people's requests from their own ids.
        request_id = uuid.uuid4().hex
        self.store.log_event(request_id=request_id, event=event, status=status,
                             user=user and user.user, role=user and user.role, **fields)
        return request_id

    def describe_question(self, question: str) -> dict:
        digest = hmac.new(self.audit_key, question.strip().lower().encode(), hashlib.sha256).hexdigest()
        return {"question_hmac": digest, "question_chars": len(question),
                "question_text": question if self.audit_question_text else None}


def unique(items) -> list:
    return list(dict.fromkeys(items))
