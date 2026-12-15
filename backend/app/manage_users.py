"""Provision or explicitly link a user to an Entra account."""
import argparse
import re
from contextlib import closing

from .database import get_connection, get_db_mode
from .users import canonical_object_id, prepare_local_users


def migrate_local_email(connection):
    columns = connection.execute("PRAGMA table_info(Users)").fetchall()
    email = next((column for column in columns if column[1].lower() == "email"), None)
    if not email:
        raise RuntimeError("The local Users table has no Email column.")
    if not email[3]:
        return
    table_sql = connection.execute(
        "SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'Users'"
    ).fetchone()[0]
    changed, count = re.subn(r"\bEmail\s+TEXT\s+NOT\s+NULL\b", "Email TEXT", table_sql, count=1, flags=re.I)
    changed, table_count = re.subn(
        r'^CREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?(?:"Users"|\[Users\]|`Users`|Users)(?=\s*\()',
        'CREATE TABLE "__users_migrating"', changed, count=1, flags=re.I,
    )
    if count != 1 or table_count != 1:
        raise RuntimeError("Unsupported local Users schema; migrate Email to nullable manually.")
    objects = connection.execute(
        "SELECT sql FROM sqlite_master WHERE tbl_name = 'Users' AND type IN ('index', 'trigger') AND sql IS NOT NULL"
    ).fetchall()
    if connection.execute("PRAGMA foreign_keys").fetchone()[0]:
        raise RuntimeError("Disable SQLite foreign keys before the local migration.")
    if connection.execute(
        "SELECT 1 FROM sqlite_master WHERE name = '__users_migrating'"
    ).fetchone():
        raise RuntimeError("A local users migration table already exists; inspect it before proceeding.")
    connection.execute("BEGIN IMMEDIATE")
    connection.execute(changed)
    connection.execute('INSERT INTO "__users_migrating" SELECT * FROM Users')
    connection.execute("DROP TABLE Users")
    connection.execute('ALTER TABLE "__users_migrating" RENAME TO Users')
    for (sql,) in objects:
        connection.execute(sql)
    if connection.execute("PRAGMA foreign_key_check").fetchone():
        raise RuntimeError("Foreign key validation failed; local migration was rolled back.")
    connection.commit()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("migrate-local", help="Add Entra links to an existing local Users table")
    add = commands.add_parser("add", help="Add a pre-approved user")
    add.add_argument("--identifier", required=True)
    add.add_argument("--object-id", required=True, type=canonical_object_id)
    add.add_argument("--name", required=True)
    add.add_argument("--email", required=True)
    add.add_argument("--role", default="user")
    add.add_argument("--school")
    link = commands.add_parser("link", help="Link an existing user without changing their history")
    link.add_argument("--identifier", required=True)
    link.add_argument("--object-id", required=True, type=canonical_object_id)
    app_link = commands.add_parser("link-app-service", help="Link an existing profile to an App Service identity")
    app_link.add_argument("--identifier", required=True)
    app_link.add_argument("--tenant-id", required=True, type=canonical_object_id)
    app_link.add_argument("--object-id", required=True, type=canonical_object_id)
    args = parser.parse_args()

    with get_connection() as connection, closing(connection):
        if args.command == "migrate-local":
            if get_db_mode() != "local":
                raise SystemExit("Use migrate_entra_users.sql for Azure SQL.")
            exists = connection.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'Users'"
            ).fetchone()
            if exists:
                columns = {row[1] for row in connection.execute("PRAGMA table_info(Users)")}
                if "EntraObjectID" not in columns:
                    connection.execute("ALTER TABLE Users ADD COLUMN EntraObjectID TEXT")
                connection.execute(
                    "CREATE UNIQUE INDEX IF NOT EXISTS ux_users_entra_object_id ON Users (EntraObjectID)"
                )
                connection.commit()
                migrate_local_email(connection)
                prepare_local_users(connection)
            else:
                prepare_local_users(connection)
            connection.commit()
            print("Local user schema ready.")
            return
        prepare_local_users(connection)
        cursor = connection.cursor()
        if args.command == "add":
            cursor.execute(
                """INSERT INTO Users (UserIdentifier, EntraObjectID, DisplayName, Email, Role, School)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (args.identifier, args.object_id, args.name, args.email, args.role, args.school),
            )
        elif args.command == "link":
            cursor.execute(
                """UPDATE Users SET EntraObjectID = ?
                   WHERE UserIdentifier = ? AND EntraObjectID IS NULL""",
                (args.object_id, args.identifier),
            )
            if cursor.rowcount != 1:
                raise SystemExit("User not found or already linked; no changes made.")
        else:
            if not cursor.execute(
                "SELECT UserIdentifier FROM Users WHERE UserIdentifier = ?", (args.identifier,)
            ).fetchone():
                raise SystemExit("User not found; no changes made.")
            cursor.execute(
                "INSERT INTO UserIdentities (TenantID, ObjectID, UserIdentifier) VALUES (?, ?, ?)",
                (args.tenant_id, args.object_id, args.identifier),
            )
        connection.commit()
    print("User provisioned.")


if __name__ == "__main__":
    main()
