"""Runtime settings. Every value can be overridden with an environment variable."""
from __future__ import annotations

import os
import secrets
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _flag(name: str) -> bool:
    return os.getenv(name, "").lower() in ("1", "true", "yes")


@dataclass
class Settings:
    db_path: str = field(default_factory=lambda: os.getenv("RAG_DB_PATH", str(ROOT / "rag.db")))
    corpus_dir: str = field(default_factory=lambda: os.getenv("RAG_CORPUS_DIR", str(ROOT / "corpus")))
    users_path: str = field(default_factory=lambda: os.getenv("RAG_USERS_PATH", str(ROOT / "config" / "users.json")))
    # "extractive" runs offline. "llm" needs ANTHROPIC_API_KEY.
    answerer: str = field(default_factory=lambda: os.getenv("RAG_ANSWERER", "extractive"))
    retrieval_mode: str = field(default_factory=lambda: os.getenv("RAG_RETRIEVAL_MODE", "hybrid"))
    top_k: int = field(default_factory=lambda: int(os.getenv("RAG_TOP_K", "5")))
    # Minimum query term coverage of the best passage (0 to 1). Below it the assistant refuses.
    # Chosen on evals/questions.jsonl, then frozen in evals/frozen.json before the held-out set was scored.
    refusal_threshold: float = field(default_factory=lambda: float(os.getenv("RAG_REFUSAL_THRESHOLD", "0.3")))
    # Off by default. When on, the audit log keeps the question itself, not only a keyed fingerprint.
    audit_question_text: bool = field(default_factory=lambda: _flag("RAG_AUDIT_QUESTION_TEXT"))
    # Key for question fingerprints. Without it, each process makes its own and forgets it on exit.
    audit_key: str = field(default_factory=lambda: os.getenv("RAG_AUDIT_KEY") or secrets.token_hex(32))
    # Serves the demo page and the operator routes. Never on by default: they name withheld documents.
    demo: bool = field(default_factory=lambda: _flag("RAG_DEMO"))
