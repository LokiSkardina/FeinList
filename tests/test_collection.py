"""Collection actions: atomic writes, stale selections and unchanged user data."""
import json
import sqlite3
import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

from feinlist.api import LibraryAPI
from feinlist import game_sources, history
from feinlist.storage import ValidationError
from .test_covers import png

ROOT=Path(__file__).resolve().parents[1]


class CollectionTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(dir=ROOT/".cache/tmp");self.addCleanup(self.temp.cleanup)
        self.folder=Path(self.temp.name);self.api=LibraryAPI(self.folder/"library.sqlite3",ROOT)
        self.ok(self.api.get_library())

    def ok(self,value):
        self.assertTrue(value["ok"],value);return value["data"]

    def add(self,title="Work",category="movie",**fields):
        return self.ok(self.api.add_item(dict(title=title,category=category,**fields),True))

    def selection(self,items=None):
        if items is None:items=self.ok(self.api.get_library({"summary":True}))["items"]
        return [{field:item[field] for field in ("id","updated_at","cover_path","cover_mode")} for item in items]

    def records(self):return self.ok(self.api.get_library())["items"]

    def test_status_changes_one_group_preserving_every_other_field_and_manual_locks(self):
        items=[self.add(str(i),"game",status="played",description="My description",original_title="Original",genres=["RPG"],source_provider="steam",source_id=str(10+i)) for i in range(3)]
        with self.api._store._connection() as c:locks=[tuple(row) for row in c.execute("SELECT * FROM manual_edits ORDER BY item_id,field")]
        result=self.ok(self.api.change_collection(self.selection(items),{"status":"completed"}))
        self.assertEqual((result["changed"],result["selected"]),(3,3))
        for old in items:
            saved=self.ok(self.api.get_item(old["id"]))
            self.assertEqual(saved["status"],"completed")
            for field in old.keys()-{"status","updated_at"}:self.assertEqual(saved[field],old[field],field)
        with self.api._store._connection() as c:self.assertEqual([tuple(row) for row in c.execute("SELECT * FROM manual_edits ORDER BY item_id,field")],locks)

    def test_all_game_statuses_and_no_status_persist_in_a_fresh_api(self):
        self.add(category="game")
        for status in ("played","in_progress","completed","paused","dropped",None):
            self.ok(self.api.change_collection(self.selection(),{"status":status}))
            reopened=LibraryAPI(self.api._store.path,ROOT)
            self.assertEqual(self.ok(reopened.get_library())["items"][0]["status"],status)

    def test_played_rejected_for_mixed_selection_before_any_update(self):
        self.add("Game","game");self.add("Movie")
        before=self.records();result=self.api.change_collection(self.selection(),{"status":"played"})
        self.assertFalse(result["ok"]);self.assertEqual(self.records(),before)

    def test_all_screen_categories_move_together_with_source_identifiers_unchanged(self):
        self.add("A",source_provider="tmdb",source_id="movie:123",source_url="https://www.themoviedb.org/movie/123",status="paused")
        self.add("B",category="anime",source_provider="omdb",source_id="tt1234567",description="User plot")
        original={item["id"]:item for item in self.records()}
        for category in ("series","anime","cartoon","movie"):
            self.ok(self.api.change_collection(self.selection(),{"category":category}))
            for item in self.records():
                self.assertEqual(item["category"],category)
                for field in item.keys()-{"category","updated_at"}:self.assertEqual(item[field],original[item["id"]][field],field)
        self.assertEqual(self.ok(self.api.get_library({"category":"movie"}))["total"],2)

    def test_games_cannot_move_into_screen_and_screen_cannot_move_into_games(self):
        self.add("Game","game");self.add("Movie")
        before=self.records()
        for target in ("series","game"):
            self.assertFalse(self.api.change_collection(self.selection(),{"category":target})["ok"])
            self.assertEqual(self.records(),before)

    def test_screen_record_with_a_game_source_is_not_moved_silently(self):
        self.add("A");self.add("Legacy inconsistent source",source_provider="steam",source_id="10")
        before=self.records()
        self.assertFalse(self.api.change_collection(self.selection(),{"category":"anime"})["ok"])
        self.assertEqual(self.records(),before)

    def test_destination_title_duplicate_aborts_entire_category_operation(self):
        moving=self.add(" Same title ",release_year=2020)
        self.add("same TITLE",category="series",release_year=2020)
        other=self.add("Other title")
        before=self.records()
        result=self.api.change_collection(self.selection([moving,other]),{"category":"series"})
        self.assertFalse(result["ok"]);self.assertIn("duplicate",result["error"]["message"])
        self.assertEqual(self.records(),before)

    def test_duplicate_between_selected_categories_and_shared_source_is_detected(self):
        first=self.add("First",source_provider="omdb",source_id="tt1234567")
        second=self.add("Second",category="anime",source_provider="omdb",source_id="tt1234567")
        before=self.records()
        self.assertFalse(self.api.change_collection(self.selection([first,second]),{"category":"series"})["ok"])
        self.assertEqual(self.records(),before)
        self.ok(self.api.update_item(second["id"],{"source_id":"tt1234568","title":"First"},True))
        self.assertFalse(self.api.change_collection(self.selection(),{"category":"series"})["ok"])

    def test_same_title_distinct_years_are_allowed_but_unknown_year_is_ambiguous(self):
        self.add("Remake",release_year=1984);self.add("Remake",category="anime",release_year=2021)
        self.ok(self.api.change_collection(self.selection(),{"category":"series"}))
        unknown=self.add("Remake",category="cartoon")
        before=self.records()
        self.assertFalse(self.api.change_collection(self.selection([unknown]),{"category":"series"})["ok"])
        self.assertEqual(self.records(),before)

    def test_noop_keeps_timestamps_and_existing_intentional_duplicates(self):
        self.add(status="paused");self.add(status="paused")
        before=self.records()
        result=self.ok(self.api.change_collection(self.selection(),{"status":"paused"}))
        self.assertEqual(result["changed"],0);self.assertIsNone(result["updated_at"])
        self.assertEqual(self.records(),before)
        self.ok(self.api.change_collection(self.selection(),{"category":"movie"}))
        self.assertEqual(self.records(),before)

    def test_stale_metadata_revision_cancels_whole_group(self):
        one=self.add("One");two=self.add("Two");selection=self.selection([one,two])
        self.ok(self.api.update_item(two["id"],{"description":"Changed in another window"}))
        before=self.records()
        self.assertFalse(self.api.change_collection(selection,{"status":"completed"})["ok"])
        self.assertEqual(self.records(),before)

    def test_artwork_only_change_without_timestamp_is_also_stale(self):
        item=self.add();selection=self.selection([item])
        with self.api._store._connection(write=True) as c:c.execute("UPDATE library_items SET cover_path='changed.png' WHERE id=?",(item["id"],))
        before=self.records()
        self.assertFalse(self.api.change_collection(selection,{"status":"completed"})["ok"])
        self.assertFalse(self.api.delete_collection(selection,True)["ok"])
        self.assertEqual(self.records(),before)

    def test_deleted_selected_record_cancels_remaining_updates_and_deletions(self):
        one=self.add("One");two=self.add("Two");selection=self.selection([one,two])
        self.ok(self.api.delete_item(two["id"],True));before=self.records()
        self.assertFalse(self.api.change_collection(selection,{"status":"paused"})["ok"])
        self.assertFalse(self.api.delete_collection(selection,True)["ok"])
        self.assertEqual(self.records(),before)

    def test_validation_rejects_empty_duplicate_and_unversioned_selections(self):
        item=self.add();expected=self.selection([item]);before=self.records()
        for selection in ([],[item["id"]],expected*2,[{"id":item["id"]}],expected*20001,[{**expected[0],"id":True}],[{**expected[0],"id":2**63}]):
            with self.subTest(selection_type=type(selection).__name__,length=len(selection)):
                self.assertFalse(self.api.change_collection(selection,{"status":"completed"})["ok"])
        for changes in ({},{"status":"wrong"},{"title":"Changed"},{"status":"paused","category":"anime"},{"status":True}):
            self.assertFalse(self.api.change_collection(expected,changes)["ok"])
        self.assertEqual(self.records(),before)

    def test_update_failure_rolls_back_all_rows(self):
        one=self.add("One");two=self.add("Two")
        with self.api._store._connection(write=True) as c:
            c.execute(f"CREATE TRIGGER fail_collection_update BEFORE UPDATE ON library_items WHEN old.id={two['id']} BEGIN SELECT RAISE(ABORT,'Controlled test failure'); END")
        before=self.records()
        with self.assertRaises(sqlite3.IntegrityError):self.api._collection.change(self.selection([one,two]),{"status":"completed"})
        self.assertEqual(self.records(),before)

    def test_delete_requires_confirmation_and_preserves_cover_files_and_cascades_links(self):
        image=self.folder/"covers/shared.png";image.write_bytes(png())
        one=self.add("One","game",cover_path=image.relative_to(ROOT).as_posix(),cover_mode="user")
        two=self.add("Two","game",cover_path=one["cover_path"])
        retained=self.add("Retained","game",cover_path=one["cover_path"])
        with self.api._store._connection(write=True) as c:
            game_sources.attach(c,one["id"],"steam","10");history.record(c,one["id"],one,{})
        selection=self.selection([one,two]);before=self.records()
        self.assertFalse(self.api.delete_collection(selection)["ok"]);self.assertEqual(self.records(),before)
        result=self.ok(self.api.delete_collection(selection,True));self.assertEqual(result["deleted"],2)
        self.assertEqual(image.read_bytes(),png());self.assertEqual(self.records(),[retained])
        with self.api._store._connection() as c:
            self.assertEqual(c.execute("PRAGMA foreign_key_check").fetchall(),[])
            self.assertEqual(game_sources.read(c),[])
            self.assertEqual(history.get(c,one["id"]),[])

    def test_delete_failure_restores_items_and_their_related_rows(self):
        one=self.add("One","game");two=self.add("Two","game")
        with self.api._store._connection(write=True) as c:
            game_sources.attach(c,one["id"],"steam","10")
            c.execute(f"CREATE TRIGGER fail_collection_delete BEFORE DELETE ON library_items WHEN old.id={two['id']} BEGIN SELECT RAISE(ABORT,'Controlled test failure'); END")
        before=self.records()
        with self.assertRaises(sqlite3.IntegrityError):self.api._collection.delete(self.selection([one,two]),True)
        self.assertEqual(self.records(),before)
        with self.api._store._connection() as c:self.assertEqual(game_sources.owners(c,"steam","10"),{one["id"]})

    def test_large_selection_uses_one_update_and_two_category_reads_without_n_plus_one(self):
        with self.api._store._connection(write=True) as c:
            c.executemany("INSERT INTO library_items(title,category,created_at,updated_at) VALUES (?,'movie','fixture','fixture')",[(f"Large {i}",) for i in range(10000)])
        selection=self.selection();statements=[];original=self.api._store._connection
        @contextmanager
        def traced(**kwargs):
            with original(**kwargs) as c:
                c.set_trace_callback(statements.append);yield c
        with patch.object(self.api._store,"_connection",traced):
            result=self.ok(self.api.change_collection(selection,{"category":"series"}))
        self.assertEqual(result["changed"],10000)
        self.assertEqual(sum(sql.startswith("UPDATE library_items") for sql in statements),1)
        self.assertEqual(sum(sql.startswith("SELECT ") for sql in statements),2)
        self.assertEqual(self.ok(self.api.get_library({"category":"series"}))["total"],10000)

    def test_export_and_restore_preserve_bulk_results_and_do_not_export_keys(self):
        self.add("A",status="paused");self.add("B",status="dropped")
        self.ok(self.api.change_collection(self.selection(),{"category":"series"}))
        self.ok(self.api.change_collection(self.selection(),{"status":"completed"}))
        self.api.save_api_key("omdb","fixture-only-never-export")
        archive=self.folder/"export.json";self.api._transfer_picker=lambda *args:archive
        self.ok(self.api.export_library("json"))
        self.assertNotIn("fixture-only-never-export",archive.read_text(encoding="utf-8"))
        target=self.folder/"restored";target.mkdir();api=LibraryAPI(target/"library.sqlite3",ROOT)
        api._transfer_picker=lambda *args:archive
        preview=self.ok(api.prepare_library_import("json"));self.ok(api.confirm_library_import(preview["token"],preview["revision"],True))
        self.assertTrue(all(item["category"]=="series" and item["status"]=="completed" for item in self.ok(api.get_library())["items"]))
        self.assertFalse((target/"api_keys.json").exists())
