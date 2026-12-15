import json
from contextlib import closing
from datetime import datetime, timezone

from .database import get_connection, get_db_mode


def _prepare_local_table(connection):
    if get_db_mode() == "local":
        connection.execute("""
            CREATE TABLE IF NOT EXISTS ChatHistory (
                ChatID INTEGER PRIMARY KEY AUTOINCREMENT,
                UserIdentifier TEXT NOT NULL,
                Question TEXT NOT NULL,
                Topic TEXT,
                Blocked INTEGER NOT NULL,
                Results TEXT NOT NULL,
                CreatedAt TEXT NOT NULL
            )
        """)
        connection.execute("""
            CREATE INDEX IF NOT EXISTS idx_chat_history_user
            ON ChatHistory (UserIdentifier, ChatID)
        """)


def save_exchange(user_id, question, topic, blocked, results):
    created_at = datetime.now(timezone.utc).isoformat()
    with get_connection() as connection, closing(connection):
        _prepare_local_table(connection)
        connection.cursor().execute(
            """INSERT INTO ChatHistory
               (UserIdentifier, Question, Topic, Blocked, Results, CreatedAt)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (user_id, question, topic, int(blocked), json.dumps(results), created_at),
        )
        connection.commit()
    return created_at


def get_history(user_id):
    with get_connection() as connection, closing(connection):
        _prepare_local_table(connection)
        rows = connection.cursor().execute(
            """SELECT Question, Topic, Blocked, Results, CreatedAt
               FROM ChatHistory WHERE UserIdentifier = ? ORDER BY ChatID""",
            (user_id,),
        ).fetchall()
        return [
            {
                "query": row[0],
                "topic": row[1],
                "blocked": bool(row[2]),
                "results": json.loads(row[3]),
                "created_at": row[4],
            }
            for row in rows
        ]
