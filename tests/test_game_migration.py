"""Migration from historical schemas, with real FK children and rollback checks."""
import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from feinlist.storage import LibraryError, LibraryStore, SCHEMA_VERSION, connect, initialize_library

ROOT=Path(__file__).resolve().parents[1]


class GameMigrationTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(dir=ROOT/".cache/tmp");self.addCleanup(self.temp.cleanup)
        self.path=Path(self.temp.name)/"library.sqlite3"

    def legacy(self,version=4):
        schema=(ROOT/"tests/fixtures/library_v4.sql").read_text(encoding="utf-8")
        if version==2:schema="\n".join(line for line in schema.splitlines() if "cover_mode" not in line)
        with closing(connect(self.path)) as c,c:
            c.execute(schema)
            c.execute("CREATE INDEX library_category_status ON library_items(category,status)")
            c.execute("CREATE INDEX library_source ON library_items(source_provider,source_id,category)")
            c.execute("INSERT INTO library_items (id,category,title,description,status,cover_path,created_at,updated_at) VALUES (17,'game','Original game','My details','completed','.data/covers/test.png','2020-01-01','2020-01-02')")
            c.execute("INSERT INTO library_items (id,category,title,created_at,updated_at) VALUES (100,'movie','Deleted last ID','2020','2020')")
            c.execute("DELETE FROM library_items WHERE id=100")
            if version==4:
                c.execute("CREATE TABLE manual_edits (item_id INTEGER NOT NULL REFERENCES library_items(id) ON DELETE CASCADE,field TEXT NOT NULL,PRIMARY KEY(item_id,field))")
                c.execute("INSERT INTO manual_edits VALUES (17,'description')")
            c.execute("CREATE TABLE transfer_origins (origin TEXT PRIMARY KEY,item_id INTEGER NOT NULL REFERENCES library_items(id) ON DELETE CASCADE)")
            c.execute("INSERT INTO transfer_origins VALUES ('test-origin',17)")
            c.execute("CREATE TABLE metadata_aliases (item_id INTEGER NOT NULL REFERENCES library_items(id) ON DELETE CASCADE,title TEXT NOT NULL,PRIMARY KEY(item_id,title))")
            c.execute("INSERT INTO metadata_aliases VALUES (17,'Old title')")
            c.execute("CREATE TABLE matching_work (item_id INTEGER NOT NULL REFERENCES library_items(id) ON DELETE CASCADE,snapshot TEXT NOT NULL)")
            c.execute("INSERT INTO matching_work VALUES (17,?)",(json.dumps({"title":"Saved result"}),))
            c.execute("PRAGMA user_version="+str(version))

    def test_v4_migration_preserves_work_child_tables_manual_markers_and_sequence(self):
        self.legacy()
        with closing(connect(self.path)) as c:
            original=dict(c.execute("SELECT * FROM library_items").fetchone())
        initialize_library(self.path)
        with closing(connect(self.path)) as c:
            self.assertEqual(dict(c.execute("SELECT * FROM library_items").fetchone()),original)
            self.assertEqual(c.execute("SELECT * FROM manual_edits").fetchall()[0]["field"],"description")
            for table in ("transfer_origins","metadata_aliases","matching_work"):self.assertEqual(c.execute("SELECT count(*) FROM "+table).fetchone()[0],1)
            self.assertEqual(c.execute("PRAGMA foreign_key_check").fetchall(),[])
            self.assertEqual(c.execute("PRAGMA user_version").fetchone()[0],SCHEMA_VERSION)
        backups=list((self.path.parent/"migrations").glob("*.sqlite3"));self.assertEqual(len(backups),1)
        with closing(sqlite3.connect(backups[0])) as c:self.assertEqual(c.execute("PRAGMA user_version").fetchone()[0],4)
        initialize_library(self.path)
        self.assertEqual(len(list((self.path.parent/"migrations").glob("*.sqlite3"))),1)
        store=LibraryStore(self.path)
        self.assertGreater(store.add_item({"title":"Next game","category":"game","status":"played"})["id"],100)
        store.delete_item(17)
        with closing(connect(self.path)) as c:
            for table in ("manual_edits","transfer_origins","metadata_aliases","matching_work"):self.assertEqual(c.execute("SELECT count(*) FROM "+table+" WHERE item_id=17").fetchone()[0],0)

    def test_v2_and_v3_upgrade_once(self):
        for version in (2,3):
            with self.subTest(version=version):
                if self.path.exists():self.path.unlink()
                self.legacy(version)
                initialize_library(self.path)
                with closing(connect(self.path)) as c:
                    self.assertEqual(c.execute("PRAGMA user_version").fetchone()[0],SCHEMA_VERSION)
                    self.assertEqual(c.execute("SELECT count(*) FROM manual_edits").fetchone()[0],0)
                    self.assertEqual(c.execute("PRAGMA foreign_key_check").fetchall(),[])

    def test_invalid_relationship_rolls_back_parent_and_version(self):
        self.legacy()
        with closing(sqlite3.connect(self.path)) as c,c:c.execute("INSERT INTO metadata_aliases VALUES (999,'Dangling')")
        with self.assertRaises(LibraryError):initialize_library(self.path)
        with closing(connect(self.path)) as c:
            self.assertEqual(c.execute("PRAGMA user_version").fetchone()[0],4)
            self.assertEqual(c.execute("SELECT title FROM library_items").fetchone()[0],"Original game")
            self.assertIsNone(c.execute("SELECT name FROM sqlite_master WHERE name='library_items_v5'").fetchone())


if __name__=="__main__":unittest.main()
