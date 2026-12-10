import hashlib
import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from threading import Barrier
from unittest.mock import patch

from feinlist.api import LibraryAPI
from feinlist.storage import CATEGORIES, STATUSES, DuplicateWarning, LibraryError, LibraryStore, RecordNotFound, ValidationError, initialize_library

ROOT = Path(__file__).resolve().parents[1]
TMP = ROOT / ".cache/tmp"
TMP.mkdir(parents=True, exist_ok=True)
OLD_SCHEMA = """CREATE TABLE library_items (
    id INTEGER PRIMARY KEY, title TEXT NOT NULL, category TEXT NOT NULL,
    year INTEGER, status TEXT, description TEXT NOT NULL DEFAULT '', cover_path TEXT,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
)"""


class StorageTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory(dir=TMP)
        self.addCleanup(self.directory.cleanup)
        self.database = Path(self.directory.name) / "library.sqlite3"
        self.store = LibraryStore(self.database)
        self.store.initialize()

    def add(self, title="Моя история", category="movie", **fields):
        return self.store.add_item({"title": title, "category": category, **fields})

    def test_first_run_is_empty_and_model_has_all_fields(self):
        self.assertEqual(self.store.get_library()["library_total"], 0)
        row = self.add()
        self.assertEqual(set(row), {"id", "category", "title", "original_title", "release_year", "genres", "description", "status", "source_provider", "source_id", "source_url", "cover_path", "cover_mode", "created_at", "updated_at"})
        self.assertIsNone(row["status"])
        self.assertEqual(row["genres"], [])

    def test_all_categories_and_statuses_round_trip(self):
        for category in CATEGORIES:
            row = self.add(category, category)
            for status in (*STATUSES, None):
                if status=="played" and category!="game":
                    with self.assertRaises(ValidationError):self.store.update_item(row["id"], {"status":status})
                    continue
                saved = self.store.update_item(row["id"], {"status": status})
                self.assertEqual(saved["status"], status)
        self.assertEqual(self.store.get_library()["total"], 5)

    def test_partial_edit_preserves_metadata_cover_id_and_created_at(self):
        before = self.add(original_title="Original", release_year=2020, genres=["Драма", "Фантастика"], description="Описание", source_provider="tmdb", source_id="123", source_url="https://example.invalid/work/123", cover_path="web/assets/dune.svg")
        after = self.store.update_item(before["id"], {"title": "Новое имя", "release_year": 2021})
        for field in before.keys() - {"title", "release_year", "updated_at"}:
            self.assertEqual(after[field], before[field], field)
        self.assertGreater(after["updated_at"], before["updated_at"])
        self.assertEqual(self.store.get_library()["total"], 1)

    def test_duplicate_warning_does_not_write_or_replace(self):
        row = self.add("  Бегущий   по лезвию  ", release_year=2017)
        with self.assertRaises(DuplicateWarning):
            self.add("БЕГУЩИЙ ПО ЛЕЗВИЮ", release_year=2017)
        self.assertEqual(self.store.get_library()["total"], 1)
        self.assertEqual(self.store.get_item(row["id"]), row)
        self.add("Бегущий по лезвию", release_year=1982)
        self.add("Бегущий по лезвию", "game", release_year=2017)
        self.assertEqual(self.store.get_library()["total"], 3)

    def test_missing_year_duplicates_and_explicit_override(self):
        first = self.add("История")
        with self.assertRaises(DuplicateWarning):
            self.add(" история ")
        other = self.store.add_item({"title": "История", "category": "movie"}, allow_duplicate=True)
        self.store.update_item(first["id"], {"status": "completed"})
        self.assertNotEqual(first["id"], other["id"])
        self.assertEqual(self.store.get_library()["total"], 2)

    def test_external_identity_warns_even_if_title_and_year_change(self):
        self.add("Первое название", release_year=2000, source_provider="catalog", source_id="17")
        with self.assertRaises(DuplicateWarning):
            self.add("Другой перевод", release_year=2001, source_provider="catalog", source_id=17)
        self.add("Другой перевод", release_year=2001, source_provider="another", source_id="17")

    def test_unknown_year_requires_a_choice_instead_of_guessing_identity(self):
        self.add("Одно название", release_year=2020)
        with self.assertRaises(DuplicateWarning):
            self.add("Одно название")
        without_year = self.add("Другое название")
        with self.assertRaises(DuplicateWarning):
            self.store.update_item(without_year["id"], {"title": "Одно название"})

    def test_edit_collision_rolls_back_and_self_edit_is_allowed(self):
        first = self.add("Первый", release_year=2020)
        second = self.add("Второй", release_year=2020)
        with self.assertRaises(DuplicateWarning):
            self.store.update_item(second["id"], {"title": "первый"})
        self.assertEqual(self.store.get_item(second["id"])["title"], "Второй")
        self.store.update_item(first["id"], {"title": "Первый"})

    def test_sql_search_filters_and_counts_use_persisted_rows(self):
        self.add("Ёжик в тумане", "cartoon", status="completed", original_title="Hedgehog")
        self.add("Вторая история", "cartoon", status=None)
        self.add("Игра", "game", status="paused")
        result = self.store.get_library({"category": "cartoon", "query": " ЕЖИК ", "status": "completed"})
        self.assertEqual((result["total"], result["scope_total"], result["library_total"]), (1, 2, 3))
        self.assertEqual(self.store.get_library({"category": "cartoon", "status": None})["total"], 1)
        self.assertEqual(self.store.get_library({"category": "screen"})["total"], 2)
        self.assertEqual(self.store.get_library({"query": "hedgehog"})["total"], 1)

    def test_sorting_and_null_years(self):
        self.add("Бета", release_year=2020)
        self.add("Альфа", release_year=2000)
        self.add("Гамма")
        self.assertEqual([row["title"] for row in self.store.get_library({"sort": "title"})["items"]], ["Альфа", "Бета", "Гамма"])
        self.assertEqual([row["release_year"] for row in self.store.get_library({"sort": "oldest"})["items"]], [2000, 2020, None])
        self.assertEqual([row["release_year"] for row in self.store.get_library({"sort": "newest"})["items"]], [2020, 2000, None])
        limited = self.store.get_library({"limit": 1})
        self.assertEqual((len(limited["items"]), limited["total"]), (1, 3))

    def test_sql_payload_is_text_and_invalid_fields_are_rejected(self):
        title = "'); DROP TABLE library_items; --"
        row = self.add(title)
        self.assertEqual(self.store.get_item(row["id"])["title"], title)
        self.assertEqual(self.store.get_library({"query": "DROP TABLE"})["total"], 1)
        for fields in ({"title": ""}, {"category": "book"}, {"status": "rated"}, {"release_year": 2020.5}, {"genres": "Драма"}, {"title = NULL --": "x"}):
            with self.assertRaises(ValidationError):
                self.store.update_item(row["id"], fields)
        with self.assertRaises(ValidationError):
            self.store.get_item("1 OR 1=1")

    def test_delete_only_one_row_and_keep_shared_covers(self):
        cover = Path(self.directory.name) / "covers/shared.png"
        cover.parent.mkdir()
        cover.write_bytes(b"shared local cover")
        first = self.add("Первый", cover_path=cover.relative_to(ROOT).as_posix())
        second = self.add("Второй", cover_path=cover.relative_to(ROOT).as_posix())
        self.store.delete_item(first["id"])
        with self.assertRaises(RecordNotFound):
            self.store.get_item(first["id"])
        self.assertEqual(self.store.get_item(second["id"])["cover_path"], second["cover_path"])
        self.assertEqual(cover.read_bytes(), b"shared local cover")

    def test_reopen_keeps_every_saved_field(self):
        row = self.add(release_year=2024, genres=["Драма"], description="Сохранить", status="paused")
        reopened = LibraryStore(self.database)
        reopened.initialize()
        self.assertEqual(reopened.get_item(row["id"]), row)

    def test_simultaneous_adds_are_duplicate_checked_in_one_transaction(self):
        barrier = Barrier(2)
        def add_once():
            barrier.wait()
            try:
                self.add("Одна история", release_year=2024)
                return "saved"
            except DuplicateWarning:
                return "duplicate"
        with ThreadPoolExecutor(max_workers=2) as executor:
            outcomes = list(executor.map(lambda _: add_once(), range(2)))
        self.assertCountEqual(outcomes, ["saved", "duplicate"])
        self.assertEqual(self.store.get_library()["total"], 1)

    def test_api_requires_delete_confirmation_and_structures_errors(self):
        api = LibraryAPI(self.database, ROOT)
        row = api.add_item({"title": "Запись", "category": "movie"})["data"]
        self.assertFalse(api.delete_item(row["id"])["ok"])
        self.assertEqual(api.get_library()["data"]["total"], 1)
        duplicate = api.add_item({"title": "запись", "category": "movie"})
        self.assertEqual(duplicate["error"]["code"], "duplicate")
        self.assertEqual(duplicate["duplicates"][0]["id"], row["id"])
        self.assertTrue(api.delete_item(row["id"], True)["ok"])
        self.assertEqual(api.get_item(row["id"])["error"]["code"], "not_found")

    def test_api_rejects_external_cover_paths_and_displays_local_covers(self):
        api = LibraryAPI(self.database, ROOT)
        self.assertFalse(api.add_item({"title": "Внешний путь", "category": "movie", "cover_path": "../private.jpg"})["ok"])
        row = api.add_item({"title": "Обложка", "category": "movie", "cover_path": "web/assets/dune.svg"})["data"]
        self.assertEqual(row["cover_url"], "assets/dune.svg")
        cover = Path(self.directory.name) / "covers/local.png"
        cover.write_bytes(b"local PNG data")
        result = api.update_item(row["id"], {"cover_path": cover.relative_to(ROOT).as_posix()})
        self.assertTrue(result["data"]["cover_url"].startswith("/local-covers/"))

    def test_database_lock_returns_error_without_losing_data(self):
        row = self.add()
        api = LibraryAPI(self.database, ROOT)
        api.get_library()
        with closing(sqlite3.connect(self.database)) as lock:
            lock.execute("BEGIN IMMEDIATE")
            with patch("feinlist.api.logging.exception"):
                result = api.set_status(row["id"], "completed")
            lock.rollback()
        self.assertEqual(result["error"]["code"], "database_error")
        self.assertEqual(self.store.get_item(row["id"]), row)


class MigrationTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory(dir=TMP)
        self.addCleanup(self.directory.cleanup)
        self.database = Path(self.directory.name) / "old.sqlite3"

    def old_database(self, category="films"):
        with closing(sqlite3.connect(self.database)) as connection, connection:
            connection.execute(OLD_SCHEMA)
            connection.execute("INSERT INTO library_items(id, title, category, year, status, description, cover_path, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)", (17, "Сохранить меня", category, 2017, "progress", "Важное описание", "web/assets/dune.svg", "2020-01-02 03:04:05"))

    def test_original_schema_migrates_once_and_preserves_all_original_data(self):
        self.old_database()
        initialize_library(self.database)
        store = LibraryStore(self.database)
        row = store.get_item(17)
        self.assertEqual((row["title"], row["category"], row["release_year"], row["status"]), ("Сохранить меня", "movie", 2017, "in_progress"))
        self.assertEqual((row["description"], row["cover_path"], row["created_at"]), ("Важное описание", "web/assets/dune.svg", "2020-01-02 03:04:05"))
        backups = list((self.database.parent / "migrations").glob("*.sqlite3"))
        self.assertEqual(len(backups), 1)
        with closing(sqlite3.connect(backups[0])) as connection:
            self.assertEqual(connection.execute("SELECT category FROM library_items WHERE id = 17").fetchone()[0], "films")
        initialize_library(self.database)
        self.assertEqual(len(list((self.database.parent / "migrations").glob("*.sqlite3"))), 1)
        self.assertGreater(store.add_item({"title": "Следующий", "category": "game"})["id"], 17)

    def test_failed_migration_rolls_back_original_table(self):
        self.old_database(category="unknown")
        with self.assertRaises(LibraryError):
            initialize_library(self.database)
        with closing(sqlite3.connect(self.database)) as connection:
            self.assertEqual(connection.execute("SELECT category FROM library_items").fetchone()[0], "unknown")
            self.assertEqual(connection.execute("PRAGMA user_version").fetchone()[0], 0)
            self.assertIsNone(connection.execute("SELECT name FROM sqlite_master WHERE name='library_items_v2'").fetchone())

    def test_future_schema_is_not_modified(self):
        self.old_database()
        with closing(sqlite3.connect(self.database)) as connection:
            connection.execute("PRAGMA user_version = 99")
        before = hashlib.sha256(self.database.read_bytes()).hexdigest()
        with self.assertRaises(LibraryError):
            initialize_library(self.database)
        self.assertEqual(hashlib.sha256(self.database.read_bytes()).hexdigest(), before)

    def test_corrupt_database_is_reported_and_not_recreated(self):
        original = b"not a SQLite file; preserve it"
        self.database.write_bytes(original)
        api = LibraryAPI(self.database, ROOT)
        with patch("feinlist.api.logging.exception"):
            result = api.get_library()
        self.assertEqual(result["error"]["code"], "database_error")
        self.assertEqual(self.database.read_bytes(), original)


if __name__ == "__main__":
    unittest.main()
