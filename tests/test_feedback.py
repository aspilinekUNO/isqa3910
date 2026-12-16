"""Tests for the rating system and admin dashboard.

Run from the project root:  python -m pytest tests/test_feedback.py -q
Uses a temporary database and test credentials; does not load the search model.
"""
import os
import re
import tempfile
import sqlite3
from contextlib import contextmanager
from pathlib import Path

import pytest
os.environ['MPS_FEEDBACK_DB'] = str(Path(tempfile.mkdtemp()) / 'feedback_test.sqlite3')
os.environ['MPS_ADMIN_USERNAME'] = 'testadmin'
os.environ['MPS_ADMIN_PASSWORD'] = 'test-password-123'

from fastapi import FastAPI, HTTPException, Request  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from starlette.middleware.sessions import SessionMiddleware  # noqa: E402

from backend.app import admin  # noqa: E402
from mps_data import load_resources
from backend.app.main import load_information_tree_data

app = FastAPI()
app.add_middleware(SessionMiddleware, secret_key='test-admin-session-secret')
app.include_router(admin.router)


@app.get('/test-login-administrator')
def login_administrator(request: Request):
    request.session['user'] = {'role': 'administrator', 'user_id': 'test-admin'}
    return {'authenticated': True}


@app.get('/test-login-teacher')
def login_teacher(request: Request):
    request.session['user'] = {'role': 'teacher', 'user_id': 'test-teacher'}
    return {'authenticated': True}


client = TestClient(app)
assert client.get('/test-login-administrator').status_code == 200
AUTH = ('testadmin', 'test-password-123')
ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(autouse=True)
def test_authentication(monkeypatch):
    def require_test_user(request):
        user = request.session.get('user')
        if user is None:
            raise HTTPException(status_code=401, detail='Authentication required.')
        return user

    monkeypatch.setattr(admin, 'require_session_user', require_test_user)


def post(**body):
    return client.post('/api/feedback', json={'rating': 4, 'comment': '', **body})


def test_every_information_tree_link_can_be_rated():
    def collect_ids(node):
        ids = {
            resource["id"]
            for resource in node.get("resources", [])
        }

        for child in node.get("children", {}).values():
            ids.update(collect_ids(child))

        return ids

    tree = load_information_tree_data()
    tree_ids = collect_ids(tree)

    catalog_ids = {
        resource["resource_id"]
        for resource in admin.catalog()
    }

    assert tree_ids
    assert tree_ids.issubset(catalog_ids)

    for resource_id in sorted(tree_ids)[:5]:
        response = post(
            resource_id=resource_id,
            access_method="tree"
        )

        assert response.status_code == 201


def test_every_search_resource_can_be_rated():
    resources = load_resources()

    assert resources

    catalog_ids = {
        resource["resource_id"]
        for resource in admin.catalog()
    }

    assert all(
        resource["resource_id"] in catalog_ids
        for resource in resources
    )

    for resource in resources[:5]:
        response = post(
            resource_id=resource["resource_id"],
            access_method="search",
            query="test question"
        )

        assert response.status_code == 201


def test_search_with_no_match_can_be_rated():
    assert post(resource_id='SEARCH-NO-MATCH', access_method='search', query='where is the parking map').status_code == 201
    assert post(resource_id='SEARCH-NO-MATCH', access_method='search', query='').status_code == 400


def test_invalid_input_is_rejected():
    assert post(resource_id='NOT-A-REAL-ID').status_code == 400
    assert client.post('/api/feedback', json={'resource_id': 'TECH-001', 'rating': 6}).status_code == 422
    assert client.post('/api/feedback', json={'resource_id': 'TECH-001', 'rating': 0}).status_code == 422
    assert client.post('/api/feedback', json={'resource_id': 'TECH-001'}).status_code == 422
    assert post(resource_id='TECH-001', access_method='email').status_code == 422
    assert post(resource_id='TECH-001', comment='x' * 1501).status_code == 422


def test_admin_requires_credentials():
    for path in ('/api/admin', '/api/admin/feedback', '/api/admin/resources', '/api/admin/health'):
        assert client.get(path).status_code == 401
        assert client.get(path, auth=('testadmin', 'wrong')).status_code == 401
        assert client.get(path, auth=AUTH).status_code == 200


