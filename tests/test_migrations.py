import sqlite3
import tempfile
import unittest
from pathlib import Path

from backend.app.migrations import MIGRATIONS
from backend.app.storage import SQLiteStore


class MigrationTests(unittest.TestCase):
    def test_new_database_records_all_schema_versions(self):
        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory) / "new.sqlite3"
            store = SQLiteStore(database)
            self.assertEqual(store.schema_version(), MIGRATIONS[-1][0])
            connection = sqlite3.connect(database)
            try:
                versions = connection.execute("SELECT version FROM schema_migrations ORDER BY version").fetchall()
            finally:
                connection.close()
            self.assertEqual([row[0] for row in versions], [1, 2, 3, 4, 5])

    def test_legacy_schema_is_upgraded_once_without_losing_rows(self):
        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory) / "legacy.sqlite3"
            connection = sqlite3.connect(database)
            try:
                connection.executescript(
                    """
                    CREATE TABLE users (id TEXT PRIMARY KEY, created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
                    INSERT INTO users VALUES ('legacy-user', '2026-01-01', '2026-01-01');
                    CREATE TABLE trips (
                        id TEXT PRIMARY KEY, user_id TEXT NOT NULL, title TEXT NOT NULL, city TEXT NOT NULL,
                        start_date TEXT NOT NULL, end_date TEXT NOT NULL, trip_json TEXT NOT NULL,
                        itinerary_json TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL
                    );
                    CREATE TABLE trip_shares (
                        token TEXT PRIMARY KEY, trip_id TEXT NOT NULL, user_id TEXT NOT NULL, title TEXT NOT NULL,
                        itinerary_json TEXT NOT NULL, source_updated_at TEXT NOT NULL, created_at TEXT NOT NULL
                    );
                    """
                )
            finally:
                connection.close()
            store = SQLiteStore(database)
            self.assertEqual(store.schema_version(), 5)
            connection = sqlite3.connect(database)
            try:
                user = connection.execute("SELECT id, email, password_hash FROM users").fetchone()
                share_columns = {row[1] for row in connection.execute("PRAGMA table_info(trip_shares)")}
            finally:
                connection.close()
            self.assertEqual(user, ("legacy-user", None, ""))
            self.assertTrue({"token_version", "expires_at"}.issubset(share_columns))
            self.assertEqual(SQLiteStore(database).schema_version(), 5)


if __name__ == "__main__":
    unittest.main()
