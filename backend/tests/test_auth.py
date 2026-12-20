from datetime import timedelta

import pytest
from fastapi import HTTPException
from fastapi.security import HTTPAuthorizationCredentials

from backend.app.core.security import (
    create_access_token,
    decode_access_token,
    get_current_user,
    get_password_hash,
    require_roles,
    verify_password,
)


def test_password_hash_success_and_verification_success():
    password_hash = get_password_hash("Password123!")

    assert password_hash.startswith("$2")
    assert verify_password("Password123!", password_hash) is True


def test_password_verification_failure():
    password_hash = get_password_hash("Password123!")

    assert verify_password("WrongPassword!", password_hash) is False


def test_create_access_token_contains_subject_role_and_expiration():
    token = create_access_token(
        {"sub": "user-1", "role": "admin", "email": "admin@example.com"},
        expires_delta=timedelta(minutes=5),
    )

    payload = decode_access_token(token)

    assert payload["sub"] == "user-1"
    assert payload["role"] == "admin"
    assert payload["email"] == "admin@example.com"
    assert "exp" in payload


def test_decode_access_token_rejects_invalid_token():
    with pytest.raises(HTTPException) as exc_info:
        decode_access_token("not-a-valid-jwt")

    assert exc_info.value.status_code == 401
    assert exc_info.value.detail == "Could not validate credentials"


def test_get_current_user_success():
    token = create_access_token(
        {
            "sub": "user-2",
            "role": "researcher",
            "email": "researcher@example.com",
            "full_name": "Rita Researcher",
        }
    )
    credentials = HTTPAuthorizationCredentials(
        scheme="Bearer",
        credentials=token,
    )

    user = get_current_user(credentials)

    assert user == {
        "id": "user-2",
        "email": "researcher@example.com",
        "full_name": "Rita Researcher",
        "role": "researcher",
    }


def test_get_current_user_rejects_missing_role_claim():
    token = create_access_token({"sub": "user-3"})
    credentials = HTTPAuthorizationCredentials(
        scheme="Bearer",
        credentials=token,
    )

    with pytest.raises(HTTPException) as exc_info:
        get_current_user(credentials)

    assert exc_info.value.status_code == 401
    assert exc_info.value.detail == "Token payload missing required user credentials"


def test_require_roles_allows_authorized_user():
    checker = require_roles(["admin", "campaign_manager"])

    user = {"id": "admin-1", "role": "admin"}

    assert checker(user) == user


def test_require_roles_rejects_unauthorized_user():
    checker = require_roles(["admin"])

    with pytest.raises(HTTPException) as exc_info:
        checker({"id": "researcher-1", "role": "researcher"})

    assert exc_info.value.status_code == 403
    assert "Operation not permitted" in exc_info.value.detail
