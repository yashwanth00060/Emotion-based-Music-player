"""Local account, session, playlist, and audio-file storage."""

from __future__ import annotations

import hashlib
import hmac
import os
from pathlib import Path
import re
import secrets
import sqlite3
import time
import uuid
from typing import BinaryIO


PASSWORD_ITERATIONS = 600_000
SESSION_SECONDS = 14 * 24 * 60 * 60
MEDIA_TICKET_SECONDS = 60 * 60
UPLOAD_CHUNK_BYTES = 1024 * 1024
ALLOWED_AUDIO_TYPES = {".mp3", ".wav", ".ogg", ".m4a", ".flac"}
EMOTIONS = {"angry", "happy", "sad", "neutral"}
USERNAME_PATTERN = re.compile(r"^[A-Za-z0-9_.-]{3,32}$")


class LocalStore:
    def __init__(self, database_path: Path, music_path: Path) -> None:
        self.database_path = Path(database_path)
        self.music_path = Path(music_path)
        self.database_path.parent.mkdir(parents=True, exist_ok=True)
        self.music_path.mkdir(parents=True, exist_ok=True)
        self._initialize()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.database_path, timeout=10)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        return connection

    def _initialize(self) -> None:
        with self._connect() as connection:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS accounts (
                    id INTEGER PRIMARY KEY,
                    username TEXT NOT NULL COLLATE NOCASE UNIQUE,
                    salt BLOB NOT NULL,
                    password_hash BLOB NOT NULL,
                    created_at INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS sessions (
                    token_hash TEXT PRIMARY KEY,
                    account_id INTEGER NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
                    expires_at INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS songs (
                    id TEXT PRIMARY KEY,
                    account_id INTEGER NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
                    display_name TEXT NOT NULL,
                    stored_name TEXT NOT NULL UNIQUE,
                    emotion TEXT NOT NULL DEFAULT 'neutral'
                        CHECK (emotion IN ('angry', 'happy', 'sad', 'neutral')),
                    created_at INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS media_tickets (
                    ticket_hash TEXT PRIMARY KEY,
                    account_id INTEGER NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
                    song_id TEXT NOT NULL REFERENCES songs(id) ON DELETE CASCADE,
                    expires_at INTEGER NOT NULL
                );
                """
            )
            song_columns = {
                row["name"] for row in connection.execute("PRAGMA table_info(songs)")
            }
            if "emotion" not in song_columns:
                connection.execute(
                    """
                    ALTER TABLE songs ADD COLUMN emotion TEXT NOT NULL DEFAULT 'neutral'
                    CHECK (emotion IN ('angry', 'happy', 'sad', 'neutral'))
                    """
                )
            connection.execute(
                """
                CREATE INDEX IF NOT EXISTS songs_by_owner_emotion
                ON songs(account_id, emotion, created_at)
                """
            )

    @staticmethod
    def _token_hash(token: str) -> str:
        return hashlib.sha256(token.encode("utf-8")).hexdigest()

    def _session_account(self, connection: sqlite3.Connection, token: str) -> sqlite3.Row | None:
        if not isinstance(token, str) or not token:
            return None
        return connection.execute(
            """
            SELECT accounts.id, accounts.username
            FROM sessions
            JOIN accounts ON accounts.id = sessions.account_id
            WHERE sessions.token_hash = ? AND sessions.expires_at > ?
            """,
            (self._token_hash(token), int(time.time())),
        ).fetchone()

    @staticmethod
    def _new_token() -> str:
        return secrets.token_urlsafe(32)

    def _create_session(self, connection: sqlite3.Connection, account_id: int) -> str:
        token = self._new_token()
        connection.execute(
            "INSERT INTO sessions(token_hash, account_id, expires_at) VALUES (?, ?, ?)",
            (self._token_hash(token), account_id, int(time.time()) + SESSION_SECONDS),
        )
        return token

    @staticmethod
    def _password_hash(password: str, salt: bytes) -> bytes:
        return hashlib.pbkdf2_hmac(
            "sha256", password.encode("utf-8"), salt, PASSWORD_ITERATIONS
        )

    def register(self, username: str, password: str) -> dict[str, str]:
        if not isinstance(username, str) or not USERNAME_PATTERN.fullmatch(username):
            return {"error": "Use a username with 3–32 letters, numbers, dots, dashes, or underscores."}
        if not isinstance(password, str) or len(password) < 8 or len(password) > 256:
            return {"error": "Choose a password between 8 and 256 characters."}

        salt = os.urandom(16)
        password_hash = self._password_hash(password, salt)
        try:
            with self._connect() as connection:
                cursor = connection.execute(
                    """
                    INSERT INTO accounts(username, salt, password_hash, created_at)
                    VALUES (?, ?, ?, ?)
                    """,
                    (username, salt, password_hash, int(time.time())),
                )
                token = self._create_session(connection, cursor.lastrowid)
        except sqlite3.IntegrityError:
            return {"error": "That username is already registered."}
        return {"token": token, "username": username}

    def login(self, username: str, password: str) -> dict[str, str]:
        if not isinstance(username, str) or not isinstance(password, str):
            return {"error": "Enter your username and password."}
        with self._connect() as connection:
            account = connection.execute(
                "SELECT id, username, salt, password_hash FROM accounts WHERE username = ?",
                (username,),
            ).fetchone()
            if account is None or not hmac.compare_digest(
                account["password_hash"], self._password_hash(password, account["salt"])
            ):
                return {"error": "Incorrect username or password."}
            connection.execute("DELETE FROM sessions WHERE expires_at <= ?", (int(time.time()),))
            token = self._create_session(connection, account["id"])
            return {"token": token, "username": account["username"]}

    def logout(self, token: str) -> dict[str, bool]:
        if isinstance(token, str) and token:
            with self._connect() as connection:
                connection.execute(
                    "DELETE FROM sessions WHERE token_hash = ?", (self._token_hash(token),)
                )
        return {"ok": True}

    def current_user(self, token: str) -> dict[str, str] | None:
        with self._connect() as connection:
            account = self._session_account(connection, token)
            if account is None:
                return None
            return {"username": account["username"]}

    @staticmethod
    def _valid_audio_header(extension: str, audio: bytes) -> bool:
        if extension == ".wav":
            return len(audio) >= 12 and audio[:4] == b"RIFF" and audio[8:12] == b"WAVE"
        if extension == ".ogg":
            return audio.startswith(b"OggS")
        if extension == ".flac":
            return audio.startswith(b"fLaC")
        if extension == ".m4a":
            return len(audio) >= 12 and audio[4:8] == b"ftyp"
        if extension == ".mp3":
            return audio.startswith(b"ID3") or (
                len(audio) >= 2 and audio[0] == 0xFF and audio[1] & 0xE0 == 0xE0
            )
        return False

    def add_song(
        self,
        token: str,
        filename: str,
        emotion: str,
        audio_stream: BinaryIO,
    ) -> dict[str, str]:
        if not isinstance(filename, str):
            return {"error": "Choose an audio file to add."}
        if emotion not in EMOTIONS:
            return {"error": "Choose angry, happy, sad, or neutral for this song."}
        display_name = Path(filename.replace("\\", "/")).name.strip()
        extension = Path(display_name).suffix.lower()
        if extension not in ALLOWED_AUDIO_TYPES:
            return {"error": "Choose an MP3, WAV, OGG, M4A, or FLAC audio file."}
        if not display_name or any(ord(character) < 32 for character in display_name):
            return {"error": "The selected filename is not valid."}

        with self._connect() as connection:
            account = self._session_account(connection, token)
            if account is None:
                return {"error": "Your session has expired. Sign in again."}
            account_id = account["id"]

        song_id = uuid.uuid4().hex
        stored_name = f"{song_id}{extension}"
        temporary_path = self.music_path / f".{stored_name}.tmp"
        final_path = self.music_path / stored_name
        header = bytearray()
        has_audio = False
        try:
            with temporary_path.open("xb") as audio_file:
                while chunk := audio_stream.read(UPLOAD_CHUNK_BYTES):
                    if not isinstance(chunk, bytes):
                        raise OSError("Audio upload stream returned non-binary data.")
                    if len(header) < 12:
                        header.extend(chunk[: 12 - len(header)])
                    audio_file.write(chunk)
                    has_audio = True
            if not has_audio:
                temporary_path.unlink(missing_ok=True)
                return {"error": "The selected audio file is empty."}
            if not self._valid_audio_header(extension, bytes(header)):
                temporary_path.unlink(missing_ok=True)
                return {"error": "The selected file does not match its audio file type."}
            temporary_path.replace(final_path)
            with self._connect() as connection:
                if self._session_account(connection, token) is None:
                    final_path.unlink(missing_ok=True)
                    return {"error": "Your session has expired. Sign in again."}
                connection.execute(
                    """
                    INSERT INTO songs(id, account_id, display_name, stored_name, emotion, created_at)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (song_id, account_id, display_name, stored_name, emotion, int(time.time())),
                )
        except OSError:
            temporary_path.unlink(missing_ok=True)
            final_path.unlink(missing_ok=True)
            return {"error": "Could not save this song to local storage."}
        except sqlite3.Error:
            temporary_path.unlink(missing_ok=True)
            final_path.unlink(missing_ok=True)
            raise
        return {"id": song_id, "name": display_name, "emotion": emotion}

    def playlist(self, token: str) -> dict[str, object]:
        with self._connect() as connection:
            account = self._session_account(connection, token)
            if account is None:
                return {"error": "Your session has expired. Sign in again."}
            songs = connection.execute(
                """
                SELECT id, display_name AS name, emotion
                FROM songs WHERE account_id = ?
                ORDER BY created_at, display_name COLLATE NOCASE
                """,
                (account["id"],),
            ).fetchall()
            return {"songs": [dict(song) for song in songs]}

    def set_song_emotion(self, token: str, song_id: str, emotion: str) -> dict[str, object]:
        if emotion not in EMOTIONS:
            return {"error": "Choose angry, happy, sad, or neutral for this song."}
        with self._connect() as connection:
            account = self._session_account(connection, token)
            if account is None:
                return {"error": "Your session has expired. Sign in again."}
            cursor = connection.execute(
                "UPDATE songs SET emotion = ? WHERE id = ? AND account_id = ?",
                (emotion, song_id, account["id"]),
            )
            if cursor.rowcount == 0:
                return {"error": "That song is not in your playlist."}
            return {"ok": True}

    def media_ticket(self, token: str, song_id: str) -> dict[str, str]:
        with self._connect() as connection:
            account = self._session_account(connection, token)
            if account is None:
                return {"error": "Your session has expired. Sign in again."}
            song = connection.execute(
                "SELECT id FROM songs WHERE id = ? AND account_id = ?",
                (song_id, account["id"]),
            ).fetchone()
            if song is None:
                return {"error": "That song is not in your playlist."}
            ticket = self._new_token()
            connection.execute(
                """
                INSERT INTO media_tickets(ticket_hash, account_id, song_id, expires_at)
                VALUES (?, ?, ?, ?)
                """,
                (
                    self._token_hash(ticket),
                    account["id"],
                    song_id,
                    int(time.time()) + MEDIA_TICKET_SECONDS,
                ),
            )
            return {"ticket": ticket}

    def media_path(self, ticket: str, song_id: str) -> Path | None:
        with self._connect() as connection:
            row = connection.execute(
                """
                SELECT songs.stored_name FROM media_tickets
                JOIN songs ON songs.id = media_tickets.song_id
                WHERE media_tickets.ticket_hash = ?
                    AND media_tickets.song_id = ?
                    AND media_tickets.expires_at > ?
                """,
                (self._token_hash(ticket), song_id, int(time.time())),
            ).fetchone()
            if row is None:
                return None
            path = self.music_path / row["stored_name"]
            return path if path.is_file() else None

    def remove_song(self, token: str, song_id: str) -> dict[str, object]:
        with self._connect() as connection:
            account = self._session_account(connection, token)
            if account is None:
                return {"error": "Your session has expired. Sign in again."}
            song = connection.execute(
                "SELECT stored_name FROM songs WHERE id = ? AND account_id = ?",
                (song_id, account["id"]),
            ).fetchone()
            if song is None:
                return {"error": "That song is not in your playlist."}
            path = self.music_path / song["stored_name"]
            try:
                path.unlink(missing_ok=True)
            except OSError:
                return {"error": "Could not remove this song from local storage."}
            connection.execute("DELETE FROM songs WHERE id = ?", (song_id,))
            return {"ok": True}
