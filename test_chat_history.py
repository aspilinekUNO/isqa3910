"""Focused chat history tests; run with python -m pytest test_chat_history.py -q."""
import importlib
import sys
import types
import sqlite3
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

TENANT = "11111111-1111-4111-8111-111111111111"
TEACHER = "22222222-2222-4222-8222-222222222222"
SECRETARY = "33333333-3333-4333-8333-333333333333"


@pytest.fixture
def app_module(monkeypatch, tmp_path):
    monkeypatch.setenv("MPS_LOCAL_DB", str(tmp_path / "chat.db"))
    monkeypatch.delenv("USE_AZURE_SQL", raising=False)
    monkeypatch.delenv("AZURE_SQL_SERVER", raising=False)
    monkeypatch.setenv("SESSION_SECRET", "test-session-secret-that-is-long-enough")
    monkeypatch.setenv("SESSION_HTTPS_ONLY", "false")
    monkeypatch.setenv("ENTRA_TENANT_ID", TENANT)
    monkeypatch.setenv("ENTRA_CLIENT_ID", "44444444-4444-4444-8444-444444444444")
    monkeypatch.setenv("ENTRA_CLIENT_SECRET", "test-secret")
    monkeypatch.setenv("ENTRA_REDIRECT_URI", "http://localhost:8000/api/auth/callback")
    search = types.ModuleType("search")
    search.check_query_safety = lambda query: (
        (False, "student_images") if "private" in query else (True, None)
    )
    search.search_resources = lambda *args, **kwargs: [
        {"resource_id": "HR-001", "resource_name": "Benefits", "source_url": "https://example.test"}
    ]
    with patch.dict(sys.modules, {"search": search}):
        sys.modules.pop("backend.app.main", None)
        main = importlib.import_module("backend.app.main")

    class FakeMSAL:
        def initiate_auth_code_flow(self, scopes, redirect_uri):
            return {"auth_uri": "https://login.example.test/", "state": "expected"}

        def acquire_token_by_auth_code_flow(self, flow, response):
            if response.get("state") != flow["state"]:
                raise ValueError("state mismatch")
            return {"id_token_claims": {"tid": TENANT, "oid": response.get("code")}}

    monkeypatch.setattr(main.entra, "create_client", lambda config: FakeMSAL())
    monkeypatch.setattr(main.entra, "verify_id_token", lambda result, config: result["id_token_claims"])
    from backend.app.users import prepare_local_users
    with sqlite3.connect(tmp_path / "chat.db") as connection:
        prepare_local_users(connection)
        connection.executemany(
            """INSERT INTO Users (UserIdentifier, EntraObjectID, DisplayName, Email, Role)
               VALUES (?, ?, ?, ?, ?)""",
            [
                ("demo-teacher", TEACHER, "Teacher", "teacher@example.test", "teacher"),
                ("demo-secretary", SECRETARY, "Secretary", "secretary@example.test", "secretary"),
            ],
        )
    yield main
    sys.modules.pop("backend.app.main", None)


def login(client, user):
    object_id = {"teacher": TEACHER, "secretary": SECRETARY}[user]
    assert client.get("/api/auth/login", follow_redirects=False).status_code == 302
    response = client.get(
        "/api/auth/callback", params={"state": "expected", "code": object_id}, follow_redirects=False
    )
    assert response.status_code == 303


def test_history_survives_login_and_is_isolated(app_module):
    with TestClient(app_module.app) as teacher, TestClient(app_module.app) as secretary:
        assert teacher.get("/api/chat/history").status_code == 401
        assert teacher.post("/api/search", json={"query": "benefits"}).status_code == 401
        login(teacher, "teacher")
        login(secretary, "secretary")
        response = teacher.post("/api/search", json={"query": "benefits", "topic": "Staff"})
        assert response.status_code == 200
        assert response.headers["cache-control"] == "no-store"
        assert secretary.get("/api/chat/history").json()["exchanges"] == []
        assert teacher.post("/api/auth/logout").status_code == 200
        assert teacher.get("/api/chat/history").status_code == 401

    with TestClient(app_module.app) as returning_user:
        login(returning_user, "teacher")
        response = returning_user.get("/api/chat/history")
        assert response.headers["cache-control"] == "no-store"
        exchange = response.json()["exchanges"][0]
        assert exchange["query"] == "benefits"
        assert exchange["topic"] == "Staff"
        assert exchange["results"][0]["resource_id"] == "HR-001"
        assert exchange["created_at"]


def test_blocked_question_text_is_not_stored(app_module, tmp_path):
    with TestClient(app_module.app) as client:
        login(client, "teacher")
        response = client.post("/api/search", json={"query": "private student pictures"})
        assert response.json()["blocked"] is True
        exchange = client.get("/api/chat/history").json()["exchanges"][0]
        assert exchange["query"] == "[withheld for privacy]"
        assert exchange["blocked"] is True
        assert exchange["results"] == []
    assert b"private student pictures" not in (tmp_path / "chat.db").read_bytes()


def test_changed_session_cannot_save_as_another_user(app_module):
    with TestClient(app_module.app) as client:
        login(client, "secretary")
        response = client.post(
            "/api/search",
            headers={"X-Expected-User": "demo-teacher"},
            json={"query": "benefits"},
        )
        assert response.status_code == 409
        assert client.get(
            "/api/chat/history", headers={"X-Expected-User": "demo-teacher"}
        ).status_code == 409
        assert client.get("/api/chat/history").json()["exchanges"] == []


def test_database_failure_is_not_reported_as_success(app_module):
    with TestClient(app_module.app, raise_server_exceptions=False) as client:
        login(client, "teacher")
        with patch.object(app_module, "save_exchange", side_effect=RuntimeError("database down")):
            response = client.post("/api/search", json={"query": "benefits"})
        assert response.status_code == 500
