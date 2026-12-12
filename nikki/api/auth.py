"""Per-install bearer token auth for the B1 loopback API."""
from __future__ import annotations

import hmac
import secrets
from typing import Callable, Optional

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

TOKEN_KEY = "NIKKI_API_TOKEN"
_BEARER = HTTPBearer(auto_error=False)


def load_or_create_token() -> str:
    from nikki.core import keystore

    existing = keystore.get_secret(TOKEN_KEY)
    if existing and existing.strip():
        return existing.strip()
    token = secrets.token_urlsafe(32)
    keystore.set_secret(TOKEN_KEY, token)
    return token


def make_verifier(expected: str) -> Callable:
    def verify(creds: Optional[HTTPAuthorizationCredentials] = Depends(_BEARER)) -> str:
        if creds is None or creds.scheme.lower() != "bearer":
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Missing bearer token")
        if not hmac.compare_digest(creds.credentials.encode("utf-8"), expected.encode("utf-8")):
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid bearer token")
        return creds.credentials

    return verify
