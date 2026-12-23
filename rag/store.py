"""All storage goes through this module. Nothing outside this file runs SQL.

Default backend: SQLite. sql/pgvector_schema.sql is an unrun sketch for PostgreSQL.
"""
from __future__ import annotations

import json
import sqlite3
import threading
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

SCHEMA_VERSION = 2
SCHEMA = """
CREATE TABLE IF NOT EXISTS documents (
    doc_id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    department TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS chunks (
    chunk_id TEXT PRIMARY KEY,
    doc_id TEXT NOT NULL REFERENCES documents(doc_id),
    ord INTEGER NOT NULL,
    text TEXT NOT NULL
);
-- One row per (chunk, role). The permission filter is a join on this table.
CREATE TABLE IF NOT EXISTS chunk_roles (
    chunk_id TEXT NOT NULL REFERENCES chunks(chunk_id),
    role TEXT NOT NULL,
    PRIMARY KEY (chunk_id, role)
);
CREATE INDEX IF NOT EXISTS idx_chunk_roles_role ON chunk_roles(role);
CREATE TABLE IF NOT EXISTS audit_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    request_id TEXT NOT NULL UNIQUE,
    event TEXT NOT NULL,
    status INTEGER NOT NULL,
    user TEXT,
    role TEXT,
    reason TEXT,
    requested_doc_id TEXT,
    question_hmac TEXT,
    question_chars INTEGER,
    question_text TEXT,
    permitted_doc_ids TEXT NOT NULL,
    retrieved_chunk_ids TEXT NOT NULL,
    retrieved_doc_ids TEXT NOT NULL,
    cited_doc_ids TEXT NOT NULL,
    refused INTEGER,
    answerer TEXT
);
"""
AUDIT_LISTS = ("permitted_doc_ids", "retrieved_chunk_ids", "retrieved_doc_ids", "cited_doc_ids")

_CHUNK_SELECT = """
SELECT c.chunk_id, c.doc_id, d.title, d.department, c.ord, c.text,
       (SELECT group_concat(r2.role) FROM chunk_roles r2 WHERE r2.chunk_id = c.chunk_id)
FROM chunks c JOIN documents d ON d.doc_id = c.doc_id
"""


@dataclass(frozen=True)
class Chunk:
    chunk_id: str
    doc_id: str
    title: str
    department: str
    ord: int
    text: str
    allowed_roles: tuple[str, ...]

    @property
    def search_text(self) -> str:
        return f"{self.title}. {self.text}"


