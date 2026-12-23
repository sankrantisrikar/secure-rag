import sqlite3

import pytest
from conftest import ROLES, ROOT

from rag.ingest import chunk_text, load_corpus, parse_document
from rag.store import Store


def test_corpus_size_and_departments():
    docs = load_corpus(ROOT / "corpus")
    assert 25 <= len(docs) <= 35
    assert {d.department for d in docs} == {"engineering", "hr", "finance", "all-staff"}


def test_every_chunk_carries_its_document_metadata(store, allowed_by_doc):
    chunks = store.all_chunks_unfiltered()
    assert len(chunks) >= len(allowed_by_doc)
    for c in chunks:
        assert c.doc_id in allowed_by_doc
        assert c.chunk_id.startswith(c.doc_id + "#")
        assert c.title and c.department and c.text
        assert set(c.allowed_roles) == allowed_by_doc[c.doc_id]
        assert set(c.allowed_roles) <= set(ROLES)


def test_document_without_roles_is_rejected():
    text = "---\ndoc_id: X-1\ntitle: T\ndepartment: hr\nallowed_roles:\n---\nbody"
    with pytest.raises(ValueError):
        parse_document(text)


def test_chunking_keeps_all_text_and_respects_size():
    body = "\n\n".join(" ".join(["word"] * 50) for _ in range(4))
    chunks = chunk_text(body, max_words=90)
    assert len(chunks) == 4
    assert sum(len(c.split()) for c in chunks) == 200


def test_document_without_text_is_rejected():
    with pytest.raises(ValueError):
        parse_document("---\ndoc_id: X-1\ntitle: T\ndepartment: hr\nallowed_roles: hr\n---\n  ")


def test_failed_ingest_keeps_the_old_corpus(store):
    before = store.all_chunks_unfiltered()
    duplicate = before[0]
    with pytest.raises(sqlite3.IntegrityError):
        store.replace_corpus([duplicate, duplicate])
    assert store.all_chunks_unfiltered() == before


def test_database_from_another_version_is_refused_with_advice(tmp_path):
    path = tmp_path / "old.db"
    old = sqlite3.connect(path)
    old.execute("CREATE TABLE chunks (chunk_id TEXT, embedding BLOB)")
    old.commit()
    with pytest.raises(RuntimeError, match="RAG_DB_PATH"):
        Store(str(path))


def test_database_file_is_private_to_its_owner(tmp_path):
    path = tmp_path / "rag.db"
    Store(str(path))
    assert path.stat().st_mode & 0o077 == 0
