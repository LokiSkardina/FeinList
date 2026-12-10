"""Collection imports use isolated libraries and never access live services."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from feinlist.api import LibraryAPI
from feinlist import collection_data
from feinlist.transfer import MAX_ITEMS

ROOT=Path(__file__).resolve().parents[1]


class CollectionImportTests(unittest.TestCase):
    def test_native_picker_filters_are_accepted_by_installed_pywebview(self):
        from webview.util import parse_file_type
        seen=[]
        class Picker:
            def create_file_dialog(inner,kind,**options):
                for value in options["file_types"]:parse_file_type(value)
                seen.append(options["file_types"])
                return None
        self.api._window=Picker()
        for kind in ("screen_csv","game_csv","text","csv","json","zip"):
            self.assertIsNone(self.api._pick_transfer_file(kind))
        self.assertEqual(len(seen),6)

    def test_imdb_title_types_do_not_require_per_row_category_fix(self):
        p=self.mapped("Title,Type,Year\nSeverance,tvSeries,2022\nA short series,tvMiniSeries,2020\nA TV movie,tvMovie,2019",dict(title=0,category=1,release_year=2),scope="screen")
        self.assertEqual([r["category"] for r in p["rows"]],["series","series","movie"])
        self.assertEqual(p["counts"]["selected"],3)

    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(dir=ROOT/".cache/tmp");self.addCleanup(self.temp.cleanup)
        self.folder=Path(self.temp.name);self.api=self.make_api("library")
        # Import code never calls a catalog, including preparation and confirmation.
        self.api._catalog._request=lambda *a,**kw:(_ for _ in ()).throw(AssertionError("Unexpected metadata request"))

    def make_api(self,name):
        folder=self.folder/name;folder.mkdir()
        api=LibraryAPI(folder/"library.sqlite3",ROOT);self.assertTrue(api.get_library()["ok"])
        return api

    def data(self,result):
        self.assertTrue(result["ok"],result)
        return result["data"]

    def mapped(self,text,mapping,scope="game",api=None,**options):
        api=api or self.api;path=self.folder/"input.csv"
        path.write_bytes(text if isinstance(text,bytes) else text.encode("utf-8"))
        api._transfer_picker=lambda *args:path
        start=self.data(api.prepare_library_import(scope+"_csv"))
        if start.get("can_map"):start=self.data(api.inspect_import_columns(start["token"]))
        self.assertEqual(start["stage"],"mapping")
        config=dict(mapping=mapping,category="movie",**options)
        return self.data(api.map_import_columns(start["token"],config))

    def save(self,p,api=None):
        return self.data((api or self.api).confirm_library_import(p["token"],p["revision"],True))

    def all(self):return self.data(self.api.get_library())["items"]

    def test_text_preview_exclusion_common_status_and_no_network(self):
        p=self.data(self.api.prepare_title_import("Portal 2\n\nHades\nPortal 2\n"))
        self.assertEqual(p["counts"]["duplicates"],1)
        self.assertIsNone(p["rows"][0]["status"])
        p=self.data(self.api.review_library_import(p["token"],0,[dict(index=1,include=False)]))
        p=self.data(self.api.bulk_library_import(p["token"],"status","paused"))
        result=self.save(p);self.assertEqual(result["added"],1)
        self.assertEqual(self.all()[0]["status"],"paused")

    def test_text_repeat_is_idempotent_and_preserves_fields(self):
        result=self.save(self.data(self.api.prepare_title_import("Hades")))
        item=self.data(self.api.update_item(result["item_ids"][0],dict(status="completed",description="My notes")))
        p=self.data(self.api.prepare_title_import("Hades"))
        self.assertEqual(p["counts"]["selected"],0)
        self.assertEqual(self.all()[0],item)

    def test_same_game_multiple_stores_one_record(self):
        p=self.mapped("title,store\nHades,Steam\nHades,GOG\nHades,Epic Games\n",dict(title=0,locations=1))
        self.assertEqual(p["counts"]["links"],2)
        result=self.save(p);self.assertEqual(result["added"],1)
        links=self.data(self.api.item_collection(result["item_ids"][0]))
        self.assertEqual(set(links["locations"]),{"Steam","GOG","Epic Games"})
        self.assertIsNone(self.all()[0]["status"])

    def test_existing_title_needs_explicit_link_preserves_record(self):
        item=self.data(self.api.add_item(dict(category="game",title="Hades",status="completed",description="Private notes",cover_mode="none")))
        p=self.mapped("Name,Store\nHades,GOG\n",dict(title=0,locations=1))
        self.assertEqual(p["counts"]["selected"],0)
        p=self.data(self.api.bulk_library_import(p["token"],"link_titles",True))
        result=self.save(p);self.assertEqual((result["added"],result["linked"]),(0,1))
        self.assertEqual(self.all()[0],item)

    def test_trusted_id_links_existing_different_title(self):
        item=self.data(self.api.add_item(dict(category="game",title="User title",source_provider="steam",source_id="620",status="paused")))
        p=self.mapped("Name,AppID,Store\nPortal 2,620,GOG\n",dict(title=0,source_id=1,locations=2),id_type="steam")
        self.assertEqual(p["rows"][0]["link_id"],item["id"])
        self.save(p);self.assertEqual(self.all()[0],item)
        p=self.mapped("Name,AppID,Store\nPortal 2,620,GOG\n",dict(title=0,source_id=1,locations=2),id_type="steam")
        self.assertEqual(p["counts"]["selected"],0)

    def test_different_edition_ids_not_combined(self):
        p=self.mapped("Name,AppID,Store\nEdition,11,Steam\nEdition,12,Steam\n",dict(title=0,source_id=1,locations=2),id_type="steam")
        self.assertEqual(self.save(p)["added"],2)

    def test_conflicting_id_cannot_be_linked_by_title(self):
        self.data(self.api.add_item(dict(category="game",title="Edition",source_provider="steam",source_id="11")))
        p=self.mapped("Name,AppID\nEdition,12\n",dict(title=0,source_id=1),id_type="steam")
        self.assertEqual(p["rows"][0]["matches"],[])
        result=self.api.review_library_import(p["token"],0,[dict(index=0,link_id=1)])
        self.assertFalse(result["ok"])

    def test_galaxy_profile_quoted_lists_and_dates(self):
        text='title,originalTitle,platformList,releaseDate,gameMins\n"A, B",Original,"[\'steam\', \'gog\']",2019-04-12,999\n'
        p=self.mapped(text,dict(title=0,original_title=1,locations=2,release_year=3))
        self.assertEqual(p["rows"][0]["release_year"],2019)
        result=self.save(p);item=self.all()[0]
        self.assertEqual(item["original_title"],"Original");self.assertIsNone(item["status"])
        self.assertEqual(set(self.data(self.api.item_collection(result["item_ids"][0]))["locations"]),{"Steam","GOG"})

    def test_tsv_utf16_and_cp1251(self):
        for encoding in ("utf-16","cp1251"):
            with self.subTest(encoding=encoding):
                api=self.make_api(encoding)
                p=self.mapped("Title\tYear\nИгра\t2020\n".encode(encoding),dict(title=0,release_year=1),api=api,encoding=encoding)
                self.assertEqual(p["rows"][0]["title"],"Игра")

    def test_bad_initial_encoding_can_be_corrected(self):
        path=self.folder/"legacy.csv";path.write_bytes("Name;Year\nИгра;2020".encode("cp1251"))
        self.api._transfer_picker=lambda *a:path
        p=self.data(self.api.prepare_library_import("game_csv"));self.assertTrue(p["error"])
        p=self.data(self.api.inspect_import_columns(p["token"],dict(encoding="cp1251",delimiter=";")))
        self.assertEqual(p["sample"][0][0],"Игра")

    def test_status_requires_explicit_meanings(self):
        path=self.folder/"status.csv";path.write_text("Name,State\nGame,Owned\n",encoding="utf-8")
        self.api._transfer_picker=lambda *a:path
        p=self.data(self.api.prepare_library_import("game_csv"))
        values=self.data(self.api.inspect_import_columns(p["token"],None,1))
        self.assertEqual(values["status_values"],["Owned"])
        config=dict(mapping=dict(title=0,status=1))
        self.assertFalse(self.api.map_import_columns(p["token"],config)["ok"])
        config["status_map"]={"Owned":None}
        p=self.data(self.api.map_import_columns(p["token"],config));self.assertIsNone(p["rows"][0]["status"])

    def test_invalid_id_rejected_without_changes(self):
        for value in ("https://example.com", "123", "tt1234567?apikey=secret"):
            with self.subTest(value=value):
                path=self.folder/"ids.csv";path.write_text("Title,ID\nMovie,"+value,encoding="utf-8");self.api._transfer_picker=lambda *a:path
                p=self.data(self.api.prepare_library_import("screen_csv"))
                self.assertFalse(self.api.map_import_columns(p["token"],dict(mapping=dict(title=0,source_id=1),id_type="omdb"))["ok"])
        self.assertEqual(self.all(),[])

    def test_screen_category_and_imdb_id_preserved_for_matching(self):
        p=self.mapped("Title,Original,Year,Type,IMDb\nLocal,Original,2020,series,tt1234567",dict(title=0,original_title=1,release_year=2,category=3,source_id=4),scope="screen",id_type="omdb")
        result=self.save(p);item=self.all()[0]
        self.assertEqual(item["category"],"series")
        self.assertEqual(self.api._matching._identifiers(item,"omdb"),{"tt1234567"})
        self.assertEqual(item["source_provider"],"collection_csv")

    def test_json_zip_roundtrip_associations(self):
        p=self.mapped("Title,Store,AppID\nPortal,Steam;GOG,400",dict(title=0,locations=1,source_id=2),id_type="steam")
        self.save(p)
        for kind in ("json","zip"):
            api=self.make_api(kind);path=self.folder/("backup."+kind)
            self.api._transfer.export(path,kind)
            p=api._transfer.prepare(path,kind);result=api._transfer.commit(p["token"],p["revision"],True)
            self.assertEqual(set(self.data(api.item_collection(result["item_ids"][0]))["locations"]),{"Steam","GOG"})

    def test_category_edit_preserves_imported_game_links(self):
        preview = self.mapped("Title,Store,AppID\nPortal,Steam,400", dict(title=0, locations=1, source_id=2), id_type="steam")
        item_id = self.save(preview)["item_ids"][0]
        before = self.all()[0]
        links = self.data(self.api.item_collection(item_id))

        failed = self.api.update_item(item_id, {"category": "movie", "title": "Changed title"})
        self.assertEqual(failed["error"]["code"], "validation")
        self.assertIn("collection links", failed["error"]["message"])
        self.assertEqual(self.all()[0], before)
        self.assertEqual(self.data(self.api.item_collection(item_id)), links)

        path = self.folder / "unchanged.zip"
        self.api._transfer.export(path, "zip")
        restored = self.make_api("unchanged")
        result = self.save(restored._transfer.prepare(path, "zip"), restored)
        self.assertEqual(self.data(restored.item_collection(result["item_ids"][0])), links)

    def test_legacy_category_edit_allows_backup_and_restore(self):
        preview = self.mapped("Title,Store,AppID\nPortal,Steam,400", dict(title=0, locations=1, source_id=2), id_type="steam")
        item_id = self.save(preview)["item_ids"][0]
        self.data(self.api.update_item(item_id, {"description": "Keep my notes"}))
        with self.api._store._connection(write=True) as connection:
            # Reproduce the row left behind by an old editor.
            connection.execute("UPDATE library_items SET category='movie' WHERE id=?", (item_id,))
            collection_data.attach(connection, item_id, {"identifiers": [{"provider": "omdb", "source_id": "tt1234567"}]})
        old_links = self.data(self.api.item_collection(item_id))
        valid_links = {"locations": [], "identifiers": [{"provider": "omdb", "source_id": "tt1234567"}]}

        archives = []
        old_path = self.folder / "old.zip"
        manifest, images, missing = self.api._transfer.snapshot()
        manifest["items"][0]["collection"] = old_links
        self.api._transfer.write_snapshot(old_path, "zip", manifest, images, missing)
        archives.append(old_path)

        manual_path = self.folder / "manual.zip"
        self.api._transfer.export(manual_path, "zip")
        archives.append(manual_path)

        auto_path = self.folder / "automatic"
        auto_path.mkdir()
        backups = self.api._automatic_backups
        backups.configure(folder=auto_path)
        self.assertTrue(backups.check(force=True), backups.status())
        archives.append(next(auto_path.glob("*.zip")))

        for index, path in enumerate(archives):
            with self.subTest(archive=path.name):
                restored = self.make_api(f"restored-{index}")
                result = self.save(restored._transfer.prepare(path, "zip"), restored)
                restored_id = result["item_ids"][0]
                item = self.data(restored.get_library())["items"][0]
                self.assertEqual((item["category"], item["title"], item["description"]), ("movie", "Portal", "Keep my notes"))
                self.assertEqual(self.data(restored.item_collection(restored_id)), valid_links)
        self.assertEqual(self.data(self.api.item_collection(item_id)), old_links)

    def test_concurrent_library_change_requires_refresh(self):
        p=self.data(self.api.prepare_title_import("Game"))
        self.data(self.api.add_item(dict(category="game",title="Another")))
        self.assertFalse(self.api.confirm_library_import(p["token"],p["revision"],True)["ok"])
        self.assertEqual(len(self.all()),1)

    def test_failure_rolls_back_all_new_items_and_associations(self):
        p=self.mapped("Title,Store\nOne,Steam\nTwo,GOG",dict(title=0,locations=1))
        original=collection_data.attach;calls=[]
        def fail(*args):
            calls.append(1)
            if len(calls)==2:raise RuntimeError("Injected transaction failure")
            return original(*args)
        with self.assertLogs(level="ERROR"),patch.object(collection_data,"attach",fail):self.assertFalse(self.api.confirm_library_import(p["token"],p["revision"],True)["ok"])
        self.assertEqual(self.all(),[])

    def test_text_file_uses_same_preview(self):
        path=self.folder/"games.txt";path.write_text("One\nTwo",encoding="utf-8");self.api._transfer_picker=lambda *a:path
        p=self.data(self.api.prepare_library_import("text"));self.assertEqual(p["total"],2)
        self.assertEqual(self.save(p)["added"],2)

    def test_pagination_and_mapping_profiles(self):
        p=self.data(self.api.prepare_title_import("\n".join(f"Game {i}" for i in range(123))))
        self.assertEqual(p["pages"],3)
        p=self.data(self.api.review_library_import(p["token"],2));self.assertEqual(len(p["rows"]),23)
        self.assertEqual(self.save(p)["added"],123)

    def test_same_external_id_different_titles_in_batch(self):
        p=self.mapped("Title,AppID,Store\nPortal,400,Steam\nMy Portal,400,GOG",dict(title=0,source_id=1,locations=2),id_type="steam")
        self.assertEqual(self.save(p)["added"],1)

    def test_excluding_group_parent_promotes_next_row(self):
        p=self.mapped("Title,Store\nGame,Steam\nGame,GOG",dict(title=0,locations=1))
        p=self.data(self.api.review_library_import(p["token"],0,[dict(index=0,include=False)]))
        self.assertIsNone(p["rows"][1]["batch_link"])
        result=self.save(p)
        self.assertEqual(self.data(self.api.item_collection(result["item_ids"][0]))["locations"],["GOG"])

    def test_ambiguous_existing_titles_not_bulk_linked(self):
        for year in (2000,2020):self.data(self.api.add_item(dict(title="Same name",category="game",release_year=year)))
        p=self.mapped("Title,Store\nSame name,GOG",dict(title=0,locations=1))
        self.assertEqual(p["rows"][0]["match_count"],2)
        p=self.data(self.api.bulk_library_import(p["token"],"link_titles",True))
        self.assertEqual(p["counts"]["selected"],0)

    def test_unknown_screen_category_can_be_resolved(self):
        p=self.mapped("Title,Type\nA work,unknown",dict(title=0,category=1),scope="screen")
        self.assertEqual(p["rows"][0]["state"],"unresolved")
        p=self.data(self.api.review_library_import(p["token"],0,[dict(index=0,category="cartoon")]))
        self.assertEqual(self.save(p)["added"],1)
        self.assertEqual(self.all()[0]["category"],"cartoon")

    def test_old_v3_backup_still_imports(self):
        self.data(self.api.add_item(dict(title="Old backup",category="movie")))
        manifest=self.api._transfer.snapshot(False)[0];manifest["version"]=3
        target=self.make_api("v3");path=self.folder/"v3.json";path.write_text(json.dumps(manifest),encoding="utf-8")
        p=target._transfer.prepare(path,"json")
        self.assertEqual(target._transfer.commit(p["token"],p["revision"],True)["added"],1)

    def test_ownership_change_invalidates_preview_without_changing_work(self):
        item=self.data(self.api.add_item(dict(title="Existing",category="game")))
        p=self.data(self.api.prepare_title_import("New work"))
        with self.api._store._connection(write=True) as connection:collection_data.attach(connection,item["id"],dict(locations=["GOG"]))
        self.assertFalse(self.api.confirm_library_import(p["token"],p["revision"],True)["ok"])
        self.assertEqual(self.all(),[item])

    def test_playnite_profile_does_not_guess_internal_id_or_status(self):
        path=self.folder/"playnite.csv";path.write_text("Name,Source,ReleaseDate,CompletionStatus,GameId,Id\nGame,Steam,2020-01-01,Finished,local,uuid",encoding="utf-8")
        self.api._transfer_picker=lambda *a:path
        p=self.data(self.api.prepare_library_import("game_csv"))
        self.assertIn("Playnite",p["info"]["profile"])
        self.assertEqual(p["counts"]["selected"],1)
        self.assertIsNone(p["rows"][0]["status"])
        p=self.data(self.api.inspect_import_columns(p["token"]))
        self.assertIsNone(p["mapping"]["source_id"]);self.assertIsNone(p["mapping"]["status"])

    def test_known_imdb_file_skips_mapping_retains_ids_and_can_go_back(self):
        path=self.folder/"imdb.csv";path.write_text("Const,Title,Original Title,Title Type,Year\ntt11280740,Severance,Severance,tvSeries,2022",encoding="utf-8")
        self.api._transfer_picker=lambda *a:path
        p=self.data(self.api.prepare_library_import("screen_csv"))
        self.assertEqual(p["info"]["profile"],"IMDb");self.assertEqual(p["rows"][0]["category"],"series")
        self.assertEqual(p["rows"][0]["collection"]["identifiers"],[dict(provider="omdb",source_id="tt11280740")])
        back=self.data(self.api.inspect_import_columns(p["token"]));self.assertEqual(back["config"]["id_type"],"omdb")
        p=self.data(self.api.map_import_columns(back["token"],back["config"]))
        result=self.save(p);self.assertEqual(result["added"],1)
        self.assertEqual(self.data(self.api.prepare_library_import("screen_csv"))["counts"]["selected"],0)

    def test_unified_screen_action_uses_existing_kinopoisk_parser(self):
        from tests.test_importers import csv_fixture
        path=self.folder/"kino.csv";path.write_bytes(csv_fixture([dict(Title="Animation",Type="Мультфильм",Genres="аниме",Year="2001")]))
        self.api._transfer_picker=lambda *a:path
        p=self.data(self.api.prepare_library_import("screen_csv"))
        self.assertEqual(p["info"]["profile"],"Kinopoisk");self.assertEqual(p["rows"][0]["category"],"anime")
        self.assertEqual(p["rows"][0]["genres"],["аниме"])
        self.save(p)
        self.assertEqual(self.data(self.api.prepare_library_import("csv"))["counts"]["selected"],0)

    def test_back_to_columns_keeps_encoding_and_preview_choices(self):
        p=self.mapped("Title,Store\nИгра,Steam\nДругая,GOG".encode("cp1251"),dict(title=0,locations=1),encoding="cp1251")
        p=self.data(self.api.review_library_import(p["token"],0,[dict(index=1,include=False),dict(index=0,status="paused")]))
        back=self.data(self.api.inspect_import_columns(p["token"]))
        self.assertEqual(back["options"]["encoding"],"cp1251")
        again=self.data(self.api.map_import_columns(p["token"],back["config"]))
        self.assertFalse(again["rows"][1]["include"]);self.assertEqual(again["rows"][0]["status"],"paused")

    def test_malformed_csv_and_executable_list_are_rejected(self):
        for text in ('Title,Store\nGame,"unterminated', 'Title,Store\nGame,"[__import__(\'os\').getcwd()]"'):
            path=self.folder/"bad.csv";path.write_text(text,encoding="utf-8");self.api._transfer_picker=lambda *a:path
            p=self.data(self.api.prepare_library_import("game_csv"))
            self.assertFalse(self.api.map_import_columns(p["token"],dict(mapping=dict(title=0,locations=1)))["ok"])
        self.assertEqual(self.all(),[])

    def test_conflicting_file_statuses_wait_for_common_status(self):
        p=self.mapped("Title,Store,State\nGame,Steam,Done\nGame,GOG,Later",dict(title=0,locations=1,status=2),status_map={"Done":"completed","Later":"paused"})
        self.assertEqual(p["rows"][1]["state"],"review")
        self.assertFalse(p["rows"][1]["include"])
        p=self.data(self.api.bulk_library_import(p["token"],"status",None))
        self.assertEqual(p["counts"]["new"],1)
        self.assertEqual(p["counts"]["links"],1)
        self.assertEqual(self.save(p)["added"],1)

    def test_user_can_explicitly_separate_same_title_batch_rows(self):
        p=self.mapped("Title,Store\nGame,Steam\nGame,GOG",dict(title=0,locations=1))
        p=self.data(self.api.review_library_import(p["token"],0,[dict(index=1,link_id=None)]))
        self.assertIsNone(p["rows"][1]["batch_link"])
        self.assertEqual(self.save(p)["added"],2)

    def test_legacy_additional_steam_id_blocks_wrong_edition_link(self):
        from feinlist import game_sources
        item=self.data(self.api.add_item(dict(title="Edition",category="game",source_provider="rawg",source_id="99")))
        with self.api._store._connection(write=True) as connection:game_sources.attach(connection,item["id"],"steam","11")
        p=self.mapped("Title,AppID,Store\nEdition,12,GOG",dict(title=0,source_id=1,locations=2),id_type="steam")
        self.assertEqual(p["rows"][0]["matches"],[])


if __name__=="__main__":unittest.main()
