import json
from contextlib import closing
from datetime import datetime, timezone
from uuid import uuid4

from .database import get_connection, get_db_mode


def _prepare_local_table(connection):
    if get_db_mode() == "local":
        connection.execute("BEGIN IMMEDIATE")
        connection.execute("""
            CREATE TABLE IF NOT EXISTS ChatHistory (
                ChatID INTEGER PRIMARY KEY AUTOINCREMENT,
                UserIdentifier TEXT NOT NULL,
                Question TEXT NOT NULL,
                Topic TEXT,
                Blocked INTEGER NOT NULL,
                Results TEXT NOT NULL,
                CreatedAt TEXT NOT NULL,
                ConversationID TEXT,
                OriginalQuestion TEXT,
                BlockReason TEXT
            )
        """)
        connection.execute("""
            CREATE INDEX IF NOT EXISTS idx_chat_history_user
            ON ChatHistory (UserIdentifier, ChatID)
        """)
        columns = {row[1] for row in connection.execute("PRAGMA table_info(ChatHistory)")}
        if "ConversationID" not in columns:
            connection.execute("ALTER TABLE ChatHistory ADD COLUMN ConversationID TEXT")
        if "OriginalQuestion" not in columns:
            connection.execute("ALTER TABLE ChatHistory ADD COLUMN OriginalQuestion TEXT")
        if "BlockReason" not in columns:
            connection.execute("ALTER TABLE ChatHistory ADD COLUMN BlockReason TEXT")
        connection.execute("""
            CREATE TABLE IF NOT EXISTS Bookmarks (
                UserIdentifier TEXT NOT NULL,
                ResourceID TEXT NOT NULL,
                CreatedAt TEXT NOT NULL,
                PRIMARY KEY (UserIdentifier, ResourceID)
            )
        """)
        connection.commit()


class ConversationNotFound(Exception):
    pass


def save_exchange(user_id, question, topic, blocked, results, conversation_id=None,
                  original_question=None, block_reason=None):
    created_at = datetime.now(timezone.utc).isoformat()
    with get_connection() as connection, closing(connection):
        _prepare_local_table(connection)
        if conversation_id:
            predicate = "ConversationID IS NULL" if conversation_id == "legacy" else "ConversationID = ?"
            params = (user_id,) if conversation_id == "legacy" else (user_id, conversation_id)
            if not connection.cursor().execute(
                f"SELECT ChatID FROM ChatHistory WHERE UserIdentifier = ? AND {predicate}", params
            ).fetchone():
                raise ConversationNotFound()
        else:
            conversation_id = str(uuid4())
        connection.cursor().execute(
            """INSERT INTO ChatHistory
               (UserIdentifier, Question, Topic, Blocked, Results, CreatedAt, ConversationID,
                OriginalQuestion, BlockReason)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (user_id, question, topic, int(blocked), json.dumps(results), created_at,
             None if conversation_id == "legacy" else conversation_id,
             original_question, block_reason),
        )
        connection.commit()
    return created_at, conversation_id


def get_history(user_id, conversation_id=None):
    with get_connection() as connection, closing(connection):
        _prepare_local_table(connection)
        where = "UserIdentifier = ?"
        params = (user_id,)
        if conversation_id == "legacy":
            where += " AND ConversationID IS NULL"
        elif conversation_id is not None:
            where += " AND ConversationID = ?"
            params += (conversation_id,)
        rows = connection.cursor().execute(
            f"""SELECT Question, Topic, Blocked, Results, CreatedAt
                FROM ChatHistory WHERE {where} ORDER BY ChatID""",
            params,
        ).fetchall()
        if conversation_id is not None and not rows:
            raise ConversationNotFound()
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


def list_conversations(user_id):
    with get_connection() as connection, closing(connection):
        _prepare_local_table(connection)
        rows = connection.cursor().execute(
            """SELECT ConversationID, Question, CreatedAt FROM ChatHistory
               WHERE UserIdentifier = ? ORDER BY ChatID DESC""", (user_id,)
        ).fetchall()
        conversations = {}
        for conversation_id, question, created_at in rows:
            key = conversation_id or "legacy"
            if key not in conversations:
                conversations[key] = {"id": key, "title": question, "updated_at": created_at}
            conversations[key]["title"] = question
        return list(conversations.values())


def list_flagged_messages():
        with get_connection() as connection, closing(connection):
            _prepare_local_table(connection)
            user_identifier = "u.UserIdentifier"
            if get_db_mode() == "azure":
                user_identifier += " COLLATE Latin1_General_100_BIN2"
            rows = connection.cursor().execute(
                f"""SELECT h.ChatID, h.UserIdentifier, u.DisplayName, u.Email, h.CreatedAt,
                           h.OriginalQuestion, h.BlockReason, h.Topic, h.ConversationID
                    FROM ChatHistory h LEFT JOIN Users u ON h.UserIdentifier = {user_identifier}
                    WHERE h.Blocked = 1 ORDER BY h.ChatID DESC"""
            ).fetchall()
            return [
                dict(zip(("chat_id", "user_identifier", "display_name", "email", "created_at",
                          "original_question", "block_reason", "topic", "conversation_id"), row))
                for row in rows
            ]


def list_bookmarks(user_id):
    with get_connection() as connection, closing(connection):
        _prepare_local_table(connection)
        return [row[0] for row in connection.cursor().execute(
            "SELECT ResourceID FROM Bookmarks WHERE UserIdentifier = ? ORDER BY CreatedAt DESC",
            (user_id,),
        ).fetchall()]


def add_bookmark(user_id, resource_id):
    with get_connection() as connection, closing(connection):
        _prepare_local_table(connection)
        created_at = datetime.now(timezone.utc).isoformat()
        if get_db_mode() == "local":
            sql = "INSERT OR IGNORE INTO Bookmarks (UserIdentifier, ResourceID, CreatedAt) VALUES (?, ?, ?)"
            params = (user_id, resource_id, created_at)
        else:
            sql = """INSERT INTO Bookmarks (UserIdentifier, ResourceID, CreatedAt)
                     SELECT ?, ?, ? WHERE NOT EXISTS (
                         SELECT 1 FROM Bookmarks WITH (UPDLOCK, HOLDLOCK)
                         WHERE UserIdentifier = ? AND ResourceID = ?)"""
            params = (user_id, resource_id, created_at, user_id, resource_id)
        connection.cursor().execute(sql, params)
        connection.commit()


def remove_bookmark(user_id, resource_id):
    with get_connection() as connection, closing(connection):
        _prepare_local_table(connection)
        connection.cursor().execute(
            "DELETE FROM Bookmarks WHERE UserIdentifier = ? AND ResourceID = ?", (user_id, resource_id)
        )
        connection.commit()