class Store:
    def __init__(self, path: str = ":memory:"):
        self._conn = sqlite3.connect(path, check_same_thread=False)
        self._lock = threading.Lock()
        with self._lock, self._conn:
            version = self._conn.execute("PRAGMA user_version").fetchone()[0]
            has_tables = self._conn.execute("SELECT count(*) FROM sqlite_master").fetchone()[0] > 0
            if has_tables and version != SCHEMA_VERSION:
                raise RuntimeError(
                    f"{path} was made by another version of this project. Move it away, or set RAG_DB_PATH to "
                    "a new file. The corpus is rebuilt from corpus/. The old audit log stays in the old file.")
            self._conn.executescript(SCHEMA)
            self._conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
        if path != ":memory:":
            Path(path).chmod(0o600)  # the file holds every document and the audit log

    # ---- corpus -----------------------------------------------------------
    def replace_corpus(self, chunks: list[Chunk]) -> None:
        """Swap the whole corpus in one transaction. A reader sees the old or the new one, never a mix."""
        for c in chunks:
            if not c.allowed_roles:
                raise ValueError(f"chunk {c.chunk_id} has no allowed roles")
        with self._lock, self._conn:
            for table in ("chunk_roles", "chunks", "documents"):
                self._conn.execute(f"DELETE FROM {table}")
            documents = {c.doc_id: (c.doc_id, c.title, c.department) for c in chunks}
            self._conn.executemany("INSERT INTO documents VALUES (?, ?, ?)", documents.values())
            self._conn.executemany("INSERT INTO chunks VALUES (?, ?, ?, ?)",
                                   [(c.chunk_id, c.doc_id, c.ord, c.text) for c in chunks])
            self._conn.executemany("INSERT INTO chunk_roles VALUES (?, ?)",
                                   [(c.chunk_id, role) for c in chunks for role in c.allowed_roles])

    def set_document_roles(self, doc_id: str, roles: list[str]) -> None:
        """Replace who may read a document. An empty list means nobody. The next request sees it."""
        with self._lock, self._conn:
            ids = [r[0] for r in self._conn.execute("SELECT chunk_id FROM chunks WHERE doc_id = ?", (doc_id,))]
            if not ids:
                raise KeyError(doc_id)
            self._conn.executemany("DELETE FROM chunk_roles WHERE chunk_id = ?", [(i,) for i in ids])
            self._conn.executemany("INSERT INTO chunk_roles VALUES (?, ?)", [(i, r) for i in ids for r in set(roles)])

    def is_empty(self) -> bool:
        with self._lock:
            return self._conn.execute("SELECT NOT EXISTS (SELECT 1 FROM chunks)").fetchone()[0] == 1

    def chunks_for_role(self, role: str | None) -> list[Chunk]:
        """The permission filter. Only chunks the role may read leave the database."""
        if role is None:
            return []
        return self._chunks(_CHUNK_SELECT + "JOIN chunk_roles r ON r.chunk_id = c.chunk_id "
                            "WHERE r.role = ? ORDER BY c.chunk_id", (role,))

    def document_for_role(self, role: str | None, doc_id: str) -> list[Chunk]:
        """One document's chunks, or [] when it does not exist or the role may not read it."""
        return self._chunks(_CHUNK_SELECT + "JOIN chunk_roles r ON r.chunk_id = c.chunk_id "
                            "WHERE r.role = ? AND c.doc_id = ? ORDER BY c.ord", (role, doc_id))

    def all_chunks_unfiltered(self) -> list[Chunk]:
        """No permission filter. For the operator view, tests and the unsafe eval baselines only."""
        return self._chunks(_CHUNK_SELECT + "ORDER BY c.chunk_id", ())

    def _chunks(self, sql: str, params: tuple) -> list[Chunk]:
        with self._lock:
            rows = self._conn.execute(sql, params).fetchall()
        return [Chunk(*r[:6], tuple(sorted(r[6].split(","))) if r[6] else ()) for r in rows]

    # ---- audit log --------------------------------------------------------
    def log_event(self, *, request_id: str, event: str, status: int, **fields) -> None:
        row = {"ts": datetime.now(timezone.utc).isoformat(timespec="seconds"),
               "request_id": request_id, "event": event, "status": status, **fields}
        for key in AUDIT_LISTS:
            row[key] = json.dumps(row.get(key, []))
        columns = ", ".join(row)
        with self._lock, self._conn:
            self._conn.execute(f"INSERT INTO audit_log ({columns}) VALUES ({', '.join('?' * len(row))})",
                               tuple(row.values()))

    def audit_rows(self, user: str | None = None, doc_id: str | None = None, request_id: str | None = None,
                   limit: int = 100) -> list[dict]:
        """Newest first. doc_id matches rows that retrieved the document or asked for it by id."""
        sql, params = "SELECT * FROM audit_log WHERE 1=1", []
        for column, value in (("user", user), ("request_id", request_id)):
            if value:
                sql += f" AND {column} = ?"
                params.append(value)
        if doc_id:
            sql += " AND (requested_doc_id = ? OR EXISTS (SELECT 1 FROM json_each(retrieved_doc_ids) WHERE value = ?))"
            params += [doc_id, doc_id]
        with self._lock:
            cur = self._conn.execute(sql + " ORDER BY id DESC LIMIT ?", (*params, limit))
            cols = [c[0] for c in cur.description]
            rows = [dict(zip(cols, r, strict=True)) for r in cur.fetchall()]
        for row in rows:
            for key in AUDIT_LISTS:
                row[key] = json.loads(row[key])
            row["refused"] = None if row["refused"] is None else bool(row["refused"])
        return rows

    def purge_audit(self, older_than_days: int) -> int:
        cutoff = (datetime.now(timezone.utc) - timedelta(days=older_than_days)).isoformat(timespec="seconds")
        with self._lock, self._conn:
            return self._conn.execute("DELETE FROM audit_log WHERE ts < ?", (cutoff,)).rowcount

    def close(self) -> None:
        self._conn.close()
