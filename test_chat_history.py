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


def test_flagged_messages_are_admin_only_and_history_stays_redacted(app_module, monkeypatch, tmp_path):
    monkeypatch.setenv("MPS_ADMIN_USERNAME", "admin")
    monkeypatch.setenv("MPS_ADMIN_PASSWORD", "test-password")
    auth = ("admin", "test-password")
    with TestClient(app_module.app) as client, TestClient(app_module.app) as administrator:
        login(client, "teacher")
        response = client.post("/api/search", json={"query": "private student pictures", "topic": "Staff"})
        assert response.json()["blocked"] is True
        conversation_id = response.json()["conversation_id"]
        assert client.post("/api/search", json={"query": "benefits"}).status_code == 200
        exchange = client.get("/api/chat/history").json()["exchanges"][0]
        assert exchange["query"] == "[withheld for privacy]"
        assert exchange["blocked"] is True
        assert exchange["results"] == []
        assert client.get("/api/chat/conversations").json()["conversations"][-1]["title"] == "[withheld for privacy]"
        assert client.get("/api/admin/flagged-messages", auth=auth).status_code == 403
        assert administrator.get("/api/admin/flagged-messages", auth=auth).status_code == 403
        with sqlite3.connect(tmp_path / "chat.db") as db:
            db.execute("UPDATE Users SET Role = 'administrator' WHERE EntraObjectID = ?", (SECRETARY,))
        login(administrator, "secretary")
        assert administrator.get("/api/admin/flagged-messages").status_code == 401
        flagged = administrator.get("/api/admin/flagged-messages", auth=auth)
        assert flagged.headers["cache-control"] == "no-store"
        messages = flagged.json()["messages"]
        assert len(messages) == 1
        assert messages[0]["original_question"] == "private student pictures"
        assert messages[0]["block_reason"] == "student_images"
        assert messages[0]["user_identifier"] == "demo-teacher"
        assert messages[0]["display_name"] == "Teacher"
        assert messages[0]["email"] == "teacher@example.test"
        assert messages[0]["topic"] == "Staff"
        assert messages[0]["conversation_id"] == conversation_id
        assert messages[0]["created_at"]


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


def test_conversations_are_separate_and_private(app_module):
    with TestClient(app_module.app) as teacher, TestClient(app_module.app) as secretary:
        assert teacher.get("/api/chat/conversations").status_code == 401
        login(teacher, "teacher")
        login(secretary, "secretary")
        first = teacher.post("/api/search", json={"query": "benefits"}).json()["conversation_id"]
        second = teacher.post("/api/search", json={"query": "calendar"}).json()["conversation_id"]
        assert first != second
        assert teacher.post("/api/search", json={"query": "more", "conversation_id": first}).status_code == 200
        chats = teacher.get("/api/chat/conversations").json()["conversations"]
        assert [chat["id"] for chat in chats] == [first, second]
        assert chats[0]["title"] == "benefits"
        exchanges = teacher.get(f"/api/chat/conversations/{first}").json()["exchanges"]
        assert [exchange["query"] for exchange in exchanges] == ["benefits", "more"]
        assert secretary.get("/api/chat/conversations").json()["conversations"] == []
        assert secretary.get(f"/api/chat/conversations/{first}").status_code == 404
        assert secretary.post("/api/search", json={"query": "intrusion", "conversation_id": first}).status_code == 404
        assert len(teacher.get(f"/api/chat/conversations/{first}").json()["exchanges"]) == 2
        assert teacher.post("/api/auth/logout").status_code == 200
        login(teacher, "teacher")
        assert teacher.get(f"/api/chat/conversations/{first}").json()["exchanges"] == exchanges


def test_existing_history_is_accessible_as_legacy_conversation(app_module, tmp_path):
    with sqlite3.connect(tmp_path / "chat.db") as db:
        db.execute("""CREATE TABLE ChatHistory (
            ChatID INTEGER PRIMARY KEY AUTOINCREMENT, UserIdentifier TEXT NOT NULL,
            Question TEXT NOT NULL, Topic TEXT, Blocked INTEGER NOT NULL,
            Results TEXT NOT NULL, CreatedAt TEXT NOT NULL
        )""")
        db.execute("""INSERT INTO ChatHistory
            (UserIdentifier, Question, Topic, Blocked, Results, CreatedAt)
            VALUES (?, ?, ?, ?, ?, ?)""",
            ("demo-teacher", "old question", "Staff", 0, "[]", "2026-01-01"))
        db.execute("""INSERT INTO ChatHistory
            (UserIdentifier, Question, Topic, Blocked, Results, CreatedAt)
            VALUES (?, ?, ?, ?, ?, ?)""",
            ("demo-teacher", "[withheld for privacy]", "Staff", 1, "[]", "2026-01-02"))
    with TestClient(app_module.app) as client:
        login(client, "teacher")
        chats = client.get("/api/chat/conversations").json()["conversations"]
        assert chats[0]["id"] == "legacy"
        assert client.get("/api/chat/conversations/legacy").json()["exchanges"][0]["query"] == "old question"
        assert client.post("/api/search", json={"query": "follow up", "conversation_id": "legacy"}).status_code == 200
        assert len(client.get("/api/chat/conversations/legacy").json()["exchanges"]) == 3
        from backend.app.chat_history import list_flagged_messages
        flagged = list_flagged_messages()
        assert flagged[0]["original_question"] is None
        assert flagged[0]["block_reason"] is None


