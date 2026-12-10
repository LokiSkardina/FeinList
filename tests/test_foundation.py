import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from feinlist.storage import initialize_library

ROOT = Path(__file__).resolve().parents[1]
(ROOT / ".cache/tmp").mkdir(parents=True, exist_ok=True)


class FoundationTests(unittest.TestCase):
    def test_real_library_stays_empty_and_existing_records_survive_startup(self):
        with tempfile.TemporaryDirectory(dir=ROOT / ".cache/tmp") as folder:
            database = Path(folder) / "library.sqlite3"
            initialize_library(database)
            with closing(sqlite3.connect(database)) as connection, connection:
                self.assertEqual(connection.execute("SELECT count(*) FROM library_items").fetchone()[0], 0)
                connection.execute("INSERT INTO library_items(title, category, created_at, updated_at) VALUES (?, ?, ?, ?)", ("Моя история", "movie", "2026-10-20", "2026-10-20"))
            initialize_library(database)
            with closing(sqlite3.connect(database)) as connection:
                self.assertEqual(connection.execute("SELECT title FROM library_items").fetchall(), [("Моя история",)])

    def test_demo_covers_are_local_and_categories_and_statuses_are_supported(self):
        items = json.loads((ROOT / "web/demo.json").read_text(encoding="utf-8"))
        self.assertEqual(len({item["id"] for item in items}), len(items))
        self.assertEqual({item["category"] for item in items}, {"films", "series", "anime", "animation", "games"})
        for item in items:
            self.assertIn(item["status"], (None, "completed", "progress", "later", "dropped"))
            self.assertTrue((ROOT / "web/assets" / f'{item["art"]}.svg').is_file())


if __name__ == "__main__":
    unittest.main()
