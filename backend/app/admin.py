"""Feedback persistence and administrator-only maintenance APIs."""
import json
import os
import secrets
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import HTMLResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from pydantic import BaseModel, Field

from topics import TOPICS

ROOT = Path(__file__).resolve().parents[2]

# Load admin credentials and other settings from a local .env file if present.
# .env is ignored by Git; on Azure, set the same names under Configuration > Application settings.
def _load_env_file(path: Path) -> None:
    """Read KEY=VALUE lines from .env without needing python-dotenv.
    Values already set in the real environment win."""
    if not path.is_file():
        return
    raw = path.read_bytes()
    for encoding in ('utf-8-sig', 'utf-16'):  # handles files saved by Notepad or PowerShell
        try:
            text = raw.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    else:
        return
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith('#') or '=' not in line:
            continue
        key, value = line.split('=', 1)
        key = key.strip().removeprefix('export ').strip()
        value = value.strip().strip('"').strip("'")
        if key:
            os.environ.setdefault(key, value)


_load_env_file(ROOT / '.env')


def _default_db_path() -> Path:
    # Azure App Service replaces the app folder on every GitHub deployment, but /home persists.
    if os.getenv('WEBSITE_SITE_NAME'):
        return Path('/home/data/feedback.sqlite3')
    return ROOT / 'runtime' / 'feedback.sqlite3'


DB_PATH = Path(os.getenv('MPS_FEEDBACK_DB') or _default_db_path())

# Pseudo-resource used when a search returns nothing, so staff can still leave feedback
# and administrators can see which questions the tool could not answer.
NO_MATCH_ID = 'SEARCH-NO-MATCH'
NO_MATCH_NAME = 'No matching resource found (search)'

security = HTTPBasic(auto_error=False)
router = APIRouter(prefix='/api')


def db_connection():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute('''CREATE TABLE IF NOT EXISTS feedback (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        resource_id TEXT NOT NULL,
        resource_name TEXT NOT NULL,
        rating INTEGER NOT NULL CHECK(rating BETWEEN 1 AND 5),
        comment TEXT NOT NULL DEFAULT '',
        access_method TEXT NOT NULL,
        submitted_at TEXT NOT NULL,
        query TEXT NOT NULL DEFAULT '',
        topic TEXT NOT NULL DEFAULT ''
    )''')
    # Upgrade databases created before the query column existed.
    columns = {row['name'] for row in conn.execute('PRAGMA table_info(feedback)')}
    if 'query' not in columns:
        conn.execute("ALTER TABLE feedback ADD COLUMN query TEXT NOT NULL DEFAULT ''")
    if 'topic' not in columns:
        conn.execute("ALTER TABLE feedback ADD COLUMN topic TEXT NOT NULL DEFAULT ''")
    return conn


def require_admin(request: Request, credentials: HTTPBasicCredentials = Depends(security)):
    username = os.getenv('MPS_ADMIN_USERNAME', '')
    password = os.getenv('MPS_ADMIN_PASSWORD', '')
    if not (username and password):
        # Fail closed, but tell the operator why instead of an endless login prompt.
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                            detail='Admin dashboard is not configured: set MPS_ADMIN_USERNAME and '
                                   'MPS_ADMIN_PASSWORD in .env (local) or Azure Application settings.')
    valid = bool(credentials and
                 secrets.compare_digest(credentials.username.encode(), username.encode()) and
                 secrets.compare_digest(credentials.password.encode(), password.encode()))
    if not valid:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED,
                            detail='Administrator credentials required',
                            headers={'WWW-Authenticate': 'Basic realm="MPS Administration"'})
    try:
        session_user = request.session.get('user')
    except AssertionError:
        session_user = None
    if not session_user or session_user.get('role') != 'administrator':
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                            detail='Administrator role required')
    return True


def catalog():
    """Every resource staff can rate: search results plus Information Tree destinations."""
    search_resources = json.loads((ROOT / 'mps_resources.json').read_text(encoding='utf-8'))

    seen = {r.get('resource_id') for r in search_resources}
    direct_resources = []
    for filename in ('resource_catalog.json', 'resource_catalog_candidate.json'):
        catalog_path = ROOT / filename
        if not catalog_path.is_file():
            continue
        catalog_data = json.loads(catalog_path.read_text(encoding='utf-8'))
        for item in catalog_data.get('resources', []):
            if not item.get('id') or not item.get('url') or item['id'] in seen:
                continue
            seen.add(item['id'])
            direct_resources.append({
                'resource_id': item['id'],
                'resource_name': item.get('title', item['id']),
                'category': 'Information Tree',
                'source_url': item['url'],
            })
    return search_resources + direct_resources


PRIVACY_PLACEHOLDER = '[withheld for privacy]'


def _query_is_safe(query: str) -> bool:
    # Imported here so this module loads without the search model; in the running
    # app search.py is already loaded by main.py, so this costs nothing.
    from search import check_query_safety
    allowed, _reason = check_query_safety(query)
    return allowed


