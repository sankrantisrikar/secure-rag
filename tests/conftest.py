import json
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from rag.api import create_app  # noqa: E402
from rag.config import Settings  # noqa: E402
from rag.ingest import ingest, ingest_documents, load_corpus  # noqa: E402
from rag.retrieval import Retriever  # noqa: E402
from rag.store import Store  # noqa: E402

ROLES = ("engineer", "hr", "finance")
TOKENS = {"engineer": "demo-engineer-token", "hr": "demo-hr-token", "finance": "demo-finance-token"}
CORPUS = load_corpus(ROOT / "corpus")


def as_role(role):
    return {"Authorization": f"Bearer {TOKENS[role]}"}


NO_ROLE = {"Authorization": "Bearer demo-no-role-token"}
OPERATOR = {"Authorization": "Bearer demo-operator-token"}


def client_for(docs, **settings):
    """A running API over any list of documents. The store is on client.app_store."""
    store = Store(":memory:")
    ingest_documents(store, docs)
    client = TestClient(create_app(Settings(**settings), store=store))
    client.app_store = store
    return client


@pytest.fixture()
def store():
    s = Store(":memory:")
    ingest(s, ROOT / "corpus")
    return s


@pytest.fixture()
def retriever(store):
    return Retriever(store)


@pytest.fixture()
def client(store):
    return TestClient(create_app(Settings(), store=store))


@pytest.fixture()
def demo_client(store):
    return TestClient(create_app(Settings(demo=True), store=store))


@pytest.fixture(scope="session")
def allowed_by_doc():
    """Ground truth read from the corpus files, independent of the store."""
    return {d.doc_id: set(d.allowed_roles) for d in CORPUS}


@pytest.fixture(scope="session")
def questions():
    """Both question sets."""
    return [json.loads(line) for name in ("questions", "heldout")
            for line in (ROOT / "evals" / f"{name}.jsonl").read_text().splitlines() if line.strip()]
