import io
import sqlite3
import tempfile
import unittest
from pathlib import Path

from local_store import LocalStore, UPLOAD_CHUNK_BYTES


class LocalStoreTests(unittest.TestCase):
    def setUp(self):
        self.temporary_directory = tempfile.TemporaryDirectory()
        root = Path(self.temporary_directory.name)
        self.store = LocalStore(root / "accounts.sqlite3", root / "music")
        self.alice = self.store.register("alice", "correct-horse-battery")
        self.bob = self.store.register("bob", "another-secure-password")

    def tearDown(self):
        self.temporary_directory.cleanup()

    @staticmethod
    def mp3_stream():
        return io.BytesIO(b"ID3\x04\x00\x00a test audio")

    @staticmethod
    def wav_stream(size=44):
        header = bytearray(44)
        header[0:4] = b"RIFF"
        header[4:8] = (size - 8).to_bytes(4, "little")
        header[8:12] = b"WAVE"
        header[12:16] = b"fmt "
        header[16:20] = (16).to_bytes(4, "little")
        header[20:22] = (1).to_bytes(2, "little")
        header[22:24] = (1).to_bytes(2, "little")
        header[24:28] = (8000).to_bytes(4, "little")
        header[28:32] = (16000).to_bytes(4, "little")
        header[32:34] = (2).to_bytes(2, "little")
        header[34:36] = (16).to_bytes(2, "little")
        header[36:40] = b"data"
        header[40:44] = (size - 44).to_bytes(4, "little")
        return io.BytesIO(header + bytes(size - len(header)))

    class GeneratedAudio:
        def __init__(self, size):
            self.remaining = size
            self.first = True
            self.largest_read = 0

        def read(self, requested_size):
            self.largest_read = max(self.largest_read, requested_size)
            if self.remaining == 0:
                return b""
            amount = min(self.remaining, requested_size)
            if self.first:
                header = bytearray(12)
                header[:4] = b"RIFF"
                header[8:12] = b"WAVE"
                self.first = False
                chunk = bytes(header) + bytes(max(0, amount - len(header)))
            else:
                chunk = bytes(amount)
            self.remaining -= amount
            return chunk[:amount]

    def test_register_login_logout_and_password_validation(self):
        self.assertIn("error", self.store.register("ab", "short"))
        self.assertIn("error", self.store.register("alice", "another-password"))
        self.assertIn("error", self.store.login("alice", "wrong-password"))

        login = self.store.login("alice", "correct-horse-battery")
        self.assertEqual(login["username"], "alice")
        self.assertEqual(self.store.current_user(login["token"]), {"username": "alice"})

        self.store.logout(login["token"])
        self.assertIsNone(self.store.current_user(login["token"]))

    def test_playlist_audio_ticket_and_removal_are_account_scoped(self):
        added = self.store.add_song(
            self.alice["token"], "favorite.mp3", "happy", self.mp3_stream()
        )
        self.assertEqual(added["name"], "favorite.mp3")
        self.assertEqual(added["emotion"], "happy")
        self.assertEqual(self.store.playlist(self.alice["token"])["songs"], [added])
        self.assertEqual(self.store.playlist(self.bob["token"])["songs"], [])
        self.assertIn("error", self.store.media_ticket(self.bob["token"], added["id"]))

        ticket = self.store.media_ticket(self.alice["token"], added["id"])["ticket"]
        self.assertEqual(
            self.store.media_path(ticket, added["id"]).read_bytes(),
            b"ID3\x04\x00\x00a test audio",
        )
        self.assertTrue(self.store.remove_song(self.alice["token"], added["id"])["ok"])
        self.assertIsNone(self.store.media_path(ticket, added["id"]))
        self.assertEqual(self.store.playlist(self.alice["token"])["songs"], [])

    def test_rejects_expired_sessions_unsupported_extensions_and_fake_audio(self):
        self.assertIn(
            "error", self.store.add_song(self.alice["token"], "track.exe", "happy", self.mp3_stream())
        )
        self.assertIn(
            "error",
            self.store.add_song(
                self.alice["token"],
                "not-a-song.mp3",
                "happy",
                io.BytesIO(b"not audio"),
            ),
        )
        self.assertIn(
            "error",
            self.store.add_song("invalid-session", "song.mp3", "happy", self.mp3_stream()),
        )

    def test_streams_large_songs_in_bounded_chunks_without_a_size_limit(self):
        song_size = 20 * 1024 * 1024 + 1
        audio = self.GeneratedAudio(song_size)
        added = self.store.add_song(self.alice["token"], "large.wav", "neutral", audio)

        self.assertEqual(added["emotion"], "neutral")
        self.assertLessEqual(audio.largest_read, UPLOAD_CHUNK_BYTES)
        self.assertEqual(
            self.store.playlist(self.alice["token"])["songs"][0]["id"], added["id"]
        )

    def test_playlist_songs_are_assigned_to_each_emotion_category(self):
        for emotion in ("angry", "happy", "sad", "neutral"):
            result = self.store.add_song(
                self.alice["token"], f"{emotion}.mp3", emotion, self.mp3_stream()
            )
            self.assertEqual(result["emotion"], emotion)

        songs = self.store.playlist(self.alice["token"])["songs"]
        self.assertEqual({song["emotion"] for song in songs}, {"angry", "happy", "sad", "neutral"})
        song = next(song for song in songs if song["emotion"] == "happy")
        song_id = song["id"]
        self.assertTrue(self.store.set_song_emotion(self.alice["token"], song_id, "sad")["ok"])
        self.assertIn("error", self.store.set_song_emotion(self.bob["token"], song_id, "angry"))
        self.assertIn("error", self.store.set_song_emotion(self.alice["token"], song_id, "unknown"))
        moved_song = next(
            item for item in self.store.playlist(self.alice["token"])["songs"]
            if item["id"] == song_id
        )
        self.assertEqual(moved_song["emotion"], "sad")

    def test_existing_playlist_database_migrates_songs_to_neutral_category(self):
        root = Path(self.temporary_directory.name)
        legacy_database = root / "legacy.sqlite3"
        with sqlite3.connect(legacy_database) as connection:
            connection.executescript(
                """
                CREATE TABLE accounts (
                    id INTEGER PRIMARY KEY,
                    username TEXT NOT NULL COLLATE NOCASE UNIQUE,
                    salt BLOB NOT NULL,
                    password_hash BLOB NOT NULL,
                    created_at INTEGER NOT NULL
                );
                CREATE TABLE songs (
                    id TEXT PRIMARY KEY,
                    account_id INTEGER NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
                    display_name TEXT NOT NULL,
                    stored_name TEXT NOT NULL UNIQUE,
                    created_at INTEGER NOT NULL
                );
                INSERT INTO accounts VALUES (1, 'legacy-user', X'00', X'00', 1);
                INSERT INTO songs VALUES ('legacy-song', 1, 'old-song.mp3', 'old-song.mp3', 1);
                """
            )

        LocalStore(legacy_database, root / "legacy-music")
        with sqlite3.connect(legacy_database) as connection:
            emotion = connection.execute(
                "SELECT emotion FROM songs WHERE id = 'legacy-song'"
            ).fetchone()[0]
        self.assertEqual(emotion, "neutral")


if __name__ == "__main__":
    unittest.main()
