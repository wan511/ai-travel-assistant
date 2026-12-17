"""SQLite persistence with explicit local-user ownership boundaries.

The browser supplies an opaque local user id only for development. Every
read, update and delete query includes that id, so records from one local user
cannot be opened or changed through another user's API calls. A production
deployment should replace this resolver with authenticated identity claims.
"""

from __future__ import annotations

import base64
import json
import secrets
import sqlite3
import hashlib
import hmac
from contextlib import contextmanager
from collections.abc import Iterator
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

from .migrations import current_version, migrate
from .schemas import (
    GeneratedItinerary,
    AuthSession,
    ChatMessageInput,
    ItineraryPlanRequest,
    ItineraryPlanResponse,
    PlaceFeedback,
    PlaceFeedbackInput,
    PublicItinerary,
    SavedChatMessage,
    SavedTrip,
    SavedTripDetail,
    SharedTrip,
    TripHistoryItem,
    TripInput,
    TripShare,
    UserPreferences,
    UserPreferencesUpdate,
)


class StorageError(Exception):
    """A storage failure whose message is safe to return from the API."""

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        self.message = message
        super().__init__(message)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


class SQLiteStore:
    """Small repository layer. Connections are short-lived and WAL-enabled."""

    def __init__(
        self,
        database_path: Path,
        *,
        share_token_secret: str = "",
        share_default_hours: int = 24 * 30,
        idempotency_record_hours: int = 24,
        require_share_token_secret: bool = False,
    ) -> None:
        self.database_path = database_path
        self._share_default_hours = share_default_hours
        self._idempotency_record_hours = idempotency_record_hours
        self._require_share_token_secret = require_share_token_secret
        self._share_token_key = share_token_secret.encode("utf-8") if share_token_secret else None
        # Local-only installations should work out of the box. This fallback is
        # deterministic so links survive restarts, but it is never accepted in
        # production where an explicit secret is required before creating v2
        # links. It is not a substitute for a deployment secret.
        if self._share_token_key is None and not require_share_token_secret:
            self._share_token_key = hashlib.sha256(
                f"local-only-share-key:{database_path.resolve()}".encode("utf-8")
            ).digest()
        self._initialize()

    def _connect(self) -> sqlite3.Connection:
        try:
            connection = sqlite3.connect(self.database_path, timeout=5)
        except sqlite3.Error as exc:
            raise StorageError("STORAGE_UNAVAILABLE", "本地数据暂不可用，请稍后重试。") from exc
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA busy_timeout = 5000")
        return connection

    @contextmanager
    def _connection(self) -> Iterator[sqlite3.Connection]:
        connection = self._connect()
        try:
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def _initialize(self) -> None:
        try:
            self.database_path.parent.mkdir(parents=True, exist_ok=True)
            with self._connection() as connection:
                connection.execute("PRAGMA journal_mode = WAL")
                migrate(connection)
        except StorageError:
            raise
        except sqlite3.Error as exc:
            raise StorageError("STORAGE_UNAVAILABLE", "本地数据暂不可用，请稍后重试。") from exc

    def schema_version(self) -> int:
        """Expose the applied version for health checks and migration tests."""
        try:
            with self._connection() as connection:
                return current_version(connection)
        except sqlite3.Error as exc:
            raise StorageError("STORAGE_UNAVAILABLE", "Database schema version is unavailable.") from exc

    def ensure_user(self, user_id: str) -> None:
        now = _now()
        try:
            with self._connection() as connection:
                connection.execute(
                    """
                    INSERT INTO users(id, created_at, updated_at) VALUES (?, ?, ?)
                    ON CONFLICT(id) DO UPDATE SET updated_at = excluded.updated_at
                    """,
                    (user_id, now, now),
                )
        except (StorageError, sqlite3.Error) as exc:
            if isinstance(exc, StorageError):
                raise
            raise StorageError("STORAGE_UNAVAILABLE", "本地数据暂不可用，请稍后重试。") from exc

    @staticmethod
    def _password_hash(password: str, salt: bytes) -> str:
        return hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, 600_000).hex()

    @staticmethod
    def _session_hash(token: str) -> str:
        return hashlib.sha256(token.encode("utf-8")).hexdigest()

    def _share_signature(self, share_id: str) -> str:
        if self._share_token_key is None:
            raise StorageError(
                "SHARE_NOT_CONFIGURED",
                "公开分享尚未完成安全配置，请联系管理员设置服务端环境变量。",
            )
        digest = hmac.new(self._share_token_key, share_id.encode("utf-8"), hashlib.sha256).digest()
        return base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")

    def _share_token(self, share_id: str, *, token_version: int = 2) -> str:
        if token_version == 1:
            return share_id
        return f"{share_id}.{self._share_signature(share_id)}"

    def _share_id_from_token(self, token: str) -> str | None:
        if "." not in token:
            # Version 1 rows remain readable until explicitly revoked. New
            # shares never write their bearer URL to the database.
            return token
        share_id, separator, signature = token.partition(".")
        if not separator or not share_id or not signature:
            return None
        try:
            expected = self._share_signature(share_id)
        except StorageError:
            return None
        return share_id if hmac.compare_digest(signature, expected) else None

    def _share_expiry(self) -> str:
        return (datetime.now(timezone.utc) + timedelta(hours=self._share_default_hours)).isoformat()

    def register_account(self, *, email: str, password: str) -> AuthSession:
        now = _now()
        salt = secrets.token_bytes(16)
        password_hash = self._password_hash(password, salt)
        user_id = uuid4().hex
        try:
            with self._connection() as connection:
                if connection.execute("SELECT id FROM users WHERE email = ?", (email,)).fetchone() is not None:
                    raise StorageError("AUTH_EMAIL_EXISTS", "该邮箱已注册，请直接登录。")
                connection.execute(
                    """INSERT INTO users(id, email, password_salt, password_hash, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?)""",
                    (user_id, email, salt.hex(), password_hash, now, now),
                )
        except StorageError:
            raise
        except sqlite3.Error as exc:
            raise StorageError("STORAGE_UNAVAILABLE", "账号暂时无法创建，请稍后重试。") from exc
        return AuthSession(email=email)

    def create_session(self, *, email: str, password: str, expires_at: str) -> tuple[AuthSession, str]:
        try:
            with self._connection() as connection:
                row = connection.execute(
                    "SELECT id, password_salt, password_hash FROM users WHERE email = ?", (email,)
                ).fetchone()
                if row is None or not row["password_salt"] or not row["password_hash"]:
                    raise StorageError("AUTH_INVALID_CREDENTIALS", "邮箱或密码不正确。")
                expected = self._password_hash(password, bytes.fromhex(row["password_salt"]))
                if not hmac.compare_digest(expected, row["password_hash"]):
                    raise StorageError("AUTH_INVALID_CREDENTIALS", "邮箱或密码不正确。")
                token = secrets.token_urlsafe(32)
                connection.execute(
                    "INSERT INTO auth_sessions(token_hash, user_id, expires_at, created_at) VALUES (?, ?, ?, ?)",
                    (self._session_hash(token), row["id"], expires_at, _now()),
                )
        except StorageError:
            raise
        except (sqlite3.Error, ValueError) as exc:
            raise StorageError("STORAGE_UNAVAILABLE", "登录暂时不可用，请稍后重试。") from exc
        return AuthSession(email=email), token

    def session_user(self, token: str) -> tuple[str, AuthSession] | None:
        try:
            with self._connection() as connection:
                row = connection.execute(
                    """SELECT users.id, users.email, auth_sessions.expires_at FROM auth_sessions
                    JOIN users ON users.id = auth_sessions.user_id WHERE auth_sessions.token_hash = ?""",
                    (self._session_hash(token),),
                ).fetchone()
                if row is None or row["expires_at"] <= _now() or not row["email"]:
                    if row is not None:
                        connection.execute("DELETE FROM auth_sessions WHERE token_hash = ?", (self._session_hash(token),))
                    return None
                return row["id"], AuthSession(email=row["email"])
        except sqlite3.Error as exc:
            raise StorageError("STORAGE_UNAVAILABLE", "登录状态暂时无法读取，请稍后重试。") from exc

    def revoke_session(self, token: str) -> None:
        try:
            with self._connection() as connection:
                connection.execute("DELETE FROM auth_sessions WHERE token_hash = ?", (self._session_hash(token),))
        except sqlite3.Error as exc:
            raise StorageError("STORAGE_UNAVAILABLE", "退出登录失败，请稍后重试。") from exc

    def save_plan(
        self,
        *,
        user_id: str,
        request: ItineraryPlanRequest,
        response: ItineraryPlanResponse,
    ) -> str:
        if request.trip is None or response.itinerary is None:
            raise StorageError("STORAGE_INVALID", "没有可保存的行程数据。")
        self.ensure_user(user_id)
        trip_id = request.trip_id or uuid4().hex
        now = _now()
        trip_data = request.trip.model_dump(mode="json")
        itinerary_data = response.itinerary.model_dump(mode="json")
        title = f"{request.trip.city} · {request.trip.start_date.isoformat()} 至 {request.trip.end_date.isoformat()}"
        walking_preference = "low" if "少走路" in response.assistant_message else "standard"
        try:
            with self._connection() as connection:
                if request.trip_id:
                    cursor = connection.execute(
                        "SELECT id FROM trips WHERE id = ? AND user_id = ?",
                        (trip_id, user_id),
                    )
                    if cursor.fetchone() is None:
                        raise StorageError("TRIP_NOT_FOUND", "未找到这份行程，无法更新。")
                    connection.execute(
                        """
                        UPDATE trips
                        SET title = ?, city = ?, start_date = ?, end_date = ?, trip_json = ?, itinerary_json = ?, updated_at = ?
                        WHERE id = ? AND user_id = ?
                        """,
                        (
                            title, request.trip.city, request.trip.start_date.isoformat(), request.trip.end_date.isoformat(),
                            _json(trip_data), _json(itinerary_data), now, trip_id, user_id,
                        ),
                    )
                else:
                    connection.execute(
                        """
                        INSERT INTO trips(id, user_id, title, city, start_date, end_date, trip_json, itinerary_json, created_at, updated_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            trip_id, user_id, title, request.trip.city, request.trip.start_date.isoformat(),
                            request.trip.end_date.isoformat(), _json(trip_data), _json(itinerary_data), now, now,
                        ),
                    )
                connection.execute(
                    """
                    INSERT INTO chat_messages(id, trip_id, user_id, role, content, created_at)
                    VALUES (?, ?, ?, 'user', ?, ?)
                    """,
                    (uuid4().hex, trip_id, user_id, request.message, now),
                )
                connection.execute(
                    """
                    INSERT INTO chat_messages(id, trip_id, user_id, role, content, created_at)
                    VALUES (?, ?, ?, 'assistant', ?, ?)
                    """,
                    (uuid4().hex, trip_id, user_id, response.assistant_message, now),
                )
                connection.execute(
                    """
                    INSERT INTO user_preferences(user_id, default_city, interests_json, walking_preference, updated_at)
                    VALUES (?, ?, ?, ?, ?)
                    ON CONFLICT(user_id) DO UPDATE SET
                        default_city = excluded.default_city,
                        interests_json = excluded.interests_json,
                        walking_preference = excluded.walking_preference,
                        updated_at = excluded.updated_at
                    """,
                    (user_id, request.trip.city, _json(request.trip.interests), walking_preference, now),
                )
        except StorageError:
            raise
        except (sqlite3.Error, TypeError, ValueError) as exc:
            raise StorageError("STORAGE_UNAVAILABLE", "保存行程失败，请稍后重试。") from exc
        return trip_id

    def save_draft(
        self,
        *,
        user_id: str,
        trip: TripInput,
        itinerary: GeneratedItinerary,
        messages: list[ChatMessageInput],
        trip_id: str | None,
    ) -> str:
        """Persist exactly the draft explicitly selected by the account owner."""
        self.ensure_user(user_id)
        saved_id = trip_id or uuid4().hex
        now = _now()
        title = f"{trip.city} · {trip.start_date.isoformat()} 至 {trip.end_date.isoformat()}"
        try:
            with self._connection() as connection:
                if trip_id:
                    cursor = connection.execute(
                        """UPDATE trips SET title = ?, city = ?, start_date = ?, end_date = ?, trip_json = ?,
                        itinerary_json = ?, updated_at = ? WHERE id = ? AND user_id = ?""",
                        (title, trip.city, trip.start_date.isoformat(), trip.end_date.isoformat(),
                         _json(trip.model_dump(mode="json")), _json(itinerary.model_dump(mode="json")), now, saved_id, user_id),
                    )
                    if cursor.rowcount != 1:
                        raise StorageError("TRIP_NOT_FOUND", "未找到这份行程，无法保存。")
                    connection.execute("DELETE FROM chat_messages WHERE trip_id = ? AND user_id = ?", (saved_id, user_id))
                else:
                    connection.execute(
                        """INSERT INTO trips(id, user_id, title, city, start_date, end_date, trip_json, itinerary_json, created_at, updated_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                        (saved_id, user_id, title, trip.city, trip.start_date.isoformat(), trip.end_date.isoformat(),
                         _json(trip.model_dump(mode="json")), _json(itinerary.model_dump(mode="json")), now, now),
                    )
                for message in messages:
                    connection.execute(
                        """INSERT INTO chat_messages(id, trip_id, user_id, role, content, created_at)
                        VALUES (?, ?, ?, ?, ?, ?)""",
                        (uuid4().hex, saved_id, user_id, message.role, message.content, now),
                    )
                connection.execute(
                    """INSERT INTO user_preferences(user_id, default_city, interests_json, walking_preference, updated_at)
                    VALUES (?, ?, ?, ?, ?)
                    ON CONFLICT(user_id) DO UPDATE SET default_city = excluded.default_city,
                    interests_json = excluded.interests_json, walking_preference = excluded.walking_preference,
                    updated_at = excluded.updated_at""",
                    (user_id, trip.city, _json(trip.interests), "low" if trip.travel_mode == "walking" else "standard", now),
                )
        except StorageError:
            raise
        except (sqlite3.Error, TypeError, ValueError) as exc:
            raise StorageError("STORAGE_UNAVAILABLE", "保存行程失败，请稍后重试。") from exc
        return saved_id

    def list_trips(self, user_id: str) -> list[TripHistoryItem]:
        self.ensure_user(user_id)
        try:
            with self._connection() as connection:
                rows = connection.execute(
                    """
                    SELECT trips.id, trips.title, trips.city, trips.start_date, trips.end_date, trips.updated_at,
                           COUNT(chat_messages.id) AS message_count
                    FROM trips LEFT JOIN chat_messages ON chat_messages.trip_id = trips.id AND chat_messages.user_id = trips.user_id
                    WHERE trips.user_id = ?
                    GROUP BY trips.id
                    ORDER BY trips.updated_at DESC
                    """,
                    (user_id,),
                ).fetchall()
        except (StorageError, sqlite3.Error) as exc:
            if isinstance(exc, StorageError):
                raise
            raise StorageError("STORAGE_UNAVAILABLE", "读取历史行程失败，请稍后重试。") from exc
        return [TripHistoryItem(**dict(row)) for row in rows]

    def get_trip(self, *, user_id: str, trip_id: str) -> SavedTripDetail:
        self.ensure_user(user_id)
        try:
            with self._connection() as connection:
                trip_row = connection.execute(
                    "SELECT * FROM trips WHERE id = ? AND user_id = ?", (trip_id, user_id)
                ).fetchone()
                if trip_row is None:
                    raise StorageError("TRIP_NOT_FOUND", "未找到这份行程。")
                messages = connection.execute(
                    """
                    SELECT id, role, content, created_at FROM chat_messages
                    WHERE trip_id = ? AND user_id = ? ORDER BY created_at ASC, id ASC
                    """,
                    (trip_id, user_id),
                ).fetchall()
        except StorageError:
            raise
        except sqlite3.Error as exc:
            raise StorageError("STORAGE_UNAVAILABLE", "读取行程失败，请稍后重试。") from exc
        try:
            return SavedTripDetail(
                id=trip_row["id"],
                title=trip_row["title"],
                trip=TripInput.model_validate(json.loads(trip_row["trip_json"])),
                itinerary=GeneratedItinerary.model_validate(json.loads(trip_row["itinerary_json"])),
                created_at=trip_row["created_at"],
                updated_at=trip_row["updated_at"],
                messages=[SavedChatMessage.model_validate(dict(row)) for row in messages],
            )
        except (TypeError, ValueError, json.JSONDecodeError) as exc:
            raise StorageError("STORAGE_UNAVAILABLE", "保存的行程数据无法读取，请重新生成行程。") from exc

    def rename_trip(self, *, user_id: str, trip_id: str, title: str) -> TripHistoryItem:
        self.ensure_user(user_id)
        now = _now()
        try:
            with self._connection() as connection:
                cursor = connection.execute(
                    "UPDATE trips SET title = ?, updated_at = ? WHERE id = ? AND user_id = ?",
                    (title, now, trip_id, user_id),
                )
                if cursor.rowcount != 1:
                    raise StorageError("TRIP_NOT_FOUND", "未找到这份行程，无法修改。")
                row = connection.execute(
                    """
                    SELECT trips.id, trips.title, trips.city, trips.start_date, trips.end_date, trips.updated_at,
                           COUNT(chat_messages.id) AS message_count
                    FROM trips LEFT JOIN chat_messages ON chat_messages.trip_id = trips.id AND chat_messages.user_id = trips.user_id
                    WHERE trips.id = ? AND trips.user_id = ? GROUP BY trips.id
                    """,
                    (trip_id, user_id),
                ).fetchone()
        except StorageError:
            raise
        except sqlite3.Error as exc:
            raise StorageError("STORAGE_UNAVAILABLE", "修改行程失败，请稍后重试。") from exc
        if row is None:
            raise StorageError("TRIP_NOT_FOUND", "未找到这份行程，无法修改。")
        return TripHistoryItem(**dict(row))

    def delete_trip(self, *, user_id: str, trip_id: str) -> None:
        self.ensure_user(user_id)
        try:
            with self._connection() as connection:
                cursor = connection.execute("DELETE FROM trips WHERE id = ? AND user_id = ?", (trip_id, user_id))
                if cursor.rowcount != 1:
                    raise StorageError("TRIP_NOT_FOUND", "未找到这份行程，无法删除。")
        except StorageError:
            raise
        except sqlite3.Error as exc:
            raise StorageError("STORAGE_UNAVAILABLE", "删除行程失败，请稍后重试。") from exc

    def create_share(self, *, user_id: str, trip_id: str, idempotency_key: str | None = None) -> TripShare:
        """Copy the saved version atomically; future edits never touch this row."""
        share_id = secrets.token_urlsafe(16)
        token = self._share_token(share_id)
        now = _now()
        expires_at = self._share_expiry()
        try:
            with self._connection() as connection:
                connection.execute("BEGIN IMMEDIATE")
                if idempotency_key:
                    scope = f"trip_share:{trip_id}"
                    now = _now()
                    connection.execute("DELETE FROM idempotency_records WHERE expires_at <= ?", (now,))
                    previous = connection.execute(
                        "SELECT response_json FROM idempotency_records WHERE user_id = ? AND scope = ? AND key = ?",
                        (user_id, scope, idempotency_key),
                    ).fetchone()
                    if previous is not None:
                        return TripShare.model_validate_json(previous["response_json"])
                row = connection.execute(
                    "SELECT title, itinerary_json, updated_at FROM trips WHERE id = ? AND user_id = ?",
                    (trip_id, user_id),
                ).fetchone()
                if row is None:
                    raise StorageError("TRIP_NOT_FOUND", "未找到这份行程。")
                itinerary = GeneratedItinerary.model_validate_json(row["itinerary_json"])
                public = public_itinerary(itinerary)
                connection.execute(
                    """
                    INSERT INTO trip_shares(
                        token, token_version, trip_id, user_id, title, itinerary_json,
                        source_updated_at, created_at, expires_at
                    ) VALUES (?, 2, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (share_id, trip_id, user_id, row["title"], public.model_dump_json(), row["updated_at"], now, expires_at),
                )
                result = TripShare(
                    token=token, path=f"/share/{token}", created_at=now,
                    source_updated_at=row["updated_at"], expires_at=expires_at,
                )
                if idempotency_key:
                    record_expiry = (datetime.now(timezone.utc) + timedelta(hours=self._idempotency_record_hours)).isoformat()
                    connection.execute(
                        """INSERT INTO idempotency_records(user_id, scope, key, response_json, created_at, expires_at)
                        VALUES (?, ?, ?, ?, ?, ?)""",
                        (user_id, scope, idempotency_key, result.model_dump_json(), now, record_expiry),
                    )
                return result
        except StorageError:
            raise
        except (sqlite3.Error, ValueError) as exc:
            raise StorageError("STORAGE_UNAVAILABLE", "生成分享链接失败，请稍后重试。") from exc

    def list_shares(self, *, user_id: str, trip_id: str) -> list[TripShare]:
        now = _now()
        try:
            with self._connection() as connection:
                if connection.execute("SELECT id FROM trips WHERE id = ? AND user_id = ?", (trip_id, user_id)).fetchone() is None:
                    raise StorageError("TRIP_NOT_FOUND", "未找到这份行程。")
                connection.execute(
                    "DELETE FROM trip_shares WHERE trip_id = ? AND user_id = ? AND expires_at != '' AND expires_at <= ?",
                    (trip_id, user_id, now),
                )
                rows = connection.execute(
                    """SELECT token, token_version, created_at, source_updated_at, expires_at
                    FROM trip_shares WHERE trip_id = ? AND user_id = ? ORDER BY created_at DESC""",
                    (trip_id, user_id),
                ).fetchall()
                return [
                    TripShare(
                        token=self._share_token(row["token"], token_version=row["token_version"]),
                        path=f"/share/{self._share_token(row['token'], token_version=row['token_version'])}",
                        created_at=row["created_at"], source_updated_at=row["source_updated_at"], expires_at=row["expires_at"],
                    )
                    for row in rows
                ]
        except StorageError:
            raise
        except sqlite3.Error as exc:
            raise StorageError("STORAGE_UNAVAILABLE", "读取分享链接失败，请稍后重试。") from exc

    def get_share(self, token: str) -> SharedTrip:
        share_id = self._share_id_from_token(token)
        if share_id is None:
            raise StorageError("SHARE_NOT_FOUND", "分享链接不存在或已失效。")
        try:
            with self._connection() as connection:
                row = connection.execute(
                    "SELECT title, itinerary_json, source_updated_at, created_at, expires_at FROM trip_shares WHERE token = ?", (share_id,),
                ).fetchone()
                if row is not None and row["expires_at"] and row["expires_at"] <= _now():
                    connection.execute("DELETE FROM trip_shares WHERE token = ?", (share_id,))
                    row = None
            if row is None:
                raise StorageError("SHARE_NOT_FOUND", "分享链接不存在或已失效。")
            return SharedTrip(
                title=row["title"], created_at=row["created_at"], source_updated_at=row["source_updated_at"],
                expires_at=row["expires_at"], itinerary=PublicItinerary.model_validate_json(row["itinerary_json"]),
            )
        except StorageError:
            raise
        except (sqlite3.Error, ValueError) as exc:
            raise StorageError("STORAGE_UNAVAILABLE", "读取分享行程失败，请稍后重试。") from exc

    def revoke_share(self, *, user_id: str, trip_id: str, token: str) -> None:
        share_id = self._share_id_from_token(token)
        if share_id is None:
            raise StorageError("SHARE_NOT_FOUND", "分享链接不存在或已失效。")
        try:
            with self._connection() as connection:
                cursor = connection.execute(
                    "DELETE FROM trip_shares WHERE token = ? AND trip_id = ? AND user_id = ?", (share_id, trip_id, user_id),
                )
                if cursor.rowcount != 1:
                    raise StorageError("SHARE_NOT_FOUND", "分享链接不存在或已失效。")
        except StorageError:
            raise
        except sqlite3.Error as exc:
            raise StorageError("STORAGE_UNAVAILABLE", "撤销分享失败，请稍后重试。") from exc

    def get_preferences(self, user_id: str) -> UserPreferences:
        self.ensure_user(user_id)
        try:
            with self._connection() as connection:
                row = connection.execute(
                    "SELECT default_city, interests_json, walking_preference, updated_at FROM user_preferences WHERE user_id = ?",
                    (user_id,),
                ).fetchone()
        except (StorageError, sqlite3.Error) as exc:
            if isinstance(exc, StorageError):
                raise
            raise StorageError("STORAGE_UNAVAILABLE", "读取用户偏好失败，请稍后重试。") from exc
        if row is None:
            return UserPreferences()
        try:
            return UserPreferences(
                default_city=row["default_city"],
                interests=json.loads(row["interests_json"]),
                walking_preference=row["walking_preference"],
                updated_at=row["updated_at"],
            )
        except (TypeError, ValueError, json.JSONDecodeError) as exc:
            raise StorageError("STORAGE_UNAVAILABLE", "保存的用户偏好无法读取。") from exc

    def update_preferences(self, *, user_id: str, changes: UserPreferencesUpdate) -> UserPreferences:
        current = self.get_preferences(user_id)
        values = changes.model_dump(exclude_none=True)
        next_value = UserPreferences(
            default_city=values.get("default_city", current.default_city),
            interests=values.get("interests", current.interests),
            walking_preference=values.get("walking_preference", current.walking_preference),
            updated_at=_now(),
        )
        try:
            with self._connection() as connection:
                connection.execute(
                    """
                    INSERT INTO user_preferences(user_id, default_city, interests_json, walking_preference, updated_at)
                    VALUES (?, ?, ?, ?, ?)
                    ON CONFLICT(user_id) DO UPDATE SET
                        default_city = excluded.default_city,
                        interests_json = excluded.interests_json,
                        walking_preference = excluded.walking_preference,
                        updated_at = excluded.updated_at
                    """,
                    (
                        user_id, next_value.default_city, _json(next_value.interests),
                        next_value.walking_preference, next_value.updated_at,
                    ),
                )
        except (StorageError, sqlite3.Error) as exc:
            if isinstance(exc, StorageError):
                raise
            raise StorageError("STORAGE_UNAVAILABLE", "保存用户偏好失败，请稍后重试。") from exc
        return next_value

    def save_place_feedback(self, *, user_id: str, value: PlaceFeedbackInput) -> PlaceFeedback:
        self.ensure_user(user_id)
        stored = PlaceFeedback(**value.model_dump(), updated_at=_now())
        try:
            with self._connection() as connection:
                connection.execute(
                    """
                    INSERT INTO place_feedback(user_id, city, place_id, place_name, feedback, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?)
                    ON CONFLICT(user_id, city, place_id) DO UPDATE SET
                        place_name = excluded.place_name,
                        feedback = excluded.feedback,
                        updated_at = excluded.updated_at
                    """,
                    (user_id, stored.city, stored.place_id, stored.place_name, stored.feedback, stored.updated_at),
                )
        except (StorageError, sqlite3.Error) as exc:
            if isinstance(exc, StorageError):
                raise
            raise StorageError("STORAGE_UNAVAILABLE", "保存地点反馈失败，请稍后重试。") from exc
        return stored

    def list_place_feedback(self, *, user_id: str, city: str) -> list[PlaceFeedback]:
        self.ensure_user(user_id)
        try:
            with self._connection() as connection:
                rows = connection.execute(
                    """
                    SELECT city, place_id, place_name, feedback, updated_at
                    FROM place_feedback WHERE user_id = ? AND city = ?
                    ORDER BY updated_at DESC LIMIT 100
                    """,
                    (user_id, city),
                ).fetchall()
        except (StorageError, sqlite3.Error) as exc:
            if isinstance(exc, StorageError):
                raise
            raise StorageError("STORAGE_UNAVAILABLE", "读取地点反馈失败，请稍后重试。") from exc
        return [PlaceFeedback.model_validate(dict(row)) for row in rows]

    def export_user_data(self, *, user_id: str) -> dict[str, Any]:
        """Return portable user data without credentials, sessions, or share secrets."""
        self.ensure_user(user_id)
        try:
            with self._connection() as connection:
                account = connection.execute("SELECT email, created_at, updated_at FROM users WHERE id = ?", (user_id,)).fetchone()
                preferences = connection.execute(
                    "SELECT default_city, interests_json, walking_preference, updated_at FROM user_preferences WHERE user_id = ?",
                    (user_id,),
                ).fetchone()
                trips = connection.execute(
                    "SELECT id, title, trip_json, itinerary_json, created_at, updated_at FROM trips WHERE user_id = ? ORDER BY updated_at DESC",
                    (user_id,),
                ).fetchall()
                messages = connection.execute(
                    "SELECT trip_id, role, content, created_at FROM chat_messages WHERE user_id = ? ORDER BY created_at ASC, id ASC",
                    (user_id,),
                ).fetchall()
                feedback = connection.execute(
                    "SELECT city, place_id, place_name, feedback, updated_at FROM place_feedback WHERE user_id = ? ORDER BY updated_at DESC",
                    (user_id,),
                ).fetchall()
        except sqlite3.Error as exc:
            raise StorageError("STORAGE_UNAVAILABLE", "User data export is temporarily unavailable.") from exc
        messages_by_trip: dict[str, list[dict[str, str]]] = {}
        for message in messages:
            messages_by_trip.setdefault(message["trip_id"], []).append(dict(message))
        try:
            return {
                "schema_version": self.schema_version(),
                "exported_at": _now(),
                "account": dict(account) if account is not None else {},
                "preferences": {
                    "default_city": preferences["default_city"],
                    "interests": json.loads(preferences["interests_json"]),
                    "walking_preference": preferences["walking_preference"],
                    "updated_at": preferences["updated_at"],
                } if preferences is not None else None,
                "trips": [
                    {
                        "id": trip["id"], "title": trip["title"],
                        "trip": json.loads(trip["trip_json"]), "itinerary": json.loads(trip["itinerary_json"]),
                        "created_at": trip["created_at"], "updated_at": trip["updated_at"],
                        "messages": messages_by_trip.get(trip["id"], []),
                    }
                    for trip in trips
                ],
                "place_feedback": [dict(item) for item in feedback],
            }
        except (TypeError, ValueError, json.JSONDecodeError) as exc:
            raise StorageError("STORAGE_UNAVAILABLE", "Stored data could not be exported safely.") from exc

    def delete_account(self, *, user_id: str) -> None:
        """Permanently erase the account and all rows protected by its foreign key."""
        try:
            with self._connection() as connection:
                cursor = connection.execute("DELETE FROM users WHERE id = ?", (user_id,))
                if cursor.rowcount != 1:
                    raise StorageError("ACCOUNT_NOT_FOUND", "Account was not found.")
        except StorageError:
            raise
        except sqlite3.Error as exc:
            raise StorageError("STORAGE_UNAVAILABLE", "Account deletion is temporarily unavailable.") from exc


def public_itinerary(itinerary: GeneratedItinerary) -> PublicItinerary:
    return PublicItinerary(
        city=itinerary.city, start_date=itinerary.start_date, end_date=itinerary.end_date,
        days=itinerary.days, routes=itinerary.map.routes, source=itinerary.source,
    )
