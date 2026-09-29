import hashlib
import os
import secrets
import sqlite3
import time
from pathlib import Path
from typing import List, Optional
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from pydantic import BaseModel

from vstudio.config import settings

# Initialize Argon2id password hasher
ph = PasswordHasher(
    time_cost=2,
    memory_cost=65536,
    parallelism=2,
    hash_len=32
)

class User(BaseModel):
    id: str
    username: str
    nickname: Optional[str] = None
    is_admin: bool
    is_active: bool
    created_at: float

class AuthManager:
    def __init__(self, db_path: Optional[str] = None):
        if db_path is None:
            data_dir = Path(settings.data_root)
            data_dir.mkdir(parents=True, exist_ok=True)
            self.db_path = str(data_dir / "vstudio.db")
        else:
            self.db_path = db_path
            Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)

        self._init_db()

    def _get_conn(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self):
        with self._get_conn() as conn:
            cursor = conn.cursor()
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS users (
                    id TEXT PRIMARY KEY,
                    username TEXT UNIQUE NOT NULL,
                    password_hash TEXT NOT NULL,
                    is_admin INTEGER NOT NULL DEFAULT 0,
                    is_active INTEGER NOT NULL DEFAULT 1,
                    created_at REAL NOT NULL
                )
            """)
            # Migration: add nickname column to pre-existing databases.
            columns = {row["name"] for row in cursor.execute("PRAGMA table_info(users)")}
            if "nickname" not in columns:
                cursor.execute("ALTER TABLE users ADD COLUMN nickname TEXT")
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS sessions (
                    token_hash TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL,
                    created_at REAL NOT NULL,
                    expires_at REAL NOT NULL,
                    FOREIGN KEY(user_id) REFERENCES users(id) ON DELETE CASCADE
                )
            """)
            conn.commit()

    def hash_password(self, password: str) -> str:
        return ph.hash(password)

    def verify_password(self, password_hash: str, password: str) -> bool:
        try:
            return ph.verify(password_hash, password)
        except VerifyMismatchError:
            return False
        except Exception:
            return False

    def create_user(self, username: str, password: str, is_admin: bool = False) -> User:
        username = username.strip().lower()
        if not username:
            raise ValueError("Username cannot be empty")
        if not password:
            raise ValueError("Password cannot be empty")

        user_id = f"usr_{secrets.token_hex(6)}"
        password_hash = self.hash_password(password)
        now = time.time()

        with self._get_conn() as conn:
            cursor = conn.cursor()
            cursor.execute("""
                INSERT INTO users (id, username, password_hash, nickname, is_admin, is_active, created_at)
                VALUES (?, ?, ?, ?, ?, 1, ?)
            """, (user_id, username, password_hash, username, 1 if is_admin else 0, now))
            conn.commit()

        return User(
            id=user_id,
            username=username,
            nickname=username,
            is_admin=is_admin,
            is_active=True,
            created_at=now
        )

    def get_user_by_id(self, user_id: str) -> Optional[User]:
        with self._get_conn() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT id, username, nickname, is_admin, is_active, created_at FROM users WHERE id = ?", (user_id,))
            row = cursor.fetchone()
            if row:
                return self._row_to_user(row)
        return None

    def get_user_by_username(self, username: str) -> Optional[User]:
        username = username.strip().lower()
        with self._get_conn() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT id, username, nickname, is_admin, is_active, created_at FROM users WHERE username = ?", (username,))
            row = cursor.fetchone()
            if row:
                return self._row_to_user(row)
        return None

    @staticmethod
    def _row_to_user(row) -> User:
        return User(
            id=row["id"],
            username=row["username"],
            nickname=row["nickname"] or row["username"],
            is_admin=bool(row["is_admin"]),
            is_active=bool(row["is_active"]),
            created_at=row["created_at"]
        )

    def verify_credentials(self, username: str, password: str) -> Optional[User]:
        username = username.strip().lower()
        with self._get_conn() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT id, username, nickname, password_hash, is_admin, is_active, created_at FROM users WHERE username = ?", (username,))
            row = cursor.fetchone()
            if not row:
                return None
            if not row["is_active"]:
                return None
            if self.verify_password(row["password_hash"], password):
                return self._row_to_user(row)
        return None

    def list_users(self) -> List[User]:
        with self._get_conn() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT id, username, nickname, is_admin, is_active, created_at FROM users ORDER BY created_at ASC")
            rows = cursor.fetchall()
            return [self._row_to_user(r) for r in rows]

    def update_nickname(self, user_id: str, nickname: str) -> Optional[User]:
        nickname = nickname.strip()
        if not nickname or len(nickname) > 30:
            return None
        with self._get_conn() as conn:
            cursor = conn.cursor()
            cursor.execute("UPDATE users SET nickname = ? WHERE id = ?", (nickname, user_id))
            conn.commit()
        return self.get_user_by_id(user_id)

    def change_password(self, user_id: str, old_password: str, new_password: str,
                        keep_token: Optional[str] = None) -> bool:
        """Verify the old password, store the new one, and revoke every other session."""
        with self._get_conn() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT password_hash FROM users WHERE id = ?", (user_id,))
            row = cursor.fetchone()
            if not row or not self.verify_password(row["password_hash"], old_password):
                return False
            cursor.execute("UPDATE users SET password_hash = ? WHERE id = ?",
                           (self.hash_password(new_password), user_id))
            if keep_token:
                keep_hash = hashlib.sha256(keep_token.encode("utf-8")).hexdigest()
                cursor.execute("DELETE FROM sessions WHERE user_id = ? AND token_hash != ?",
                               (user_id, keep_hash))
            else:
                cursor.execute("DELETE FROM sessions WHERE user_id = ?", (user_id,))
            conn.commit()
        return True

    def reset_password(self, username: str, new_password: str) -> bool:
        user = self.get_user_by_username(username)
        if not user:
            return False
        password_hash = self.hash_password(new_password)
        with self._get_conn() as conn:
            cursor = conn.cursor()
            cursor.execute("UPDATE users SET password_hash = ? WHERE id = ?", (password_hash, user.id))
            # Revoke all sessions on password reset
            cursor.execute("DELETE FROM sessions WHERE user_id = ?", (user.id,))
            conn.commit()
        return True

    def set_user_active(self, username: str, is_active: bool) -> bool:
        user = self.get_user_by_username(username)
        if not user:
            return False
        with self._get_conn() as conn:
            cursor = conn.cursor()
            cursor.execute("UPDATE users SET is_active = ? WHERE id = ?", (1 if is_active else 0, user.id))
            if not is_active:
                # Revoke all sessions when disabled
                cursor.execute("DELETE FROM sessions WHERE user_id = ?", (user.id,))
            conn.commit()
        return True

    def create_session(self, user_id: str, duration_seconds: int = 7 * 86400) -> str:
        token = secrets.token_urlsafe(32)
        token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
        now = time.time()
        expires_at = now + duration_seconds

        with self._get_conn() as conn:
            cursor = conn.cursor()
            cursor.execute("""
                INSERT INTO sessions (token_hash, user_id, created_at, expires_at)
                VALUES (?, ?, ?, ?)
            """, (token_hash, user_id, now, expires_at))
            conn.commit()

        return token

    def get_user_by_session_token(self, token: str) -> Optional[User]:
        if not token:
            return None
        token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
        now = time.time()

        with self._get_conn() as conn:
            cursor = conn.cursor()
            cursor.execute("""
                SELECT s.user_id, s.expires_at, u.id, u.username, u.nickname, u.is_admin, u.is_active, u.created_at
                FROM sessions s
                JOIN users u ON s.user_id = u.id
                WHERE s.token_hash = ?
            """, (token_hash,))
            row = cursor.fetchone()
            if not row:
                return None

            # Check expiry
            if row["expires_at"] < now:
                cursor.execute("DELETE FROM sessions WHERE token_hash = ?", (token_hash,))
                conn.commit()
                return None

            # Check active status
            if not row["is_active"]:
                return None

            return self._row_to_user(row)

    def revoke_session(self, token: str):
        if not token:
            return
        token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
        with self._get_conn() as conn:
            cursor = conn.cursor()
            cursor.execute("DELETE FROM sessions WHERE token_hash = ?", (token_hash,))
            conn.commit()

# Global default manager
auth_manager = AuthManager()