class FeedbackSubmission(BaseModel):
    resource_id: str = Field(min_length=1, max_length=120)
    rating: int = Field(ge=1, le=5)
    comment: str = Field(default='', max_length=1500)
    access_method: Literal['search', 'tree'] = 'search'
    query: str = Field(default='', max_length=500)
    topic: str = Field(default='', max_length=60)


@router.post('/feedback', status_code=201)
def submit_feedback(payload: FeedbackSubmission):
    if payload.resource_id == NO_MATCH_ID:
        if payload.access_method != 'search' or not payload.query.strip():
            raise HTTPException(400, 'No-match feedback requires the search question')
        resource_name = NO_MATCH_NAME
    else:
        resource = next((r for r in catalog() if r.get('resource_id') == payload.resource_id), None)
        if resource is None:
            raise HTTPException(400, 'Unknown resource ID')
        resource_name = resource.get('resource_name', payload.resource_id)
    query = payload.query.strip() if payload.access_method == 'search' else ''
    if query and not _query_is_safe(query):
        # Never store a question the search safety check would block (student images / private info).
        query = PRIVACY_PLACEHOLDER
    topic = payload.topic.strip()
    if topic and topic not in TOPICS:
        raise HTTPException(400, 'Unknown topic')
    with db_connection() as conn:
        conn.execute('''INSERT INTO feedback
            (resource_id, resource_name, rating, comment, access_method, submitted_at, query, topic)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)''',
            (payload.resource_id, resource_name, payload.rating, payload.comment.strip(),
             payload.access_method, datetime.now(timezone.utc).isoformat(timespec='seconds'), query, topic))
    return {'message': 'Feedback received'}


@router.get('/admin/feedback', dependencies=[Depends(require_admin)])
def admin_feedback():
    with db_connection() as conn:
        records = [dict(r) for r in conn.execute('SELECT * FROM feedback ORDER BY id DESC LIMIT 1000')]
        summary = [dict(r) for r in conn.execute('''SELECT resource_id, resource_name,
            COUNT(*) AS count, ROUND(AVG(rating),2) AS average_rating,
            SUM(CASE WHEN access_method = 'search' THEN 1 ELSE 0 END) AS search_count,
            SUM(CASE WHEN access_method = 'tree' THEN 1 ELSE 0 END) AS tree_count
            FROM feedback GROUP BY resource_id ORDER BY average_rating ASC, count DESC''')]
        by_access = {r['access_method']: r['count'] for r in conn.execute(
            'SELECT access_method, COUNT(*) AS count FROM feedback GROUP BY access_method')}
        unanswered = [dict(r) for r in conn.execute('''SELECT query, topic, COUNT(*) AS count,
            ROUND(AVG(rating),2) AS average_rating, MAX(submitted_at) AS last_seen
            FROM feedback WHERE resource_id = ? GROUP BY lower(query), topic
            ORDER BY count DESC, last_seen DESC LIMIT 200''', (NO_MATCH_ID,))]
        by_topic = [dict(r) for r in conn.execute('''SELECT
            CASE WHEN topic = '' THEN '(not recorded)' ELSE topic END AS topic,
            COUNT(*) AS count, ROUND(AVG(rating),2) AS average_rating,
            SUM(CASE WHEN resource_id = ? THEN 1 ELSE 0 END) AS no_match_count,
            SUM(CASE WHEN rating <= 2 THEN 1 ELSE 0 END) AS low_count
            FROM feedback GROUP BY 1 ORDER BY count DESC''', (NO_MATCH_ID,))]
    return {'feedback': records, 'summary': summary, 'by_access': by_access,
            'unanswered': unanswered, 'by_topic': by_topic}


@router.get('/admin/resources', dependencies=[Depends(require_admin)])
def admin_resources():
    return {'resources': catalog()}


@router.get('/admin/health', dependencies=[Depends(require_admin)])
def admin_health():
    checks = {}
    for filename in ('resource_catalog.json', 'information_tree.json', 'mps_resources.json', 'data/schools.csv'):
        path = ROOT / filename
        checks[filename] = {'exists': path.is_file(), 'bytes': path.stat().st_size if path.is_file() else None}
    try:
        with db_connection() as conn:
            total = conn.execute('SELECT COUNT(*) FROM feedback').fetchone()[0]
        checks['feedback_database'] = {'status': 'ok', 'detail': f'{total} records'}
    except sqlite3.Error as error:
        checks['feedback_database'] = {'status': 'error', 'detail': str(error)}
    try:
        catalog()
        checks['rating_catalog'] = {'status': 'ok', 'detail': 'resource files parse correctly'}
    except (OSError, ValueError) as error:
        checks['rating_catalog'] = {'status': 'error', 'detail': str(error)}
    healthy = all(c.get('exists', c.get('status') == 'ok') for c in checks.values())
    return {'status': 'ok' if healthy else 'degraded', 'checks': checks,
            'note': 'File availability and database checks only; not a search quality test.'}


@router.get('/admin', response_class=HTMLResponse, dependencies=[Depends(require_admin)], include_in_schema=False)
def admin_page():
    return (ROOT / 'frontend' / 'admin.html').read_text(encoding='utf-8')
