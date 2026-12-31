from datetime import datetime, timedelta, timezone
from uuid import uuid4

import jwt
import mongomock
import pytest
from fastapi.testclient import TestClient

from app.core.config import get_settings
from app.core.security import create_access_token, hash_password, verify_password
from app.database.mongodb import get_mongo_db
from app.main import app


@pytest.fixture
def auth_api(monkeypatch):
    mongo_client = mongomock.MongoClient()
    db = mongo_client["vexora_auth_test"]

    monkeypatch.setattr(
        get_settings(),
        "JWT_SECRET_KEY",
        "test-secret-key-for-authentication",
    )
    app.dependency_overrides[get_mongo_db] = lambda: db

    with TestClient(app) as client:
        yield client, db

    app.dependency_overrides.clear()
    mongo_client.close()


def test_password_hashing_and_verification():
    hashed = hash_password("StrongPassword123")
    assert hashed != "StrongPassword123"
    assert verify_password("StrongPassword123", hashed)
    assert not verify_password("WrongPassword123", hashed)


def test_password_hashing_rejects_more_than_72_bytes():
    with pytest.raises(ValueError):
        hash_password("a" * 73)


def test_register_login_and_authenticated_profile(auth_api):
    client, _ = auth_api

    registration = client.post(
        "/api/auth/register",
        json={
            "name": "Test User",
            "email": "TEST@example.com",
            "password": "StrongPassword123",
        },
    )
    assert registration.status_code == 201
    assert registration.json()["user"]["email"] == "test@example.com"

    login = client.post(
        "/api/auth/login",
        json={
            "email": "test@example.com",
            "password": "StrongPassword123",
        },
    )
    assert login.status_code == 200
    token = login.json()["access_token"]

    profile = client.get(
        "/api/auth/me",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert profile.status_code == 200
    assert profile.json()["email"] == "test@example.com"


def test_duplicate_registration_is_rejected(auth_api):
    client, _ = auth_api
    data = {
        "name": "Test User",
        "email": "duplicate@example.com",
        "password": "StrongPassword123",
    }
    assert client.post("/api/auth/register", json=data).status_code == 201
    assert client.post("/api/auth/register", json=data).status_code == 409


def test_login_rejects_wrong_password(auth_api):
    client, _ = auth_api
    response = client.post(
        "/api/auth/login",
        json={
            "email": "unknown@example.com",
            "password": "WrongPassword123",
        },
    )
    assert response.status_code == 401


def test_missing_and_malformed_tokens_are_rejected(auth_api):
    client, _ = auth_api
    assert client.get("/api/auth/me").status_code == 401

    response = client.get(
        "/api/auth/me",
        headers={"Authorization": "Bearer invalid-token"},
    )
    assert response.status_code == 401


def test_expired_token_is_rejected(auth_api):
    client, db = auth_api
    user_id = str(uuid4())
    db.users.insert_one({
        "_id": user_id,
        "name": "Expired Token User",
        "email": "expired@example.com",
        "hashed_password": hash_password("StrongPassword123"),
        "role": "BUSINESS",
        "is_active": True,
    })

    settings = get_settings()
    expired_token = jwt.encode(
        {
            "sub": user_id,
            "exp": datetime.now(timezone.utc) - timedelta(minutes=5),
        },
        settings.JWT_SECRET_KEY,
        algorithm=settings.JWT_ALGORITHM,
    )

    response = client.get(
        "/api/auth/me",
        headers={"Authorization": f"Bearer {expired_token}"},
    )
    assert response.status_code == 401


def test_inactive_user_is_rejected(auth_api):
    client, db = auth_api
    user_id = str(uuid4())
    db.users.insert_one({
        "_id": user_id,
        "name": "Inactive User",
        "email": "inactive@example.com",
        "hashed_password": hash_password("StrongPassword123"),
        "role": "BUSINESS",
        "is_active": False,
    })

    response = client.get(
        "/api/auth/me",
        headers={"Authorization": f"Bearer {create_access_token(user_id)}"},
    )
    assert response.status_code == 401


def test_invalid_user_id_in_token_is_rejected(auth_api):
    client, _ = auth_api
    settings = get_settings()
    token = jwt.encode(
        {"sub": "not-a-valid-uuid"},
        settings.JWT_SECRET_KEY,
        algorithm=settings.JWT_ALGORITHM,
    )

    response = client.get(
        "/api/auth/me",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert response.status_code == 401


def test_authentication_rejects_missing_jwt_secret(auth_api, monkeypatch):
    client, _ = auth_api

    monkeypatch.setattr(get_settings(), "JWT_SECRET_KEY", "")

    response = client.get(
        "/api/auth/me",
        headers={"Authorization": "Bearer some-token"},
    )

    assert response.status_code == 401
