from __future__ import annotations

import os
import struct
import sqlite3
import logging
from typing import Generator, Union
from contextlib import contextmanager

# Try to import pyodbc for Azure SQL support
try:
    import pyodbc
    PYODBC_AVAILABLE = True
except ImportError:
    PYODBC_AVAILABLE = False

# Try to import Azure identity for managed identity support
try:
    from azure.core.exceptions import AzureError
    from azure.identity import DefaultAzureCredential
    AZURE_IDENTITY_AVAILABLE = True
except ImportError:
    AZURE_IDENTITY_AVAILABLE = False

logger = logging.getLogger(__name__)


def get_db_mode() -> str:
    """
    Determine which database mode to use.
    Priority:
    1. USE_AZURE_SQL environment variable (if set to 'true')
    2. AZURE_SQL_SERVER environment variable (use Azure if configured)
    3. Default to local SQLite
    """
    if os.getenv("USE_AZURE_SQL", "").lower() == "true":
        return "azure"
    if os.getenv("AZURE_SQL_SERVER"):
        return "azure"
    return "local"


@contextmanager
def get_connection() -> Generator[Union[sqlite3.Connection, pyodbc.Connection], None, None]:
    """
    Get a database connection (local SQLite or Azure SQL).
    
    Returns a context manager that can be used with 'with' statement.
    
    Environment Variables:
    - USE_AZURE_SQL: Set to 'true' to force Azure SQL (default: auto-detect)
    - For Local SQLite:
      - MPS_LOCAL_DB: Path to SQLite database (default: runtime/app.db)
    - For Azure SQL:
      - AZURE_SQL_SERVER: Azure SQL server name (required)
      - AZURE_SQL_DATABASE: Database name (required)
      - AZURE_CLIENT_ID: Optional managed identity client ID
      - AZURE_SQL_USERNAME: Optional username for SQL auth fallback
      - AZURE_SQL_PASSWORD: Optional password for SQL auth fallback
    """
    db_mode = get_db_mode()
    
    if db_mode == "azure":
        yield _get_azure_connection()
    else:
        yield _get_local_connection()


def _get_local_connection() -> sqlite3.Connection:
    """Get a local SQLite database connection."""
    db_path = os.getenv("MPS_LOCAL_DB", "runtime/app.db")
    
    # Create directory if it doesn't exist
    db_dir = os.path.dirname(db_path)
    if db_dir and not os.path.exists(db_dir):
        os.makedirs(db_dir, exist_ok=True)
    
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row  # Return rows as dictionaries
    return conn


def _get_azure_connection() -> pyodbc.Connection:
    """Get an Azure SQL Database connection."""
    if not PYODBC_AVAILABLE:
        raise ImportError(
            "pyodbc is required for Azure SQL support. "
            "Install it with: pip install pyodbc"
        )
    
    server = os.getenv("AZURE_SQL_SERVER")
    database = os.getenv("AZURE_SQL_DATABASE")
    
    if not server or not database:
        raise ValueError(
            "AZURE_SQL_SERVER and AZURE_SQL_DATABASE environment variables are required"
        )
    
    username = os.getenv("AZURE_SQL_USERNAME")
    password = os.getenv("AZURE_SQL_PASSWORD")
    if os.getenv("AZURE_CLIENT_ID"):
        if not AZURE_IDENTITY_AVAILABLE:
            if not (username and password):
                raise ImportError("azure-identity is required for managed identity auth")
            logger.warning("azure-identity is unavailable; falling back to SQL authentication")
        elif not (username and password):
            return _get_azure_connection_managed_identity(server, database)
        else:
            try:
                return _get_azure_connection_managed_identity(server, database)
            except (AzureError, pyodbc.Error, OSError) as error:
                logger.warning("Managed identity auth failed; falling back to SQL authentication: %s", error)
    
    if username and password:
        return _get_azure_connection_sql_auth(server, database, username, password)
    
    raise ValueError(
        "Azure SQL authentication failed. Provide either:\n"
        "  1. AZURE_CLIENT_ID (for managed identity), or\n"
        "  2. AZURE_SQL_USERNAME + AZURE_SQL_PASSWORD (for SQL auth)"
    )


def _get_azure_connection_managed_identity(server: str, database: str) -> pyodbc.Connection:
    """
    Connect to Azure SQL using managed identity.
    Requires: azure-identity package and AZURE_CLIENT_ID env var
    """
    if not AZURE_IDENTITY_AVAILABLE:
        raise ImportError("azure-identity is required for managed identity auth")
    
    credential = DefaultAzureCredential(
        managed_identity_client_id=os.getenv("AZURE_CLIENT_ID")
    )
    
    token = credential.get_token(
        "https://database.windows.net/.default"
    ).token

    token_bytes = token.encode("utf-16-le")
    token_struct = struct.pack(
        "<I", len(token_bytes)
    ) + token_bytes

    connection_string = (
        "Driver={ODBC Driver 18 for SQL Server};"
        f"Server=tcp:{server},1433;"
        f"Database={database};"
        "Encrypt=yes;"
        "TrustServerCertificate=no;"
    )

    return pyodbc.connect(
        connection_string,
        attrs_before={1256: token_struct}
    )


def _get_azure_connection_sql_auth(
    server: str, database: str, username: str, password: str
) -> pyodbc.Connection:
    """
    Connect to Azure SQL using SQL Server authentication.
    """
    connection_string = (
        "Driver={ODBC Driver 18 for SQL Server};"
        f"Server=tcp:{server},1433;"
        f"Database={database};"
        f"UID={username};"
        f"PWD={password};"
        "Encrypt=yes;"
        "TrustServerCertificate=no;"
    )
    
    return pyodbc.connect(connection_string)