def test_admin_requires_administrator_role():
    anonymous_client = TestClient(app)
    for path in ('/api/admin', '/api/admin/feedback', '/api/admin/resources', '/api/admin/health'):
        assert anonymous_client.get(path, auth=AUTH).status_code == 403

    anonymous_client.get('/test-login-teacher')
    for path in ('/api/admin', '/api/admin/feedback', '/api/admin/resources', '/api/admin/health'):
        assert anonymous_client.get(path, auth=AUTH).status_code == 403


def test_admin_dashboard_shows_all_feedback_types():
    resource_id = load_resources()[0]["resource_id"]

    assert post(
        resource_id=resource_id,
        access_method="tree",
        rating=2,
        comment="hard to find"
    ).status_code == 201

    assert post(
        resource_id=resource_id,
        access_method="search",
        query="test question"
    ).status_code == 201

    assert post(
        resource_id="SEARCH-NO-MATCH",
        access_method="search",
        query="where is the parking map"
    ).status_code == 201

    data = client.get(
        "/api/admin/feedback",
        auth=AUTH
    ).json()

    assert data["by_access"]["tree"] > 0
    assert data["by_access"]["search"] > 0

    assert any(
        r["query"] == "where is the parking map"
        for r in data["unanswered"]
    )

    assert any(
        r["comment"] == "hard to find"
        for r in data["feedback"]
    )

    resource = next(
        r for r in data["summary"]
        if r["resource_id"] == resource_id
    )

    assert resource["tree_count"] >= 1


def test_health_reports_ok():
    data = client.get('/api/admin/health', auth=AUTH).json()
    assert data['status'] == 'ok', data


def test_unconfigured_admin_fails_closed_with_clear_message(monkeypatch):
    monkeypatch.delenv('MPS_ADMIN_PASSWORD')
    response = client.get('/api/admin/feedback', auth=AUTH)
    assert response.status_code == 503
    assert 'MPS_ADMIN_PASSWORD' in response.json()['detail']


def test_topic_is_saved_and_reported():
    resource_id = load_resources()[0]["resource_id"]
    assert post(resource_id=resource_id, access_method='search', query='benefits', topic='Staff').status_code == 201
    assert post(resource_id=resource_id, access_method='search', query='benefits', topic='General').status_code == 201
    assert post(resource_id='SEARCH-NO-MATCH', access_method='search', query='bus pass', topic='Families', rating=1).status_code == 201
    assert post(resource_id=resource_id, topic='Not a topic').status_code == 400
    data = client.get('/api/admin/feedback', auth=AUTH).json()
    staff = next(r for r in data['by_topic'] if r['topic'] == 'Staff')
    general = next(r for r in data['by_topic'] if r['topic'] == 'General')
    families = next(r for r in data['by_topic'] if r['topic'] == 'Families')
    assert staff['count'] >= 1 and general['count'] >= 1 and families['no_match_count'] >= 1
    assert any(r['query'] == 'bus pass' and r['topic'] == 'Families' for r in data['unanswered'])


def test_every_topic_in_the_page_is_known():
    from topics import TOPICS
    html = (ROOT / 'frontend' / 'index.html').read_text(encoding='utf-8')
    from html import unescape
    page_topics = [
        unescape(topic)
        for topic in re.findall(
            r'<button[^>]*data-topic="([^"]+)"',
            html
        )
    ]
    assert sorted(page_topics) == sorted(TOPICS)


def test_private_questions_are_never_stored():
    assert post(resource_id='SEARCH-NO-MATCH', access_method='search', query='cheerleading team pictures').status_code == 201
    data = client.get('/api/admin/feedback', auth=AUTH).json()
    assert not any('cheerleading' in r['query'] for r in data['feedback'])
    assert any(r['query'] == '[withheld for privacy]' for r in data['feedback'])

def test_feedback_requires_authentication():
    anonymous_client = TestClient(app)

    response = anonymous_client.post(
        "/api/feedback",
        json={
            "resource_id": load_resources()[0]["resource_id"],
            "rating": 4,
            "access_method": "tree"
        }
    )

    assert response.status_code == 401


