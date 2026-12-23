"""Operator view. It names documents that people may not read, so it must never serve an ordinary user.

These routes exist only when RAG_DEMO is on, and each one needs the operator token.
"""
from __future__ import annotations

from typing import Callable

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from .auth import Directory, User
from .service import Assistant, unique


class RoleChange(BaseModel):
    role: str | None


def operator_router(assistant: Assistant, directory: Directory, current_user: Callable) -> APIRouter:
    store = assistant.store

    def require_operator(user: User = Depends(current_user)) -> User:
        if not user.operator:
            assistant.log("operator_denied", 404, user)
            raise HTTPException(404, "Not Found")  # the same reply as a route that does not exist
        return user

    router = APIRouter(prefix="/operator", dependencies=[Depends(require_operator)])

    @router.get("/people")
    def people() -> dict:
        """The whole library, and what each person may and may not read at this moment."""
        documents = {c.doc_id: {"doc_id": c.doc_id, "title": c.title, "department": c.department,
                                "allowed_roles": c.allowed_roles} for c in store.all_chunks_unfiltered()}
        rows = []
        for person in directory.people():
            permitted = unique(c.doc_id for c in store.chunks_for_role(person.role))
            rows.append({"user": person.user, "name": person.name, "job": person.job, "role": person.role,
                         "permitted": permitted, "withheld": [d for d in documents if d not in permitted]})
        return {"documents": list(documents.values()), "people": rows}

    @router.get("/requests/{request_id}")
    def request_trace(request_id: str) -> dict:
        rows = store.audit_rows(request_id=request_id)
        if not rows:
            raise HTTPException(404, "No such request")
        return rows[0]

    @router.put("/people/{user}/role")
    def change_role(user: str, body: RoleChange, operator: User = Depends(require_operator)) -> dict:
        known_roles = {r for c in store.all_chunks_unfiltered() for r in c.allowed_roles}
        if user not in {p.user for p in directory.people()}:
            raise HTTPException(404, "No such person")
        if body.role is not None and body.role not in known_roles:
            raise HTTPException(422, "No such role")
        directory.set_role(user, body.role)
        assistant.log("role_changed", 200, operator, reason=f"{user} now has role {body.role}")
        return people()

    return router
