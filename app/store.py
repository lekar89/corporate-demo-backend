"""Small SQLite store for server-side mock website sessions."""

import hashlib
import secrets
import sqlite3
import time
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Session:
    token_hash: str
    employee_id: str
    session_ref: str
    verification_id: str | None
    decision: str
    subject_user_id: str | None


class SessionStore:
    def __init__(self, database_path: Path):
        self.database_path = database_path
        database_path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as db:
            db.execute("""
                CREATE TABLE IF NOT EXISTS sessions (
                    token_hash TEXT PRIMARY KEY,
                    employee_id TEXT NOT NULL,
                    session_ref TEXT NOT NULL UNIQUE,
                    verification_id TEXT,
                    decision TEXT NOT NULL DEFAULT 'locked',
                    subject_user_id TEXT,
                    expires_at REAL NOT NULL
                )
            """)
            columns = {row["name"] for row in db.execute("PRAGMA table_info(sessions)")}
            if "subject_user_id" not in columns:
                db.execute("ALTER TABLE sessions ADD COLUMN subject_user_id TEXT")

    def _connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.database_path, timeout=5)
        db.row_factory = sqlite3.Row
        return db

    @staticmethod
    def _digest(token: str) -> str:
        return hashlib.sha256(token.encode("utf-8")).hexdigest()

    def create(self, employee_id: str, lifetime_seconds: int) -> str:
        token = secrets.token_urlsafe(32)
        with self._connect() as db:
            db.execute(
                "INSERT INTO sessions (token_hash, employee_id, session_ref, expires_at) VALUES (?, ?, ?, ?)",
                (self._digest(token), employee_id, secrets.token_urlsafe(24), time.time() + lifetime_seconds),
            )
        return token

    def get(self, token: str | None) -> Session | None:
        if not token:
            return None
        with self._connect() as db:
            row = db.execute(
                "SELECT * FROM sessions WHERE token_hash = ?", (self._digest(token),)
            ).fetchone()
            if row is None:
                return None
            if row["expires_at"] <= time.time():
                db.execute("DELETE FROM sessions WHERE token_hash = ?", (row["token_hash"],))
                return None
        return Session(
            token_hash=row["token_hash"],
            employee_id=row["employee_id"],
            session_ref=row["session_ref"],
            verification_id=row["verification_id"],
            decision=row["decision"],
            subject_user_id=row["subject_user_id"],
        )

    def lock(self, session: Session) -> None:
        with self._connect() as db:
            db.execute(
                "UPDATE sessions SET verification_id = NULL, decision = 'locked', subject_user_id = NULL WHERE token_hash = ?",
                (session.token_hash,),
            )

    def attach_verification(self, session: Session, verification_id: str) -> None:
        with self._connect() as db:
            db.execute(
                "UPDATE sessions SET verification_id = ?, decision = 'locked', subject_user_id = NULL WHERE token_hash = ?",
                (verification_id, session.token_hash),
            )

    def set_decision(
        self, session: Session, verification_id: str, decision: str,
        subject_user_id: str | None = None,
    ) -> bool:
        with self._connect() as db:
            cursor = db.execute(
                "UPDATE sessions SET decision = ?, subject_user_id = ? WHERE token_hash = ? AND verification_id = ?",
                (decision, subject_user_id, session.token_hash, verification_id),
            )
            return cursor.rowcount == 1

    def delete(self, token: str | None) -> None:
        if token:
            with self._connect() as db:
                db.execute("DELETE FROM sessions WHERE token_hash = ?", (self._digest(token),))
