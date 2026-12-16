import base64
import json
import sqlite3
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager

import pytest
from fastapi.testclient import TestClient

from test_chat_history import SECRETARY, TEACHER, TENANT, app_module


def principal(tenant=TENANT, object_id=TEACHER, email="new@example.test", provider="aad"):
    claims = [
        {"typ": "http://schemas.microsoft.com/identity/claims/tenantid", "val": tenant},
        {"typ": "http://schemas.microsoft.com/identity/claims/objectidentifier", "val": object_id},
        {"typ": "name", "val": "New User"},
    ]
    if email:
        claims.append({"typ": "email", "val": email})
    data = {"auth_typ": provider, "claims": claims}
    return {"X-MS-CLIENT-PRINCIPAL": base64.b64encode(json.dumps(data).encode()).decode()}


def test_auto_provision_restore_and_multitenant_isolation(app_module, monkeypatch):
    monkeypatch.setattr(app_module.app.state, "auth_mode", "app_service")
    object_id = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb"
    other_tenant = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa"
    with TestClient(app_module.app) as client:
        assert client.get("/api/auth/me").json()["authenticated"] is False
        assert client.get("/api/chat/history").status_code == 401
        user = client.get("/api/auth/me", headers=principal(object_id=object_id)).json()["user"]
        assert user["user_id"] == f"entra:{TENANT}:{object_id}"
        assert user["role"] == "user"
        assert client.post("/api/search", headers=principal(object_id=object_id), json={"query": "benefits"}).status_code == 200
        assert client.get("/api/auth/me", headers=principal(object_id=object_id)).json()["user"] == user
        assert client.get("/api/chat/history", headers=principal(object_id=object_id)).json()["exchanges"][0]["query"] == "benefits"
        second = principal(tenant=other_tenant, object_id=object_id, email="second@example.test")
        assert client.get("/api/auth/me", headers=second).json()["user"]["user_id"] != user["user_id"]
        assert client.get("/api/chat/history", headers=second).json()["exchanges"] == []
        assert client.get("/api/auth/login", follow_redirects=False).headers["location"] == (
            "/.auth/login/aad?post_login_redirect_uri=/"
        )
        assert client.post("/api/auth/logout").json()["logout_url"].startswith("/.auth/logout")


def test_existing_email_is_not_auto_linked_and_disabled_user_stays_disabled(app_module, monkeypatch, tmp_path):
    monkeypatch.setattr(app_module.app.state, "auth_mode", "app_service")
    with TestClient(app_module.app) as client:
        conflict = principal(object_id="cccccccc-cccc-4ccc-8ccc-cccccccccccc", email="teacher@example.test")
        response = client.get("/api/auth/me", headers=conflict)
        assert response.status_code == 403
        assert "administrator" in response.json()["detail"]
        with sqlite3.connect(tmp_path / "chat.db") as db:
            assert db.execute("SELECT COUNT(*) FROM UserIdentities").fetchone()[0] == 0
        identity = principal(object_id="bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb")
        client.get("/api/auth/me", headers=identity)
        with sqlite3.connect(tmp_path / "chat.db") as db:
            db.execute("UPDATE Users SET IsActive = 0 WHERE UserIdentifier = ?", (f"entra:{TENANT}:bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb",))
        assert client.get("/api/auth/me", headers=identity).status_code == 403
        assert client.get("/api/chat/history", headers=identity).status_code == 403


def test_missing_email_invalid_claims_and_forged_headers_in_entra_mode(app_module, monkeypatch):
    with TestClient(app_module.app) as client:
        assert client.get("/api/auth/me", headers=principal()).json()["authenticated"] is False
        monkeypatch.setattr(app_module.app.state, "auth_mode", "app_service")
        assert client.get("/api/auth/me", headers={"X-MS-CLIENT-PRINCIPAL": "invalid"}).status_code == 401
        assert client.get("/api/auth/me", headers=principal(provider="google")).status_code == 401
        assert client.get("/api/auth/me", headers=principal(email=None)).status_code == 403
        for oid in ("bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb", "cccccccc-cccc-4ccc-8ccc-cccccccccccc"):
            user = client.get("/api/auth/me", headers=principal(object_id=oid, email=None)).json()["user"]
            assert user["email"] is None


