"""Supabase JWT verification and FastAPI authentication dependencies."""

from functools import lru_cache
import time
from typing import Any
from uuid import UUID

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jwt import InvalidTokenError, PyJWKClient, PyJWKClientConnectionError, PyJWKClientError
from pydantic import BaseModel, Field

from app.core.config import Settings, get_settings

ALLOWED_ASYMMETRIC_ALGS = ("ES256", "RS256")

bearer_scheme = HTTPBearer(auto_error=False)


class AuthenticatedUser(BaseModel):
    """Verified Supabase user identity extracted from a validated JWT."""

    user_id: UUID
    email: str | None = None
    role: str
    access_token: str
    claims: dict[str, Any] = Field(default_factory=dict)


@lru_cache(maxsize=4)
def _get_jwk_client(jwks_url: str) -> PyJWKClient:
    """Return a cached PyJWKClient for the given Supabase JWKS endpoint."""
    return PyJWKClient(jwks_url, cache_keys=True, lifespan=300, timeout=30)


class SupabaseJWTVerifier:
    """Cryptographically verifies Supabase-issued access tokens."""

    def __init__(
        self,
        settings: Settings,
        jwk_client: PyJWKClient | None = None,
    ) -> None:
        self._settings = settings
        self._jwk_client = jwk_client

    def verify(self, token: str) -> AuthenticatedUser:
        """Validate signature, algorithm, issuer, audience, and expiration."""
        if not self._settings.is_supabase_configured:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Authentication service is not configured.",
            )

        issuer = self._settings.effective_supabase_jwt_issuer
        jwks_url = self._settings.supabase_jwks_url
        if not issuer or not jwks_url:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Authentication service is not configured.",
            )

        try:
            header = jwt.get_unverified_header(token)
        except InvalidTokenError as exc:
            raise self._unauthorized("Invalid authentication token.") from exc

        alg = header.get("alg")
        if not isinstance(alg, str) or alg.lower() == "none":
            raise self._unauthorized("Unsupported authentication token algorithm.")

        signing_key: Any
        allowed_algs: list[str]

        if alg in ALLOWED_ASYMMETRIC_ALGS:
            client = self._jwk_client or _get_jwk_client(jwks_url)
            signing_key = None
            last_conn_error: PyJWKClientConnectionError | None = None
            for attempt in range(3):
                try:
                    signing_key = client.get_signing_key_from_jwt(token).key
                    last_conn_error = None
                    break
                except PyJWKClientConnectionError as exc:
                    last_conn_error = exc
                    if attempt < 2:
                        time.sleep(1.0)
                except (PyJWKClientError, InvalidTokenError) as exc:
                    raise self._unauthorized("Invalid authentication token signature.") from exc
            if last_conn_error is not None or signing_key is None:
                raise HTTPException(
                    status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                    detail="Unable to reach authentication signing keys.",
                ) from last_conn_error
            allowed_algs = [alg]
        elif (
            alg == "HS256"
            and self._settings.supabase_jwt_secret
            and self._settings.supabase_jwt_secret.strip()
        ):
            signing_key = self._settings.supabase_jwt_secret.strip()
            allowed_algs = ["HS256"]
        else:
            raise self._unauthorized("Unsupported authentication token algorithm.")

        try:
            payload = jwt.decode(
                token,
                key=signing_key,
                algorithms=allowed_algs,
                audience=self._settings.supabase_jwt_audience,
                issuer=issuer,
                leeway=10,
                options={
                    "require": ["exp", "sub", "aud", "iss"],
                    "verify_signature": True,
                    "verify_exp": True,
                    "verify_aud": True,
                    "verify_iss": True,
                },
            )
        except InvalidTokenError as exc:
            raise self._unauthorized("Invalid or expired authentication token.") from exc

        role = payload.get("role")
        if role != "authenticated":
            raise self._unauthorized("Authenticated user token required.")

        raw_sub = payload.get("sub")
        try:
            user_id = UUID(str(raw_sub))
        except (TypeError, ValueError) as exc:
            raise self._unauthorized("Invalid token subject.") from exc

        email = payload.get("email")
        if email is not None and not isinstance(email, str):
            email = None

        return AuthenticatedUser(
            user_id=user_id,
            email=email,
            role=role,
            access_token=token,
            claims=payload,
        )

    @staticmethod
    def _unauthorized(detail: str) -> HTTPException:
        return HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=detail,
            headers={"WWW-Authenticate": "Bearer"},
        )


def get_jwt_verifier(
    settings: Settings = Depends(get_settings),
) -> SupabaseJWTVerifier:
    """Dependency returning a configured SupabaseJWTVerifier."""
    return SupabaseJWTVerifier(settings=settings)


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    verifier: SupabaseJWTVerifier = Depends(get_jwt_verifier),
) -> AuthenticatedUser:
    """Extract and verify the Bearer JWT from the Authorization header."""
    if credentials is None or credentials.scheme.lower() != "bearer" or not credentials.credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing authentication credentials.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    return verifier.verify(credentials.credentials)
