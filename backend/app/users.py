from contextlib import closing
import re
import sqlite3
from uuid import UUID

from .database import get_connection, get_db_mode

try:
    import pyodbc
except ImportError:
    INTEGRITY_ERRORS = (sqlite3.IntegrityError,)
else:
    INTEGRITY_ERRORS = (sqlite3.IntegrityError, pyodbc.IntegrityError)


def canonical_object_id(value: str) -> str:
    return str(UUID(value))


def prepare_local_users(connection):
    if get_db_mode() == "local":
        connection.execute("""
            CREATE TABLE IF NOT EXISTS Users (
                UserID INTEGER PRIMARY KEY AUTOINCREMENT,
                UserIdentifier TEXT NOT NULL UNIQUE,
                EntraObjectID TEXT UNIQUE,
                DisplayName TEXT NOT NULL,
                Email TEXT UNIQUE,
                Role TEXT NOT NULL DEFAULT 'user',
                School TEXT,
                IsActive INTEGER NOT NULL DEFAULT 1,
                LastLoginDate TEXT
            )
        """)
        columns = {row[1] for row in connection.execute("PRAGMA table_info(Users)")}
        if "EntraObjectID" not in columns:
            raise RuntimeError("The local Users table needs an EntraObjectID column and unique index.")
        connection.execute("""
            CREATE TABLE IF NOT EXISTS UserIdentities (
                TenantID TEXT NOT NULL,
                ObjectID TEXT NOT NULL,
                UserIdentifier TEXT NOT NULL UNIQUE REFERENCES Users(UserIdentifier),
                PRIMARY KEY (TenantID, ObjectID)
            )
        """)


class IdentityConflict(Exception):
    pass


def _profile(row):
    return {
        "user_id": row[0],
        "display_name": row[1],
        "email": row[2],
        "role": row[3],
        "school": row[4],
    }


def _is_unique_violation(error):
    if isinstance(error, sqlite3.IntegrityError):
        return getattr(error, "sqlite_errorcode", None) in (
            sqlite3.SQLITE_CONSTRAINT_UNIQUE, sqlite3.SQLITE_CONSTRAINT_PRIMARYKEY,
        )
    return bool(error.args) and error.args[0] == "23000" and bool(re.search(r"\((2601|2627)\)", str(error)))


def provision_app_service_user(identity):
    tenant, object_id = identity["tenant_id"], identity["object_id"]
    with get_connection() as connection, closing(connection):
        prepare_local_users(connection)
        cursor = connection.cursor()
        local = get_db_mode() == "local"
        if local:
            connection.commit()
            cursor.execute("BEGIN IMMEDIATE")
        lock = "" if local else " WITH (UPDLOCK, HOLDLOCK)"
        row = cursor.execute(
            f"""SELECT u.UserIdentifier, u.DisplayName, u.Email, u.Role, u.School, u.IsActive
                FROM UserIdentities i{lock} JOIN Users u ON u.UserIdentifier = i.UserIdentifier
                WHERE i.TenantID = ? AND i.ObjectID = ?""",
            (tenant, object_id),
        ).fetchone()
        if row:
            if not row[5]:
                raise IdentityConflict("This account is disabled. Contact an administrator.")
            user = _profile(row)
        else:
            email = identity["email"]
            if cursor.execute(
                f"SELECT UserIdentifier FROM Users{lock} WHERE EntraObjectID = ?",
                (object_id,),
            ).fetchone():
                raise IdentityConflict("An existing profile needs administrator review before sign-in.")
            if email and cursor.execute(
                f"SELECT UserIdentifier FROM Users{lock} WHERE LOWER(Email) = LOWER(?)",
                (email,),
            ).fetchone():
                raise IdentityConflict("An existing profile needs administrator review before sign-in.")
            user_id = f"entra:{tenant}:{object_id}"
            try:
                cursor.execute(
                    """INSERT INTO Users (UserIdentifier, DisplayName, Email, Role)
                       VALUES (?, ?, ?, ?)""",
                    (user_id, identity["name"], email, "user"),
                )
            except INTEGRITY_ERRORS as error:
                if not _is_unique_violation(error):
                    raise
                connection.rollback()
                row = cursor.execute(
                    f"""SELECT u.UserIdentifier, u.DisplayName, u.Email, u.Role, u.School, u.IsActive
                        FROM UserIdentities i{lock} JOIN Users u ON u.UserIdentifier = i.UserIdentifier
                        WHERE i.TenantID = ? AND i.ObjectID = ?""",
                    (tenant, object_id),
                ).fetchone()
                if row:
                    if not row[5]:
                        raise IdentityConflict("This account is disabled. Contact an administrator.") from error
                    user = _profile(row)
                elif cursor.execute(
                    f"SELECT UserIdentifier FROM Users{lock} WHERE UserIdentifier = ?", (user_id,)
                ).fetchone():
                    raise IdentityConflict("An existing profile needs administrator review before sign-in.") from error
                else:
                    raise
            else:
                cursor.execute(
                    "INSERT INTO UserIdentities (TenantID, ObjectID, UserIdentifier) VALUES (?, ?, ?)",
                    (tenant, object_id, user_id),
                )
                user = {"user_id": user_id, "display_name": identity["name"], "email": email, "role": "user", "school": None}
        cursor.execute(
            "UPDATE Users SET LastLoginDate = CURRENT_TIMESTAMP WHERE UserIdentifier = ?",
            (user["user_id"],),
        )
        connection.commit()
        return user


def find_active_user(object_id):
    with get_connection() as connection, closing(connection):
        prepare_local_users(connection)
        row = connection.cursor().execute(
            """SELECT UserIdentifier, DisplayName, Email, Role, School, EntraObjectID
               FROM Users WHERE EntraObjectID = ? AND IsActive = 1""",
            (object_id,),
        ).fetchone()
        if row is None:
            return None
        return {
            "user_id": row[0],
            "display_name": row[1],
            "email": row[2],
            "role": row[3],
            "school": row[4],
            "entra_object_id": row[5],
        }


def update_last_login(object_id):
    with get_connection() as connection, closing(connection):
        prepare_local_users(connection)
        cursor = connection.cursor()
        cursor.execute(
            "UPDATE Users SET LastLoginDate = CURRENT_TIMESTAMP WHERE EntraObjectID = ? AND IsActive = 1",
            (object_id,),
        )
        connection.commit()
        return cursor.rowcount == 1
