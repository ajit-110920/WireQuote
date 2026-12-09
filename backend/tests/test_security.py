"""Unit tests for Supabase ES256/JWKS JWT verification."""

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import uuid4

from cryptography.hazmat.primitives.asymmetric import ec
from fastapi import HTTPException
import jwt
import pytest

from app.core.config import Settings
from app.core.security import SupabaseJWTVerifier


class FakeJWKClient:
    """In-memory JWKS client returning an EC public signing key."""

    def __init__(self, public_key: ec.EllipticCurvePublicKey) -> None:
        self._public_key = public_key

    def get_signing_key_from_jwt(self, _token: str) -> SimpleNamespace:
        return SimpleNamespace(key=self._public_key)


def _make_settings() -> Settings:
    return Settings(
        _env_file=None,
        supabase_url="https://demo.supabase.co",
        supabase_publishable_key="sb_publishable_demo",
        supabase_jwt_audience="authenticated",
    )


def _make_es256_token(
    private_key: ec.EllipticCurvePrivateKey,
    *,
    sub: str | None = None,
    iss: str = "https://demo.supabase.co/auth/v1",
    aud: str = "authenticated",
    role: str = "authenticated",
    exp_delta_seconds: int = 300,
) -> str:
    now = datetime.now(timezone.utc)
    payload: dict[str, object] = {
        "iss": iss,
        "aud": aud,
        "role": role,
        "email": "contractor@example.com",
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(seconds=exp_delta_seconds)).timestamp()),
    }
    if sub is not None:
        payload["sub"] = sub
    return jwt.encode(payload, private_key, algorithm="ES256", headers={"kid": "test-kid"})


def test_valid_es256_jwt_returns_authenticated_user() -> None:
    private_key = ec.generate_private_key(ec.SECP256R1())
    verifier = SupabaseJWTVerifier(
        settings=_make_settings(),
        jwk_client=FakeJWKClient(private_key.public_key()),  # type: ignore[arg-type]
    )
    user_id = str(uuid4())
    token = _make_es256_token(private_key, sub=user_id)

    user = verifier.verify(token)

    assert str(user.user_id) == user_id
    assert user.email == "contractor@example.com"
    assert user.role == "authenticated"
    assert user.access_token == token


def test_expired_jwt_is_rejected() -> None:
    private_key = ec.generate_private_key(ec.SECP256R1())
    verifier = SupabaseJWTVerifier(
        settings=_make_settings(),
        jwk_client=FakeJWKClient(private_key.public_key()),  # type: ignore[arg-type]
    )
    token = _make_es256_token(private_key, sub=str(uuid4()), exp_delta_seconds=-60)

    with pytest.raises(HTTPException) as exc_info:
        verifier.verify(token)

    assert exc_info.value.status_code == 401


def test_tampered_signature_is_rejected() -> None:
    signing_key = ec.generate_private_key(ec.SECP256R1())
    other_key = ec.generate_private_key(ec.SECP256R1())
    verifier = SupabaseJWTVerifier(
        settings=_make_settings(),
        jwk_client=FakeJWKClient(other_key.public_key()),  # type: ignore[arg-type]
    )
    token = _make_es256_token(signing_key, sub=str(uuid4()))

    with pytest.raises(HTTPException) as exc_info:
        verifier.verify(token)

    assert exc_info.value.status_code == 401


def test_wrong_issuer_is_rejected() -> None:
    private_key = ec.generate_private_key(ec.SECP256R1())
    verifier = SupabaseJWTVerifier(
        settings=_make_settings(),
        jwk_client=FakeJWKClient(private_key.public_key()),  # type: ignore[arg-type]
    )
    token = _make_es256_token(
        private_key,
        sub=str(uuid4()),
        iss="https://evil.supabase.co/auth/v1",
    )

    with pytest.raises(HTTPException) as exc_info:
        verifier.verify(token)

    assert exc_info.value.status_code == 401


def test_wrong_audience_is_rejected() -> None:
    private_key = ec.generate_private_key(ec.SECP256R1())
    verifier = SupabaseJWTVerifier(
        settings=_make_settings(),
        jwk_client=FakeJWKClient(private_key.public_key()),  # type: ignore[arg-type]
    )
    token = _make_es256_token(private_key, sub=str(uuid4()), aud="anon")

    with pytest.raises(HTTPException) as exc_info:
        verifier.verify(token)

    assert exc_info.value.status_code == 401


def test_alg_none_and_unconfigured_hs256_are_rejected() -> None:
    private_key = ec.generate_private_key(ec.SECP256R1())
    verifier = SupabaseJWTVerifier(
        settings=_make_settings(),
        jwk_client=FakeJWKClient(private_key.public_key()),  # type: ignore[arg-type]
    )
    none_token = jwt.encode(
        {
            "sub": str(uuid4()),
            "iss": "https://demo.supabase.co/auth/v1",
            "aud": "authenticated",
            "role": "authenticated",
            "exp": int((datetime.now(timezone.utc) + timedelta(minutes=5)).timestamp()),
        },
        key=None,
        algorithm="none",
    )
    hs256_token = jwt.encode(
        {
            "sub": str(uuid4()),
            "iss": "https://demo.supabase.co/auth/v1",
            "aud": "authenticated",
            "role": "authenticated",
            "exp": int((datetime.now(timezone.utc) + timedelta(minutes=5)).timestamp()),
        },
        key="unexpected-secret-key-at-least-32-bytes",
        algorithm="HS256",
    )

    for bad_token in (none_token, hs256_token, "not.a.jwt"):
        with pytest.raises(HTTPException) as exc_info:
            verifier.verify(bad_token)
        assert exc_info.value.status_code == 401


def test_non_authenticated_role_and_invalid_subject_are_rejected() -> None:
    private_key = ec.generate_private_key(ec.SECP256R1())
    verifier = SupabaseJWTVerifier(
        settings=_make_settings(),
        jwk_client=FakeJWKClient(private_key.public_key()),  # type: ignore[arg-type]
    )

    anon_role_token = _make_es256_token(private_key, sub=str(uuid4()), role="anon")
    bad_sub_token = _make_es256_token(private_key, sub="not-a-uuid")
    missing_sub_token = _make_es256_token(private_key, sub=None)

    for bad_token in (anon_role_token, bad_sub_token, missing_sub_token):
        with pytest.raises(HTTPException) as exc_info:
            verifier.verify(bad_token)
        assert exc_info.value.status_code == 401


def test_unconfigured_supabase_returns_503() -> None:
    verifier = SupabaseJWTVerifier(settings=Settings(_env_file=None))

    with pytest.raises(HTTPException) as exc_info:
        verifier.verify("anything")

    assert exc_info.value.status_code == 503