def test_concurrent_first_requests_create_one_account(app_module, monkeypatch, tmp_path):
    monkeypatch.setattr(app_module.app.state, "auth_mode", "app_service")
    from backend.app.users import provision_app_service_user
    identity = {"tenant_id": TENANT, "object_id": "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb", "email": "new@example.test", "name": "New User"}
    with ThreadPoolExecutor(max_workers=4) as executor:
        users = list(executor.map(lambda _: provision_app_service_user(identity), range(4)))
    assert len({user["user_id"] for user in users}) == 1
    with sqlite3.connect(tmp_path / "chat.db") as db:
        assert db.execute("SELECT COUNT(*) FROM UserIdentities").fetchone()[0] == 1


@pytest.mark.parametrize("odbc_error", [False, True])
@pytest.mark.parametrize("active", [False, True])
def test_duplicate_user_recovers_only_the_matching_identity(app_module, monkeypatch, tmp_path, odbc_error, active):
    from backend.app import users

    monkeypatch.setattr(app_module.app.state, "auth_mode", "app_service")
    object_id = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb"
    user_id = f"entra:{TENANT}:{object_id}"
    with sqlite3.connect(tmp_path / "chat.db") as db:
        users.prepare_local_users(db)
        db.execute(
            "INSERT INTO Users (UserIdentifier, DisplayName, Role, IsActive) VALUES (?, ?, ?, ?)",
            (user_id, "Existing", "administrator", int(active)),
        )
        db.execute(
            "INSERT INTO UserIdentities (TenantID, ObjectID, UserIdentifier) VALUES (?, ?, ?)",
            (TENANT, object_id, user_id),
        )

    identity_globals = app_module.provision_app_service_user.__globals__
    original_get_connection = identity_globals["get_connection"]
    missed_first_lookup = False

    class Cursor:
        def __init__(self, cursor):
            self.cursor = cursor
            self.miss = False

        def execute(self, sql, params=()):
            nonlocal missed_first_lookup
            if odbc_error and "INSERT INTO Users" in sql:
                pyodbc = pytest.importorskip("pyodbc")
                raise pyodbc.IntegrityError("23000", "duplicate key (2627)")
            self.cursor.execute(sql, params)
            self.miss = "FROM UserIdentities i" in sql and not missed_first_lookup
            if self.miss:
                missed_first_lookup = True
            return self

        def fetchone(self):
            return None if self.miss else self.cursor.fetchone()

    class Connection:
        def __init__(self, connection):
            self.connection = connection

        def cursor(self):
            return Cursor(self.connection.cursor())

        def __getattr__(self, name):
            return getattr(self.connection, name)

    @contextmanager
    def stale_first_read():
        with original_get_connection() as connection:
            yield Connection(connection)

    monkeypatch.setitem(identity_globals, "get_connection", stale_first_read)
    with TestClient(app_module.app) as client:
        response = client.get("/api/auth/me", headers=principal(object_id=object_id, email=None))
        assert missed_first_lookup
        assert response.status_code == (200 if active else 403)
        if active:
            assert response.json()["user"]["user_id"] == user_id
            assert response.json()["user"]["role"] == "administrator"
        else:
            assert "disabled" in response.json()["detail"]


@pytest.mark.parametrize("other_link", [False, True])
def test_orphaned_canonical_profile_requires_manual_review(app_module, monkeypatch, tmp_path, other_link):
    from backend.app import users

    monkeypatch.setattr(app_module.app.state, "auth_mode", "app_service")
    object_id = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb"
    user_id = f"entra:{TENANT}:{object_id}"
    with sqlite3.connect(tmp_path / "chat.db") as db:
        users.prepare_local_users(db)
        db.execute("INSERT INTO Users (UserIdentifier, DisplayName) VALUES (?, ?)", (user_id, "Existing"))
        if other_link:
            db.execute(
                "INSERT INTO UserIdentities (TenantID, ObjectID, UserIdentifier) VALUES (?, ?, ?)",
                (TENANT, "cccccccc-cccc-4ccc-8ccc-cccccccccccc", user_id),
            )
    with TestClient(app_module.app) as client:
        response = client.get("/api/auth/me", headers=principal(object_id=object_id, email=None))
        assert response.status_code == 403
        assert "administrator" in response.json()["detail"]
    with sqlite3.connect(tmp_path / "chat.db") as db:
        assert db.execute("SELECT COUNT(*) FROM UserIdentities").fetchone()[0] == int(other_link)


