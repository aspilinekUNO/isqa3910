"""Feedback persistence and administrator-only maintenance APIs."""
import os
import secrets
import sqlite3
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import HTMLResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from pydantic import BaseModel, Field

from topics import TOPICS
from mps_data import load_resources, get_resource
from .auth.current_user import require_session_user
from .chat_history import list_flagged_messages
from .database import get_connection, get_db_mode

try:
    import pyodbc
except ImportError:
    DATABASE_ERRORS = (sqlite3.Error, OSError, ValueError, ImportError)
else:
    DATABASE_ERRORS = (sqlite3.Error, pyodbc.Error, OSError, ValueError, ImportError)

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


@contextmanager
def db_connection():
    if get_db_mode() == 'azure':
        with get_connection() as conn, closing(conn):
            yield conn
        return

    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=10)
    try:
        conn.execute('BEGIN IMMEDIATE')
        conn.execute('''CREATE TABLE IF NOT EXISTS feedback (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            resource_id TEXT NOT NULL,
            resource_name TEXT NOT NULL,
            rating INTEGER NOT NULL CHECK(rating BETWEEN 1 AND 5),
            comment TEXT NOT NULL DEFAULT '',
            access_method TEXT NOT NULL,
            submitted_at TEXT NOT NULL,
            query TEXT NOT NULL DEFAULT '',
            topic TEXT NOT NULL DEFAULT '',
            user_identifier TEXT
        )''')
        columns = {row[1] for row in conn.execute('PRAGMA table_info(feedback)')}
        if 'query' not in columns:
            conn.execute("ALTER TABLE feedback ADD COLUMN query TEXT NOT NULL DEFAULT ''")
        if 'topic' not in columns:
            conn.execute("ALTER TABLE feedback ADD COLUMN topic TEXT NOT NULL DEFAULT ''")
        if 'user_identifier' not in columns:
            conn.execute('ALTER TABLE feedback ADD COLUMN user_identifier TEXT')
        conn.commit()
        yield conn
    finally:
        conn.close()


def _query_rows(cursor, sql, params=()):
    cursor.execute(sql, params)
    columns = [column[0] for column in cursor.description]
    return [dict(zip(columns, row)) for row in cursor.fetchall()]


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
        session_user = require_session_user(request)
    except HTTPException as error:
        if error.status_code != 401:
            raise
        session_user = None
    if not session_user or session_user.get('role') != 'administrator':
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                            detail='Administrator role required')
    return True


def catalog():
    """Return resources available for retrieval and feedback."""
    return load_resources()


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
def submit_feedback(payload: FeedbackSubmission, request: Request):
    user = require_session_user(request)
    if payload.resource_id == NO_MATCH_ID:
        if payload.access_method != 'search' or not payload.query.strip():
            raise HTTPException(400, 'No-match feedback requires the search question')
        resource_name = NO_MATCH_NAME
    else:
        resource = get_resource(payload.resource_id)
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
        conn.cursor().execute('''INSERT INTO feedback
            (resource_id, resource_name, rating, comment, access_method, submitted_at, query, topic, user_identifier)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)''',
            (payload.resource_id, resource_name, payload.rating, payload.comment.strip(),
             payload.access_method, datetime.now(timezone.utc).isoformat(timespec='seconds'), query, topic,
             user['user_id']))
        conn.commit()
    return {'message': 'Feedback received'}


@router.get('/admin/feedback', dependencies=[Depends(require_admin)])
def admin_feedback():
    with db_connection() as conn:
        cursor = conn.cursor()
        azure = get_db_mode() == 'azure'
        top_records = 'TOP 1000 ' if azure else ''
        limit_records = '' if azure else ' LIMIT 1000'
        top_unanswered = 'TOP 200 ' if azure else ''
        limit_unanswered = '' if azure else ' LIMIT 200'
        records = _query_rows(cursor, f'SELECT {top_records}* FROM feedback ORDER BY id DESC{limit_records}')
        summary = _query_rows(cursor, '''SELECT resource_id, resource_name,
            COUNT(*) AS count, ROUND(AVG(CAST(rating AS FLOAT)),2) AS average_rating,
            SUM(CASE WHEN access_method = 'search' THEN 1 ELSE 0 END) AS search_count,
            SUM(CASE WHEN access_method = 'tree' THEN 1 ELSE 0 END) AS tree_count
            FROM feedback GROUP BY resource_id, resource_name ORDER BY average_rating ASC, count DESC''')
        by_access = {r['access_method']: r['count'] for r in _query_rows(cursor,
            'SELECT access_method, COUNT(*) AS count FROM feedback GROUP BY access_method')}
        unanswered = _query_rows(cursor, f'''SELECT {top_unanswered}MIN(query) AS query, topic, COUNT(*) AS count,
            ROUND(AVG(CAST(rating AS FLOAT)),2) AS average_rating, MAX(submitted_at) AS last_seen
            FROM feedback WHERE resource_id = ? GROUP BY lower(query), topic
            ORDER BY count DESC, last_seen DESC{limit_unanswered}''', (NO_MATCH_ID,))
        by_topic = _query_rows(cursor, '''SELECT
            CASE WHEN topic = '' THEN '(not recorded)' ELSE topic END AS topic,
            COUNT(*) AS count, ROUND(AVG(CAST(rating AS FLOAT)),2) AS average_rating,
            SUM(CASE WHEN resource_id = ? THEN 1 ELSE 0 END) AS no_match_count,
            SUM(CASE WHEN rating <= 2 THEN 1 ELSE 0 END) AS low_count
            FROM feedback GROUP BY CASE WHEN topic = '' THEN '(not recorded)' ELSE topic END
            ORDER BY count DESC''', (NO_MATCH_ID,))
    return {'feedback': records, 'summary': summary, 'by_access': by_access,
            'unanswered': unanswered, 'by_topic': by_topic}


@router.get('/admin/resources', dependencies=[Depends(require_admin)])
def admin_resources():
    return {'resources': catalog()}


@router.get('/admin/flagged-messages', dependencies=[Depends(require_admin)])
def admin_flagged_messages():
    return {'messages': list_flagged_messages()}


@router.get('/admin/health', dependencies=[Depends(require_admin)])
def admin_health():
    checks = {}
    for filename in (
        'tree/information_catalog.jsonl',
        'tree/information_tree.json',
        'tree/information_tree_summary.json',
        'data/schools.csv'
    ):
        path = ROOT / filename
        checks[filename] = {'exists': path.is_file(), 'bytes': path.stat().st_size if path.is_file() else None}
    try:
        with db_connection() as conn:
            total = conn.cursor().execute('SELECT COUNT(*) FROM feedback').fetchone()[0]
        checks['feedback_database'] = {'status': 'ok', 'detail': f'{total} records'}
    except DATABASE_ERRORS as error:
        checks['feedback_database'] = {'status': 'error', 'detail': str(error)}
    try:
        resources = catalog()
        checks['rating_catalog'] = {
            'status': 'ok',
            'detail': f'{len(resources):,} available resources'
        }
    except (OSError, ValueError) as error:
        checks['rating_catalog'] = {'status': 'error', 'detail': str(error)}
    healthy = all(c.get('exists', c.get('status') == 'ok') for c in checks.values())
    return {'status': 'ok' if healthy else 'degraded', 'checks': checks,
            'note': 'File availability and database checks only; not a search quality test.'}


@router.get('/admin', response_class=HTMLResponse, dependencies=[Depends(require_admin)], include_in_schema=False)
def admin_page():
    return (ROOT / 'frontend' / 'admin.html').read_text(encoding='utf-8')