def test_legacy_feedback_is_preserved_and_marked_unattributed(monkeypatch, tmp_path):
    path = tmp_path / 'old-feedback.db'
    with sqlite3.connect(path) as db:
        db.execute('''CREATE TABLE feedback (
            id INTEGER PRIMARY KEY, resource_id TEXT NOT NULL, resource_name TEXT NOT NULL,
            rating INTEGER NOT NULL, comment TEXT NOT NULL, access_method TEXT NOT NULL,
            submitted_at TEXT NOT NULL, query TEXT NOT NULL, topic TEXT NOT NULL
        )''')
        db.execute("""INSERT INTO feedback VALUES
            (1, 'old', 'Old resource', 3, '', 'tree', '2026-01-01', '', '')""")
    monkeypatch.setattr(admin, 'DB_PATH', path)
    with admin.db_connection() as db:
        assert db.execute('SELECT user_identifier FROM feedback WHERE id = 1').fetchone()[0] is None
    assert post(resource_id=load_resources()[0]['resource_id']).status_code == 201
    records = client.get('/api/admin/feedback', auth=AUTH).json()['feedback']
    assert records[0]['user_identifier'] == 'test-admin'
    assert records[1]['user_identifier'] is None


def test_azure_feedback_uses_configured_connection_and_reports(monkeypatch, tmp_path):
    path = tmp_path / 'azure-simulation.db'
    with sqlite3.connect(path) as db:
        db.execute('''CREATE TABLE feedback (
            id INTEGER PRIMARY KEY, resource_id TEXT NOT NULL, resource_name TEXT NOT NULL,
            rating INTEGER NOT NULL, comment TEXT NOT NULL, access_method TEXT NOT NULL,
            submitted_at TEXT NOT NULL, query TEXT NOT NULL, topic TEXT NOT NULL,
            user_identifier TEXT NOT NULL
        )''')
    executed = []
    commits = []

    class AzureCursor:
        def __init__(self, cursor):
            self.cursor = cursor

        def execute(self, sql, params=()):
            executed.append(sql)
            match = re.match(r'^SELECT TOP (\d+) ', sql)
            if match:
                sql = 'SELECT ' + sql[match.end():] + f' LIMIT {match.group(1)}'
            self.cursor.execute(sql, params)
            return self

        @property
        def description(self):
            return self.cursor.description

        def fetchall(self):
            return self.cursor.fetchall()

        def fetchone(self):
            return self.cursor.fetchone()

    class AzureConnection:
        def __init__(self):
            self.connection = sqlite3.connect(path)

        def cursor(self):
            return AzureCursor(self.connection.cursor())

        def commit(self):
            commits.append(True)
            self.connection.commit()

        def close(self):
            self.connection.close()

    @contextmanager
    def fake_connection():
        yield AzureConnection()

    monkeypatch.setattr(admin, 'get_db_mode', lambda: 'azure')
    monkeypatch.setattr(admin, 'get_connection', fake_connection)
    monkeypatch.setattr(admin, 'DB_PATH', tmp_path / 'must-not-be-used.db')
    resource_id = load_resources()[0]['resource_id']
    assert post(resource_id=resource_id, rating=2, topic='Staff').status_code == 201
    assert post(resource_id=resource_id, rating=5, topic='Staff').status_code == 201
    assert post(resource_id='SEARCH-NO-MATCH', query='test question', rating=4).status_code == 201
    data = client.get('/api/admin/feedback', auth=AUTH).json()
    assert len(data['feedback']) == 3
    assert all(record['user_identifier'] == 'test-admin' for record in data['feedback'])
    assert next(row for row in data['summary'] if row['resource_id'] == resource_id)['average_rating'] == 3.5
    assert data['unanswered'][0]['query'] == 'test question'
    assert next(row for row in data['by_topic'] if row['topic'] == 'Staff')['count'] == 2
    assert client.get('/api/admin/health', auth=AUTH).json()['checks']['feedback_database']['status'] == 'ok'
    assert any(sql.startswith('SELECT TOP 1000 ') for sql in executed)
    assert any(sql.startswith('SELECT TOP 200 ') for sql in executed)
    assert len(commits) == 3
    assert not (tmp_path / 'must-not-be-used.db').exists()


def test_azure_failure_does_not_fall_back_to_sqlite(monkeypatch, tmp_path):
    @contextmanager
    def failed_connection():
        raise sqlite3.OperationalError('database unavailable')
        yield

    monkeypatch.setattr(admin, 'get_db_mode', lambda: 'azure')
    monkeypatch.setattr(admin, 'get_connection', failed_connection)
    monkeypatch.setattr(admin, 'DB_PATH', tmp_path / 'must-not-be-used.db')
    failing_client = TestClient(app, raise_server_exceptions=False)
    failing_client.get('/test-login-teacher')
    response = failing_client.post('/api/feedback', json={
        'resource_id': load_resources()[0]['resource_id'], 'rating': 4,
    })
    assert response.status_code == 500
    assert not (tmp_path / 'must-not-be-used.db').exists()