import sqlite3
import subprocess
import sys
import time

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient

from backend.app.auth.entra import verify_id_token
from test_chat_history import SECRETARY, TEACHER, TENANT, app_module, login


def test_login_requires_linked_active_user_and_valid_flow(app_module, tmp_path):
    with TestClient(app_module.app) as client:
        assert client.post("/api/auth/mock-login", json={"user_identifier": "teacher"}).status_code == 404
        assert client.get("/api/auth/callback", follow_redirects=False).status_code == 400
        client.get("/api/auth/login", follow_redirects=False)
        assert client.get("/api/auth/callback?state=wrong&code=" + TEACHER, follow_redirects=False).status_code == 400
        client.get("/api/auth/login", follow_redirects=False)
        assert client.get("/api/auth/callback?state=expected&code=55555555-5555-4555-8555-555555555555", follow_redirects=False).status_code == 403
        login(client, "teacher")
        user = client.get("/api/auth/me").json()["user"]
        assert user["display_name"] == "Teacher"
        assert user["email"] == "teacher@example.test"
        assert "entra_object_id" not in user
        with sqlite3.connect(tmp_path / "chat.db") as db:
            assert db.execute("SELECT LastLoginDate FROM Users WHERE EntraObjectID = ?", (TEACHER,)).fetchone()[0]
            db.execute("UPDATE Users SET IsActive = 0 WHERE EntraObjectID = ?", (TEACHER,))
        assert client.get("/api/auth/me").json()["authenticated"] is False
        assert client.get("/api/chat/history").status_code == 401


def test_successful_login_redirects_home(app_module):
    with TestClient(app_module.app) as client:
        client.get("/api/auth/login", follow_redirects=False)
        response = client.get(
            "/api/auth/callback",
            params={"state": "expected", "code": TEACHER},
            follow_redirects=False,
        )
        assert response.status_code == 303
        assert response.headers["location"] == "/"


def test_wrong_tenant_is_rejected(app_module, monkeypatch):
    class WrongTenant:
        def initiate_auth_code_flow(self, **kwargs):
            return {"auth_uri": "https://login.example.test/", "state": "expected"}

        def acquire_token_by_auth_code_flow(self, flow, response):
            return {"id_token_claims": {"tid": SECRETARY, "oid": TEACHER}}

    monkeypatch.setattr(app_module.entra, "create_client", lambda config: WrongTenant())
    with TestClient(app_module.app) as client:
        client.get("/api/auth/login", follow_redirects=False)
        assert client.get("/api/auth/callback?state=expected&code=x", follow_redirects=False).status_code == 401
        assert client.get("/api/auth/me").json()["authenticated"] is False


def test_cli_add_and_link_existing_user_preserves_identifier(app_module, tmp_path, monkeypatch):
    db_path = tmp_path / "chat.db"
    with sqlite3.connect(db_path) as db:
        db.execute(
            "INSERT INTO Users (UserIdentifier, DisplayName, Email) VALUES (?, ?, ?)",
            ("existing", "Existing User", "existing@example.test"),
        )
    app_module.save_exchange("existing", "existing chat", "Staff", False, [])
    new_id = "66666666-6666-4666-8666-666666666666"
    command = [sys.executable, "-m", "backend.app.manage_users"]
    linked = subprocess.run(command + ["link", "--identifier", "existing", "--object-id", new_id], capture_output=True, text=True)
    assert linked.returncode == 0, linked.stderr
    with sqlite3.connect(db_path) as db:
        assert db.execute("SELECT UserIdentifier FROM Users WHERE EntraObjectID = ?", (new_id,)).fetchone()[0] == "existing"
    with TestClient(app_module.app) as client:
        client.get("/api/auth/login", follow_redirects=False)
        assert client.get("/api/auth/callback", params={"state": "expected", "code": new_id}, follow_redirects=False).status_code == 303
        assert client.get("/api/chat/history").json()["exchanges"][0]["query"] == "existing chat"
    again = subprocess.run(command + ["link", "--identifier", "existing", "--object-id", TEACHER], capture_output=True, text=True)
    assert again.returncode != 0
    added = subprocess.run(
        command + ["add", "--identifier", "new", "--object-id", "77777777-7777-4777-8777-777777777777",
                   "--name", "New User", "--email", "new@example.test"],
        capture_output=True, text=True,
    )
    assert added.returncode == 0, added.stderr


def test_signature_issuer_audience_expiry_and_nonce_claims(monkeypatch):
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    class Keys:
        def get_signing_key_from_jwt(self, token):
            return type("Key", (), {"key": private_key.public_key()})()
    monkeypatch.setattr("backend.app.auth.entra.signing_keys", lambda tenant: Keys())
    config = {"ENTRA_TENANT_ID": TENANT, "ENTRA_CLIENT_ID": "client-id"}
    now = int(time.time())
    claims = {
        "iss": f"https://login.microsoftonline.com/{TENANT}/v2.0",
        "aud": "client-id", "sub": "subject", "tid": TENANT, "oid": TEACHER,
        "exp": now + 300, "iat": now, "nonce": "nonce",
    }

    def result(data, key=private_key):
        return {"id_token": jwt.encode(data, key, algorithm="RS256"), "id_token_claims": data}

    assert verify_id_token(result(claims), config) == claims
    for changed in (
        {**claims, "aud": "wrong"},
        {**claims, "iss": "https://invalid.example"},
        {**claims, "exp": now - 300},
        {key: value for key, value in claims.items() if key != "nonce"},
    ):
        with pytest.raises(jwt.InvalidTokenError):
            verify_id_token(result(changed), config)
    other_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    with pytest.raises(jwt.InvalidSignatureError):
        verify_id_token(result(claims, other_key), config)
    with pytest.raises(jwt.InvalidTokenError):
        verify_id_token({**result(claims), "id_token_claims": {**claims, "nonce": "different"}}, config)
