"""FastAPI service. Run: uvicorn rag.api:app --port 8000"""
from __future__ import annotations

import json
import re
from pathlib import Path

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .answer import Answerer, make_answerer
from .auth import AuthError, Directory, User
from .config import Settings
from .ingest import ingest
from .operator_view import operator_router
from .retrieval import Retriever
from .service import Assistant, unique
from .store import Store

WEB = Path(__file__).resolve().parent / "web"
DOC_ID = re.compile(r"[A-Z]{2,5}-\d{1,5}")


class AskRequest(BaseModel):
    question: str = Field(min_length=1, max_length=1000)
    k: int | None = Field(default=None, ge=1, le=10)


class CitationOut(BaseModel):
    doc_id: str
    title: str
    chunk_id: str


class AskResponse(BaseModel):
    """Everything a user receives. No field may depend on a document they cannot read."""
    answer: str
    refused: bool
    citations: list[CitationOut]
    retrieved_doc_ids: list[str]
    user: str
    role: str | None
    request_id: str


class DocumentOut(BaseModel):
    doc_id: str
    title: str
    text: str


def create_app(settings: Settings | None = None, store: Store | None = None,
               answerer: Answerer | None = None) -> FastAPI:
    settings = settings or Settings()
    if store is None:
        store = Store(settings.db_path)
        if store.is_empty():
            ingest(store, settings.corpus_dir)
    directory = Directory.load(settings.users_path)
    assistant = Assistant(store, Retriever(store),
                          answerer or make_answerer(settings.answerer, settings.refusal_threshold),
                          mode=settings.retrieval_mode, top_k=settings.top_k,
                          audit_key=settings.audit_key, audit_question_text=settings.audit_question_text)

    app = FastAPI(title="Secure RAG", docs_url="/docs" if settings.demo else None, redoc_url=None,
                  openapi_url="/openapi.json" if settings.demo else None)

    def current_user(request: Request, authorization: str | None = Header(default=None)) -> User:
        try:
            request.state.user = directory.authenticate(authorization)
        except AuthError as exc:
            assistant.log("auth_failed", 401, reason=str(exc))  # the token itself is never logged
            raise HTTPException(401, str(exc), headers={"WWW-Authenticate": "Bearer"}) from None
        return request.state.user

    @app.exception_handler(RequestValidationError)
    async def invalid_request(request: Request, exc: RequestValidationError) -> JSONResponse:
        # A body that is not JSON fails before sign-in, so there may be no user.
        assistant.log("invalid_request", 422, getattr(request.state, "user", None))
        errors = [{"loc": e["loc"], "msg": e["msg"]} for e in exc.errors()]
        return JSONResponse({"detail": errors}, status_code=422)

    @app.get("/health")
    def health() -> dict:
        # No document or chunk count here: anyone could compare it with what they can see.
        return {"status": "unavailable" if store.is_empty() else "ok"}

    @app.post("/ask", response_model=AskResponse)
    def ask(body: AskRequest, user: User = Depends(current_user)) -> AskResponse:
        result = assistant.ask(user, body.question, body.k)
        return AskResponse(
            answer=result.answer.text, refused=result.answer.refused,
            citations=[CitationOut(**c.__dict__) for c in result.answer.citations],
            retrieved_doc_ids=unique(h.chunk.doc_id for h in result.hits),
            user=user.user, role=user.role, request_id=result.request_id)

    @app.get("/documents/{doc_id}", response_model=DocumentOut)
    def document(doc_id: str, user: User = Depends(current_user)) -> DocumentOut:
        chunks = assistant.read_document(user, doc_id, is_valid_id=bool(DOC_ID.fullmatch(doc_id)))
        if not chunks:
            raise HTTPException(404, "Document not found")
        return DocumentOut(doc_id=doc_id, title=chunks[0].title, text="\n\n".join(c.text for c in chunks))

    if settings.demo:
        app.include_router(operator_router(assistant, directory, current_user))
        add_demo_page(app, settings)
    return app


def add_demo_page(app: FastAPI, settings: Settings) -> None:
    @app.get("/", include_in_schema=False)
    def page() -> FileResponse:
        return FileResponse(WEB / "index.html")

    @app.get("/demo/tokens", include_in_schema=False)
    def demo_tokens() -> dict:
        """The page plays several people at once, so it needs their public demo tokens."""
        tokens = json.loads(Path(settings.users_path).read_text(encoding="utf-8"))["tokens"]
        return {entry["user"]: token for token, entry in tokens.items()}

    app.mount("/web", StaticFiles(directory=WEB), name="web")


def __getattr__(name: str):  # lazy, so importing this module has no side effects
    if name == "app":
        return create_app()
    raise AttributeError(name)