def test_cli_manual_link_preserves_history(app_module, monkeypatch):
    monkeypatch.setattr(app_module.app.state, "auth_mode", "app_service")
    app_module.save_exchange("demo-teacher", "old question", "Staff", False, [])
    result = subprocess.run(
        [sys.executable, "-m", "backend.app.manage_users", "link-app-service",
         "--identifier", "demo-teacher", "--tenant-id", TENANT, "--object-id", TEACHER],
        capture_output=True, text=True,
    )
    assert result.returncode == 0, result.stderr
    with TestClient(app_module.app) as client:
        assert client.get("/api/auth/me", headers=principal(email="teacher@example.test")).json()["user"]["user_id"] == "demo-teacher"
        assert client.get("/api/chat/history", headers=principal()).json()["exchanges"][0]["query"] == "old question"


def test_local_migration_preserves_users_history_and_nullable_email(monkeypatch, tmp_path):
    database = tmp_path / "legacy.db"
    monkeypatch.setenv("MPS_LOCAL_DB", str(database))
    monkeypatch.delenv("USE_AZURE_SQL", raising=False)
    monkeypatch.delenv("AZURE_SQL_SERVER", raising=False)
    with sqlite3.connect(database) as db:
        db.executescript("""
            CREATE TABLE Users (
                UserID INTEGER PRIMARY KEY AUTOINCREMENT,
                UserIdentifier TEXT NOT NULL UNIQUE,
                EntraObjectID TEXT UNIQUE,
                DisplayName TEXT NOT NULL,
                Email TEXT NOT NULL UNIQUE,
                Role TEXT NOT NULL DEFAULT 'user',
                School TEXT,
                IsActive INTEGER NOT NULL DEFAULT 1,
                LastLoginDate TEXT
            );
            INSERT INTO Users (UserIdentifier, DisplayName, Email)
            VALUES ('existing', 'Existing', 'existing@example.test');
            CREATE TABLE ChatHistory (
                ChatID INTEGER PRIMARY KEY, UserIdentifier TEXT NOT NULL, Question TEXT NOT NULL
            );
            INSERT INTO ChatHistory VALUES (1, 'existing', 'previous question');
        """)
    command = [sys.executable, "-m", "backend.app.manage_users", "migrate-local"]
    for _ in range(2):
        result = subprocess.run(command, capture_output=True, text=True)
        assert result.returncode == 0, result.stderr
    with sqlite3.connect(database) as db:
        assert db.execute("SELECT Email FROM Users WHERE UserIdentifier = 'existing'").fetchone()[0] == "existing@example.test"
        assert db.execute("SELECT Question FROM ChatHistory").fetchone()[0] == "previous question"
        db.execute("INSERT INTO Users (UserIdentifier, DisplayName, Email) VALUES ('new', 'New', NULL)")


def test_app_service_mode_requires_platform_authentication(monkeypatch):
    monkeypatch.setenv("AUTH_MODE", "app_service")
    monkeypatch.delenv("WEBSITE_AUTH_ENABLED", raising=False)
    monkeypatch.delenv("WEBSITE_SITE_NAME", raising=False)
    script = (
        "import sys, types; s=types.ModuleType('search'); "
        "s.search_resources=lambda *a, **k: []; s.check_query_safety=lambda q: (True, None); "
        "sys.modules['search']=s; import backend.app.main"
    )
    result = subprocess.run([sys.executable, "-c", script], capture_output=True, text=True)
    assert result.returncode != 0
    assert "App Service authentication must be enabled" in result.stderr


def test_app_service_user_can_load_tree_and_submit_feedback(app_module, monkeypatch, tmp_path):
    from backend.app import admin

    monkeypatch.setattr(app_module.app.state, "auth_mode", "app_service")
    monkeypatch.setattr(app_module, "load_resources", lambda: [])
    monkeypatch.setattr(admin, "DB_PATH", tmp_path / "feedback.db")
    app_module.load_information_tree_data.cache_clear()
    headers = principal(object_id="bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb")
    try:
        with TestClient(app_module.app) as client:
            assert client.get("/api/information-tree", headers=headers).status_code == 200
            response = client.post(
                "/api/feedback", headers=headers,
                json={"resource_id": "SEARCH-NO-MATCH", "rating": 5, "query": "example"},
            )
            assert response.status_code == 201
            with sqlite3.connect(tmp_path / "feedback.db") as db:
                assert db.execute("SELECT user_identifier FROM feedback").fetchone()[0] == (
                    f"entra:{TENANT}:bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb"
                )
    finally:
        app_module.load_information_tree_data.cache_clear()
