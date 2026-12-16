import sqlite3

import pytest

from backend.app import database


@pytest.fixture
def azure_settings(monkeypatch):
    monkeypatch.setattr(database, 'PYODBC_AVAILABLE', True)
    monkeypatch.setenv('AZURE_SQL_SERVER', 'example.database.windows.net')
    monkeypatch.setenv('AZURE_SQL_DATABASE', 'test')
    monkeypatch.setenv('AZURE_CLIENT_ID', 'identity-client-id')
    monkeypatch.delenv('AZURE_SQL_USERNAME', raising=False)
    monkeypatch.delenv('AZURE_SQL_PASSWORD', raising=False)


def test_missing_identity_dependency_is_explicit(azure_settings, monkeypatch):
    monkeypatch.setattr(database, 'AZURE_IDENTITY_AVAILABLE', False)
    with pytest.raises(ImportError, match='azure-identity is required'):
        database._get_azure_connection()


def test_managed_identity_failure_is_not_replaced_by_missing_credentials(azure_settings, monkeypatch):
    monkeypatch.setattr(database, 'AZURE_IDENTITY_AVAILABLE', True)

    def fail(*args):
        raise OSError('managed identity unavailable')

    monkeypatch.setattr(database, '_get_azure_connection_managed_identity', fail)
    with pytest.raises(OSError, match='managed identity unavailable'):
        database._get_azure_connection()


def test_sql_auth_fallback_is_preserved(azure_settings, monkeypatch):
    monkeypatch.setattr(database, 'AZURE_IDENTITY_AVAILABLE', False)
    monkeypatch.setenv('AZURE_SQL_USERNAME', 'sql-user')
    monkeypatch.setenv('AZURE_SQL_PASSWORD', 'test-password')
    connection = sqlite3.connect(':memory:')
    monkeypatch.setattr(database, '_get_azure_connection_sql_auth', lambda *args: connection)
    try:
        assert database._get_azure_connection() is connection
    finally:
        connection.close()


def test_managed_identity_error_falls_back_when_sql_auth_is_configured(azure_settings, monkeypatch):
    monkeypatch.setattr(database, 'AZURE_IDENTITY_AVAILABLE', True)
    monkeypatch.setenv('AZURE_SQL_USERNAME', 'sql-user')
    monkeypatch.setenv('AZURE_SQL_PASSWORD', 'test-password')
    connection = sqlite3.connect(':memory:')

    def fail(*args):
        raise OSError('managed identity unavailable')

    monkeypatch.setattr(database, '_get_azure_connection_managed_identity', fail)
    monkeypatch.setattr(database, '_get_azure_connection_sql_auth', lambda *args: connection)
    try:
        assert database._get_azure_connection() is connection
    finally:
        connection.close()