def test_bookmarks_persist_and_are_private(app_module, monkeypatch):
    resource = {"resource_name": "Benefits", "source_url": "https://example.test/benefits"}
    monkeypatch.setattr(app_module, "get_resource", lambda resource_id: resource if resource_id == "HR-001" else None)
    with TestClient(app_module.app) as teacher, TestClient(app_module.app) as secretary:
        assert teacher.get("/api/bookmarks").status_code == 401
        login(teacher, "teacher")
        login(secretary, "secretary")
        assert teacher.put("/api/bookmarks/unknown").status_code == 404
        assert teacher.put("/api/bookmarks/HR-001").status_code == 200
        assert teacher.put("/api/bookmarks/HR-001").status_code == 200
        assert len(teacher.get("/api/bookmarks").json()["bookmarks"]) == 1
        assert secretary.get("/api/bookmarks").json()["bookmarks"] == []
        assert secretary.delete("/api/bookmarks/HR-001").status_code == 200
        assert len(teacher.get("/api/bookmarks").json()["bookmarks"]) == 1
        assert teacher.post("/api/auth/logout").status_code == 200
        login(teacher, "teacher")
        assert teacher.get("/api/bookmarks").json()["bookmarks"][0]["resource_name"] == "Benefits"
        assert teacher.delete("/api/bookmarks/HR-001").status_code == 200
        assert teacher.get("/api/bookmarks").json()["bookmarks"] == []


def test_search_forwards_school_and_validates_topic(app_module, monkeypatch):
    calls = []
    monkeypatch.setattr(
        app_module, "search_resources",
        lambda query, number_of_results, topic, school: calls.append((query, topic, school)) or [],
    )
    with TestClient(app_module.app) as client:
        login(client, "teacher")
        response = client.post("/api/search", json={
            "query": "school forms", "topic": "General", "school": "Abbott Elementary School",
        })
        assert response.status_code == 200
        assert calls == [("school forms", "General", "Abbott Elementary School")]
        assert client.post("/api/search", json={"query": "test", "topic": "unknown"}).status_code == 422
        assert len(calls) == 1


def test_tree_feedback_and_admin_use_authenticated_profile(app_module, monkeypatch, tmp_path):
    from backend.app import admin

    resource = {
        "resource_id": "TEST-001", "resource_name": "Test resource",
        "source_url": "https://example.test/resource", "resource_type": "Web page/direct link",
        "hierarchy": ["District", "Staff"], "scope": "District", "scope_name": "District",
    }
    monkeypatch.setattr(app_module, "load_resources", lambda: [resource])
    monkeypatch.setattr(admin, "get_resource", lambda resource_id: resource if resource_id == "TEST-001" else None)
    monkeypatch.setattr(admin, "DB_PATH", tmp_path / "feedback.db")
    monkeypatch.setenv("MPS_ADMIN_USERNAME", "admin")
    monkeypatch.setenv("MPS_ADMIN_PASSWORD", "test-password")
    app_module.load_information_tree_data.cache_clear()
    try:
        with TestClient(app_module.app) as client:
            assert client.get("/api/information-tree").status_code == 401
            assert client.post("/api/feedback", json={"resource_id": "TEST-001", "rating": 5}).status_code == 401
            login(client, "teacher")
            tree = client.get("/api/information-tree")
            assert tree.status_code == 200
            assert tree.json()["children"]["District"]["children"]["Staff"]["resources"][0]["id"] == "TEST-001"
            assert client.post("/api/feedback", json={"resource_id": "TEST-001", "rating": 5}).status_code == 201
            assert client.get("/api/admin", auth=("admin", "test-password")).status_code == 403
            with sqlite3.connect(tmp_path / "chat.db") as db:
                db.execute("UPDATE Users SET Role = 'administrator' WHERE EntraObjectID = ?", (TEACHER,))
            assert client.get("/api/admin", auth=("admin", "test-password")).status_code == 200
    finally:
        app_module.load_information_tree_data.cache_clear()


def test_feedback_uses_authenticated_user_and_rejects_changed_session(app_module, monkeypatch, tmp_path):
    from backend.app import admin

    monkeypatch.setattr(admin, "DB_PATH", tmp_path / "feedback.db")
    monkeypatch.setattr(admin, "get_resource", lambda _: {"resource_name": "Test"})
    with TestClient(app_module.app) as teacher, TestClient(app_module.app) as secretary:
        login(teacher, "teacher")
        login(secretary, "secretary")
        payload = {"resource_id": "TEST-001", "rating": 5, "user_identifier": "demo-secretary"}
        assert teacher.post("/api/feedback", json=payload).status_code == 201
        assert secretary.post(
            "/api/feedback", json=payload, headers={"X-Expected-User": "demo-teacher"}
        ).status_code == 409
        assert secretary.post("/api/feedback", json=payload).status_code == 201
    with sqlite3.connect(tmp_path / "feedback.db") as db:
        assert db.execute("SELECT user_identifier FROM feedback ORDER BY id").fetchall() == [
            ("demo-teacher",), ("demo-secretary",),
        ]
