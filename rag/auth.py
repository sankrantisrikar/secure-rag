"""Auth stub. A static bearer token maps to a user in config/users.json.

This is a placeholder for a demo. A real deployment would validate an OAuth or SSO token (OIDC)
and read the role from the identity provider. The rest of the service only depends on User.
"""
from __future__ import annotations

import hmac
import json
from dataclasses import dataclass, replace
from pathlib import Path


@dataclass(frozen=True)
class User:
    user: str
    role: str | None  # None means signed in, but allowed to read nothing
    name: str = ""
    job: str = ""
    operator: bool = False


class AuthError(Exception):
    pass


class Directory:
    """Who holds which token, and which role each person has right now."""

    def __init__(self, by_token: dict[str, User]):
        self._user_by_token = {token: u.user for token, u in by_token.items()}
        self._users = {u.user: u for u in by_token.values()}

    @classmethod
    def load(cls, path: str | Path) -> "Directory":
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
        return cls({token: User(**entry) for token, entry in raw["tokens"].items()})

    def people(self) -> list[User]:
        return [u for u in self._users.values() if not u.operator]

    def set_role(self, user: str, role: str | None) -> None:
        """Held in memory only. The next request by this person uses the new role."""
        self._users[user] = replace(self._users[user], role=role)

    def authenticate(self, authorization: str | None) -> User:
        if not authorization:
            raise AuthError("missing Authorization header")
        scheme, _, token = authorization.partition(" ")
        token = token.strip()
        if scheme.lower() != "bearer" or not token:
            raise AuthError("expected 'Authorization: Bearer <token>'")
        for known, user in self._user_by_token.items():
            if hmac.compare_digest(known.encode(), token.encode()):
                return self._users[user]  # looked up now, so a revoked role is already gone
        raise AuthError("unknown token")
