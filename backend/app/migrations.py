"""Append-only SQLite schema migrations.

SQLite remains the right default for a local deployment.  This small,
dependency-free runner records each DDL change, rather than hiding upgrades in
application startup code.  Never edit an applied migration; append a new one.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Callable


Migration = tuple[int, str, Callable[[sqlite3.Connection], None]]


def _column_exists(connection: sqlite3.Connection, table: str, column: str) -> bool:
    return any(row["name"] == column for row in connection.execute(f"PRAGMA table_info({table})"))


def _initial_schema(connection: sqlite3.Connection) -> None:
    """The pre-account local schema, retained for upgrade compatibility."""
    connection.executescript(
        """
        CREATE TABLE IF NOT EXISTS users (
            id TEXT PRIMARY KEY,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS user_preferences (
            user_id TEXT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
            default_city TEXT NOT NULL DEFAULT '',
            interests_json TEXT NOT NULL DEFAULT '[]',
            walking_preference TEXT NOT NULL DEFAULT 'standard',
            updated_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS trips (
            id TEXT PRIMARY KEY,
            user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            title TEXT NOT NULL,
            city TEXT NOT NULL,
            start_date TEXT NOT NULL,
            end_date TEXT NOT NULL,
            trip_json TEXT NOT NULL,
            itinerary_json TEXT NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS chat_messages (
            id TEXT PRIMARY KEY,
            trip_id TEXT NOT NULL REFERENCES trips(id) ON DELETE CASCADE,
            user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            role TEXT NOT NULL CHECK (role IN ('user', 'assistant')),
            content TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_trips_user_updated ON trips(user_id, updated_at DESC);
        CREATE INDEX IF NOT EXISTS idx_chat_messages_trip_created ON chat_messages(user_id, trip_id, created_at);
        CREATE TABLE IF NOT EXISTS trip_shares (
            token TEXT PRIMARY KEY,
            trip_id TEXT NOT NULL REFERENCES trips(id) ON DELETE CASCADE,
            user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            title TEXT NOT NULL,
            itinerary_json TEXT NOT NULL,
            source_updated_at TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_trip_shares_trip_user_created
        ON trip_shares(trip_id, user_id, created_at DESC);
        """
    )


def _add_accounts_and_sessions(connection: sqlite3.Connection) -> None:
    if not _column_exists(connection, "users", "email"):
        connection.execute("ALTER TABLE users ADD COLUMN email TEXT")
    if not _column_exists(connection, "users", "password_salt"):
        connection.execute("ALTER TABLE users ADD COLUMN password_salt TEXT NOT NULL DEFAULT ''")
    if not _column_exists(connection, "users", "password_hash"):
        connection.execute("ALTER TABLE users ADD COLUMN password_hash TEXT NOT NULL DEFAULT ''")
    connection.executescript(
        """
        CREATE UNIQUE INDEX IF NOT EXISTS idx_users_email_unique ON users(email) WHERE email IS NOT NULL;
        CREATE TABLE IF NOT EXISTS auth_sessions (
            token_hash TEXT PRIMARY KEY,
            user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            expires_at TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_auth_sessions_user_expiry ON auth_sessions(user_id, expires_at);
        """
    )


def _add_versioned_shares(connection: sqlite3.Connection) -> None:
    if not _column_exists(connection, "trip_shares", "token_version"):
        connection.execute("ALTER TABLE trip_shares ADD COLUMN token_version INTEGER NOT NULL DEFAULT 1")
    if not _column_exists(connection, "trip_shares", "expires_at"):
        connection.execute("ALTER TABLE trip_shares ADD COLUMN expires_at TEXT NOT NULL DEFAULT ''")


def _add_place_feedback(connection: sqlite3.Connection) -> None:
    connection.executescript(
        """
        CREATE TABLE IF NOT EXISTS place_feedback (
            user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            city TEXT NOT NULL,
            place_id TEXT NOT NULL,
            place_name TEXT NOT NULL,
            feedback TEXT NOT NULL CHECK (feedback IN ('keep', 'dislike', 'expensive', 'far')),
            updated_at TEXT NOT NULL,
            PRIMARY KEY (user_id, city, place_id)
        );
        CREATE INDEX IF NOT EXISTS idx_place_feedback_user_city
        ON place_feedback(user_id, city, updated_at DESC);
        """
    )


def _add_idempotency_records(connection: sqlite3.Connection) -> None:
    connection.executescript(
        """
        CREATE TABLE IF NOT EXISTS idempotency_records (
            user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            scope TEXT NOT NULL,
            key TEXT NOT NULL,
            response_json TEXT NOT NULL,
            created_at TEXT NOT NULL,
            expires_at TEXT NOT NULL,
            PRIMARY KEY (user_id, scope, key)
        );
        CREATE INDEX IF NOT EXISTS idx_idempotency_records_expiry ON idempotency_records(expires_at);
        """
    )


MIGRATIONS: tuple[Migration, ...] = (
    (1, "initial_local_trips", _initial_schema),
    (2, "accounts_and_sessions", _add_accounts_and_sessions),
    (3, "versioned_expiring_shares", _add_versioned_shares),
    (4, "place_feedback", _add_place_feedback),
    (5, "idempotency_records", _add_idempotency_records),
)


def migrate(connection: sqlite3.Connection) -> int:
    """Apply every pending migration exactly once and return the latest version."""
    connection.execute(
        """CREATE TABLE IF NOT EXISTS schema_migrations (
            version INTEGER PRIMARY KEY,
            name TEXT NOT NULL,
            applied_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )"""
    )
    applied = {row["version"] for row in connection.execute("SELECT version FROM schema_migrations")}
    for version, name, upgrade in MIGRATIONS:
        if version not in applied:
            upgrade(connection)
            connection.execute("INSERT INTO schema_migrations(version, name) VALUES (?, ?)", (version, name))
    connection.execute("PRAGMA optimize")
    return MIGRATIONS[-1][0]


def current_version(connection: sqlite3.Connection) -> int:
    row = connection.execute("SELECT COALESCE(MAX(version), 0) AS version FROM schema_migrations").fetchone()
    return int(row["version"] if row is not None else 0)
