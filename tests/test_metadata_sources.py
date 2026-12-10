import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from feinlist.api import LibraryAPI
from feinlist import game_sources
from feinlist.catalog_http import CatalogError
from feinlist.catalogs import OMDb, RAWG, TMDB
from feinlist.steam_store import SteamStore
from .metadata_fixtures import StoreHTTP
from .test_covers import png

ROOT=Path(__file__).resolve().parents[1]


class MetadataSourcesTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(dir=ROOT/".cache/tmp");self.addCleanup(self.temp.cleanup)
        self.folder=Path(self.temp.name)
        self.api=LibraryAPI(self.folder/"library.sqlite3",ROOT)
        self.api.get_library();self.http=StoreHTTP();self.api._catalog.http=self.http
        self.api._cover_manager.decoder=lambda _:{"ok":True,"width":600,"height":900}

    def ok(self,value):
        self.assertTrue(value["ok"],value);return value["data"]

    def add(self,appid="10",**fields):
        value={"title":f"Store fixture {appid}","category":"game","source_provider":"steam","source_id":appid,"status":"played",**fields}
        item=self.ok(self.api.add_item(value,True))
        with self.api._store._connection(write=True) as c:c.execute("DELETE FROM manual_edits WHERE item_id=?",(item["id"],))
        return item

    def search(self,items,provider="auto",limit=25):
        batch=self.ok(self.api.create_matching_job([item["id"] for item in items],provider,True))
        self.ok(self.api.resume_matching_job(batch["id"],limit,True))
        while True:
            value=self.ok(self.api.next_matching_work(batch["id"]))
            if not value["processed"]:return value["batch"]

    def preview(self,batch,ordinal=0):return self.ok(self.api.preview_matching_work(batch["id"],ordinal,0))

    def test_exact_appid_metadata_preview_local_cover_and_offline_reopen(self):
        item=self.add();batch=self.search([item]);p=self.preview(batch)
        self.assertEqual(len(self.http.calls),1)
        request=json.loads(self.http.calls[0][2]["params"]["input_json"])
        self.assertEqual(request["ids"],[{"appid":10}]);self.assertEqual(request["context"]["language"],"english")
        self.assertNotIn("key",request);self.assertFalse(p["title_confirmed"])
        self.assertEqual(p["candidate"]["release_year"],2011)
        self.assertEqual(p["candidate"]["description"],"A short English description.")
        self.assertEqual(p["current"],item)
        saved=self.ok(self.api.apply_matching_work(batch["id"],0,0,p["revision"],["description","release_year","source","cover"],True))["item"]
        self.assertEqual((saved["status"],saved["category"],saved["source_id"]),("played","game","10"))
        self.assertTrue(saved["has_cover"]);self.assertTrue((ROOT/saved["cover_path"]).is_file())
        self.assertEqual(len(self.http.calls),2)
        restarted=LibraryAPI(self.api._store.path,ROOT)
        with patch("feinlist.catalog_http.HTTPSClient.request",side_effect=AssertionError("Offline")):
            self.assertEqual(self.ok(restarted.get_item(item["id"])),saved)
            self.assertEqual(self.ok(restarted.get_matching_job(batch["id"]))["counts"]["applied"],1)

    def test_secondary_steam_identity_precedes_rawg_title_search(self):
        item=self.add("505",source_provider="rawg")
        with self.api._store._connection(write=True) as c:game_sources.attach(c,item["id"],"steam","620")
        self.api.save_api_key("rawg","fixture-only")
        batch=self.search([item]);self.assertEqual(batch["rows"][0]["candidates"][0]["source_id"],"620")
        self.assertTrue(all(call[0]=="steam" for call in self.http.calls))
        p=self.preview(batch);saved=self.ok(self.api.apply_matching_work(batch["id"],0,0,p["revision"],["source","release_year"],True))["item"]
        with self.api._store._connection() as c:
            self.assertEqual(game_sources.owners(c,"rawg","505"),{item["id"]})
            self.assertEqual(game_sources.owners(c,"steam","620"),{item["id"]})
        self.assertEqual(saved["source_provider"],"steam")

    def test_saved_rawg_identifier_is_used_even_when_primary_is_steam(self):
        item=self.add()
        with self.api._store._connection(write=True) as c:game_sources.attach(c,item["id"],"rawg","505")
        self.api.save_api_key("rawg","fixture-only")
        batch=self.search([item],"rawg")
        self.assertEqual(batch["counts"]["review"],1)
        self.assertEqual(len(self.http.calls),1);self.assertTrue(self.http.calls[0][1].endswith("/games/505"))

    def test_multiple_appids_require_review_without_guess_or_request(self):
        item=self.add()
        with self.api._store._connection(write=True) as c:game_sources.attach(c,item["id"],"steam","20")
        batch=self.search([item]);self.assertEqual(batch["counts"]["error"],1)
        self.assertIn("Several saved identifiers",batch["rows"][0]["message"]);self.assertEqual(self.http.calls,[])

    def test_no_appid_does_not_fall_back_to_name_search_or_require_steam_key(self):
        item=self.add(source_provider=None,source_id=None)
        batch=self.search([item],"steam")
        self.assertIn("No Steam AppID",batch["rows"][0]["message"])
        self.assertEqual(self.http.calls,[])
        options=self.ok(self.api.matching_options());self.assertTrue(options["providers"]["steam"])
        self.assertFalse((self.folder/"api_keys.json").exists())

    def test_store_alternative_title_is_explained_without_ignoring_it_or_querying(self):
        batch=self.search([self.add()]);count=len(self.http.calls)
        self.ok(self.api.retry_matching_work(batch["id"],0,"Another edition"))
        self.ok(self.api.resume_matching_job(batch["id"],1,True));batch=self.ok(self.api.next_matching_work(batch["id"]))["batch"]
        self.assertEqual(batch["counts"]["error"],1)
        self.assertIn("no title search",batch["rows"][0]["message"])
        self.assertEqual(len(self.http.calls),count)

    def test_store_id_mismatch_and_malformed_responses_never_propose_other_work(self):
        item=self.add()
        for change in ({"id":20},{"appid":20},{"item_type":1},{"name":None},{"basic_info":[]},{"release":[1]}):
            with self.subTest(change=change):
                self.http.rows["10"]=change;batch=self.search([item])
                self.assertEqual(batch["counts"]["unavailable"],1)
                self.assertEqual(self.ok(self.api.get_item(item["id"])),item)

    def test_removed_demo_beta_enhanced_and_same_titles_keep_exact_identifiers(self):
        rows=[self.add(str(i)) for i in (10,620,1030300,9999999)]
        for appid,kind in (("10",1),("620",7),("1030300",0)):
            self.http.rows[appid]={"name":"Same title" if appid!="1030300" else "Same title Enhanced Edition","type":kind}
        self.http.rows["9999999"]={"success":15,"visible":False,"appid":0,"name":""}
        batch=self.search(rows)
        self.assertEqual((batch["counts"]["review"],batch["counts"]["not_found"]),(3,1))
        self.assertEqual([batch["rows"][i]["candidates"][0]["source_id"] for i in range(3)],["10","620","1030300"])
        for i in range(3):
            p=self.preview(batch,i)
            self.ok(self.api.apply_matching_work(batch["id"],i,0,p["revision"],["title","release_year","description","source"],True))
        self.assertEqual(self.ok(self.api.get_library())["total"],4)

    def test_incomplete_metadata_and_coming_soon_do_not_invent_dates_or_genres(self):
        self.http.rows["10"]={"release":{"steam_release_date":1900000000,"is_coming_soon":True},"basic_info":{},"assets":{},"categories":{"genre_ids":[1,2]}}
        p=self.preview(self.search([self.add()]))
        self.assertEqual((p["candidate"]["release_year"],p["candidate"]["description"],p["candidate"]["genres"],p["cover_token"]),(None,"",[],None))
        self.assertFalse(p["description_confirmed"])

    def test_empty_catalog_plot_never_erases_imported_description(self):
        item=self.add(description="Existing imported description")
        self.http.rows["10"]={"basic_info":{}}
        batch=self.search([item]);p=self.preview(batch)
        saved=self.ok(self.api.apply_matching_work(batch["id"],0,0,p["revision"],["description","source"],True))["item"]
        self.assertEqual(saved["description"],item["description"])

    def test_manual_changes_and_intentional_cover_removal_are_protected(self):
        item=self.add()
        item=self.ok(self.api.update_item(item["id"],{"title":"My title","description":"My notes","release_year":1999,"genres":["My genre"],"cover_mode":"none"}))
        batch=self.search([item]);p=self.preview(batch);count=len(self.http.calls)
        self.assertFalse(self.api.apply_matching_work(batch["id"],0,0,p["revision"],["title"],True)["ok"])
        saved=self.ok(self.api.apply_matching_work(batch["id"],0,0,p["revision"],["description","release_year","genres","cover","source"],True))["item"]
        self.assertEqual(len(self.http.calls),count)
        for field in ("title","description","release_year","genres","cover_mode","status","category"):
            self.assertEqual(saved[field],item[field])

    def test_changed_game_id_links_invalidate_preview(self):
        item=self.add();batch=self.search([item]);p=self.preview(batch)
        with self.api._store._connection(write=True) as c:game_sources.attach(c,item["id"],"rawg","505")
        self.assertFalse(self.api.apply_matching_work(batch["id"],0,0,p["revision"],["description"],True)["ok"])

    def test_existing_game_source_owner_is_never_merged_or_overwritten(self):
        target=self.add();owner=self.add("20",source_provider="rawg",source_id="505")
        self.api.save_api_key("rawg","fixture-only")
        batch=self.search([target],"rawg");p=self.preview(batch)
        result=self.api.apply_matching_work(batch["id"],0,0,p["revision"],["source"],True)
        self.assertFalse(result["ok"]);self.assertEqual(self.ok(self.api.get_item(owner["id"])),owner)

    def test_pause_restart_and_skip_retain_completed_requests(self):
        items=[self.add(str(i)) for i in (10,20,30)]
        batch=self.search(items,limit=1);self.assertEqual(batch["counts"]["review"],1)
        self.ok(self.api.pause_matching_job(batch["id"]))
        restarted=LibraryAPI(self.api._store.path,ROOT);restarted._catalog.http=self.http
        self.assertEqual(len(self.http.calls),1)
        self.ok(restarted.skip_matching_work(batch["id"],1))
        self.ok(restarted.resume_matching_job(batch["id"],1,True));self.ok(restarted.next_matching_work(batch["id"]))
        self.assertEqual(len(self.http.calls),2)
        self.assertEqual(self.ok(restarted.get_matching_job(batch["id"]))["counts"]["skipped"],1)

    def test_rate_limit_and_server_errors_pause_without_hidden_rawg_fallback(self):
        items=[self.add(str(i)) for i in (10,20)]
        for code in ("rate_limited","http_503","timeout","connection"):
            with self.subTest(code=code):
                self.http.failure=CatalogError(code,"Synthetic unavailable source")
                batch=self.search(items);self.assertEqual((batch["state"],batch["counts"]["rate_limited" if code=="rate_limited" else "unavailable"],batch["counts"]["pending"]),("paused",1,1))
                self.assertEqual(self.ok(self.api.get_item(items[0]["id"])),items[0])
        self.assertTrue(all(call[0]=="steam" for call in self.http.calls))

    def test_landscape_small_and_html_covers_do_not_block_metadata(self):
        item=self.add()
        for poster in (png(300,450),png(900,600),b"<html>not a poster</html>"):
            with self.subTest(size=len(poster)):
                self.http.poster=poster;batch=self.search([item]);p=self.preview(batch)
                result=self.ok(self.api.apply_matching_work(batch["id"],0,0,p["revision"],["source","cover"],True))
                self.assertIsNone(result["item"]["cover_path"]);self.assertTrue(result["warning"])

    def test_keyless_source_checks_report_real_availability_and_revoke_on_failure(self):
        settings=self.ok(self.api.get_settings());self.assertEqual(self.http.calls,[])
        for source in ("steam_store","steam_posters"):
            self.assertFalse(settings["sources"][source]["verified"])
            self.ok(self.api.check_source(source));self.assertTrue(self.ok(self.api.get_settings())["sources"][source]["verified"])
        self.assertEqual(len(self.http.calls),3)
        self.http.failure=CatalogError("http_503","Synthetic unavailable source")
        self.assertFalse(self.api.check_source("steam_store")["ok"])
        self.assertFalse(self.ok(self.api.get_settings())["sources"]["steam_store"]["verified"])
        self.assertEqual(self.ok(self.api.get_library())["total"],0)

    def test_screen_auto_uses_saved_tmdb_id_before_configured_omdb(self):
        self.api.save_api_key("omdb","fixture-only");self.api.save_api_key("tmdb","fixture-only")
        item=self.add(source_provider="tmdb",source_id="movie:101",category="movie",status=None)
        batch=self.search([item]);self.assertEqual(batch["rows"][0]["candidates"][0]["source_id"],"movie:101")
        self.assertEqual(len(self.http.calls),1);self.assertEqual(self.http.calls[0][0],"tmdb")

    def test_catalog_detail_identity_mismatches_are_rejected(self):
        for adapter,item,response in (
            (TMDB,{"source_id":"movie:1","category":"movie"},{"id":2,"title":"Other"}),
            (RAWG,{"source_id":"1","category":"game"},{"id":2,"name":"Other"}),
            (OMDb,{"source_id":"tt1234567","category":"movie"},{"Response":"True","imdbID":"tt1234568","Title":"Other","Type":"movie"}),
            (OMDb,{"source_id":"tt1234567","category":"movie"},{"Response":"True","imdbID":"tt1234567","Title":"Other","Type":"series"})):
            with self.subTest(adapter=adapter.__name__,response=response),patch.object(self.http,"request",return_value=response):
                with self.assertRaises(CatalogError):adapter(self.http,{"tmdb_access_token":"fixture","rawg_api_key":"fixture","omdb_api_key":"fixture"}).details(item)

    def test_rawg_incomplete_row_does_not_hide_valid_search_results(self):
        rows=[{"id":1,"name":"Valid"},{"id":2},{"id":None,"name":"Broken"},{"id":3,"name":"Valid Enhanced Edition"}]
        with patch.object(self.http,"request",return_value={"results":rows}):
            result,_=RAWG(self.http,{"rawg_api_key":"fixture"}).search("game","Valid")
        self.assertEqual([row["source_id"] for row in result],["1","3"])

    def test_disabled_anilist_cannot_be_enabled_by_old_configuration_flag(self):
        (self.folder/"api_keys.json").write_text(json.dumps({"anilist_permission_granted":True}),encoding="utf-8")
        self.assertFalse(self.api._catalog._provider_status("anilist")["configured"])
        with self.assertRaises(CatalogError):self.api._catalog._adapter_provider("anilist")
        self.assertEqual(self.http.calls,[])

    def test_enriched_game_zip_restore_preserves_ids_local_cover_and_history(self):
        item=self.add();batch=self.search([item]);p=self.preview(batch)
        saved=self.ok(self.api.apply_matching_work(batch["id"],0,0,p["revision"],["description","release_year","source","cover"],True))["item"]
        self.api.save_api_key("rawg","fixture-secret-never-export")
        archive=self.folder/"export.zip";self.api._transfer_picker=lambda *args:archive
        self.ok(self.api.export_library("zip"))
        target=self.folder/"restored";target.mkdir();api=LibraryAPI(target/"library.sqlite3",ROOT)
        api._cover_manager.decoder=self.api._cover_manager.decoder;api._transfer_picker=lambda *args:archive
        preview=self.ok(api.prepare_library_import("zip"));self.ok(api.confirm_library_import(preview["token"],preview["revision"],True))
        restored=self.ok(api.get_library())["items"][0]
        for field in ("title","description","release_year","status","category","source_provider","source_id"):
            self.assertEqual(restored[field],saved[field])
        self.assertTrue(restored["has_cover"])
        self.assertTrue(self.ok(api.matching_provenance(restored["id"])))
        self.assertFalse((target/"api_keys.json").exists())
        preview=self.ok(api.prepare_library_import("zip"));self.assertEqual(preview["counts"]["selected"],0)
