"""Isolated fill-only queue tests. Public AppIDs are fixture identifiers only."""
import base64
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from feinlist.api import LibraryAPI
from feinlist.catalog_http import CatalogError
from feinlist.catalogs import source_url, TMDB, RAWG
from feinlist.enrichment import english_description
from feinlist import game_sources
from tests.metadata_fixtures import StoreHTTP
from tests.test_covers import png

ROOT=Path(__file__).resolve().parents[1]
ENGLISH="A young explorer travels through the mountains with her friends and discovers their forgotten history."


def candidate(provider="tmdb",number="movie:51",title="A Verified Film",year=2001,category="movie",**extra):
    return dict(category=category,title=title,original_title=title,release_year=year,description=ENGLISH,genres=["Adventure"],
                source_provider=provider,source_id=number,source_url=source_url(provider,number),type_label="Fixture work",
                _kind="movie" if category=="movie" else "game" if category=="game" else "tv",_image=None,_thumbnail=None,
                _search_complete=True,_description_confirmed=True,**extra)


class Adapter:
    def __init__(self,rows):self.rows=rows;self.calls=[];self.linked=[];self.found=[]
    def search(self,category,query,**kwargs):
        self.calls.append(("search",query));return [dict(r) for r in self.rows],None
    def details(self,item):
        self.calls.append(("details",item["source_id"]))
        return next(dict(row) for row in self.rows if row["source_id"]==item["source_id"])
    def steam_ids(self,item):self.calls.append(("stores",item["source_id"]));return self.linked
    def find_imdb(self,identifier,category):self.calls.append(("find",identifier));return self.found


class EnrichmentFixture(unittest.TestCase):
    def setUp(self):
        (ROOT/".cache/tmp").mkdir(parents=True,exist_ok=True)
        self.temp=tempfile.TemporaryDirectory(dir=ROOT/".cache/tmp");self.addCleanup(self.temp.cleanup)
        self.folder=Path(self.temp.name);self.api=LibraryAPI(self.folder/"library.sqlite3",ROOT)
        self.ok(self.api.get_library());self.http=StoreHTTP();self.api._catalog.http=self.http
        self.api._cover_manager.decoder=lambda url:dict(ok=True,width=600,height=900)
        self.adapters={};self.original_adapter=self.api._catalog._adapter_provider
        self.api._catalog._adapter_provider=lambda name:self.adapters.get(name) or self.original_adapter(name)

    def ok(self,response):
        self.assertTrue(response["ok"],response);return response["data"]

    def game(self,appid="620",**fields):
        self.http.rows[appid]={"name":"Saved game "+appid,"basic_info":{"short_description":ENGLISH}}
        return self.ok(self.api.add_item(dict(category="game",title="Saved game "+appid,source_provider="steam",source_id=appid,source_url=source_url("steam",appid),status="paused",**fields)))

    def screen(self,**fields):
        values=dict(category="movie",title="A Verified Film",release_year=2001,status="completed");values.update(fields)
        item=self.ok(self.api.add_item(values))
        # Imported fields have no manual markers. Explicit edits below do.
        with self.api._store._connection(write=True) as c:c.execute("DELETE FROM manual_edits WHERE item_id=?",(item["id"],))
        return item

    def provider(self,name,rows):
        self.ok(self.api.save_api_key(name,"fixture-only"));self.adapters[name]=Adapter(rows);return self.adapters[name]

    def create(self,items):return self.ok(self.api.create_enrichment_job([item["id"] for item in items],True))

    def run_job(self,job,limit=20000):
        job=self.ok(self.api.resume_matching_job(job["id"],limit,True))
        while job["state"]=="active":
            result=self.ok(self.api.next_matching_work(job["id"]));job=result["batch"]
            if not result["processed"]:break
        return job

class EnrichmentTests(EnrichmentFixture):
    def test_five_steam_appids_fill_independently_without_keys_or_title_changes(self):
        items=[self.game(str(appid)) for appid in (10,620,570,730,1030300)]
        job=self.create(items);self.assertEqual(self.http.calls,[]);self.assertEqual(job["requestable"],5)
        self.assertEqual(job["sources"],{"steam":5});self.assertEqual(job["missing_fields"]["cover"],5)
        job=self.run_job(job);self.assertEqual(job["counts"]["enriched"],5)
        for item in items:
            saved=self.ok(self.api.get_item(item["id"]))
            for name in ("title","category","status","source_provider","source_id"):self.assertEqual(saved[name],item[name])
            self.assertEqual(saved["description"],ENGLISH);self.assertEqual(saved["release_year"],2011);self.assertTrue(saved["has_cover"])
        calls=len(self.http.calls);self.run_job(job);self.assertEqual(len(self.http.calls),calls)
        job2=self.create(items);self.assertEqual(job2["counts"]["not_supplied"],5)
        self.run_job(job2);self.assertEqual(len(self.http.calls),calls)

    def test_missing_description_still_saves_year_and_poster(self):
        item=self.game();self.http.rows["620"]["basic_info"]={}
        job=self.run_job(self.create([item]));saved=self.ok(self.api.get_item(item["id"]))
        self.assertTrue(saved["has_cover"]);self.assertEqual(saved["release_year"],2011)
        self.assertEqual(saved["description"],"");self.assertIn("description",job["rows"][0]["message"])

    def test_no_vertical_poster_and_invalid_image_do_not_block_other_metadata(self):
        for poster in (png(300,450),png(900,600),b"<html>broken</html>"):
            with self.subTest(size=len(poster)):
                item=self.game(str(100+len(self.http.calls)));self.http.poster=poster
                job=self.run_job(self.create([item]));saved=self.ok(self.api.get_item(item["id"]))
                self.assertFalse(saved["has_cover"]);self.assertEqual(saved["description"],ENGLISH)
                self.assertEqual(job["counts"]["download_error"],1)

    def test_no_poster_url_is_reported_as_not_supplied(self):
        item=self.game();self.http.rows["620"]["assets"]={}
        job=self.run_job(self.create([item]));self.assertEqual(job["counts"]["enriched"],1)
        self.assertIn("poster",job["rows"][0]["message"])
        self.assertEqual(sum(bool(call[2].get("image")) for call in self.http.calls),0)

    def test_separate_editions_with_same_name_are_not_merged(self):
        left=self.game("10");right=self.game("20")
        self.ok(self.api.update_item(left["id"],{"title":"Same game"}))
        self.ok(self.api.update_item(right["id"],{"title":"Same game"},True))
        self.http.rows["10"]["name"]=self.http.rows["20"]["name"]="Same game"
        job=self.run_job(self.create([left,right]));self.assertEqual(job["counts"]["enriched"],2)
        self.assertEqual(self.ok(self.api.get_library())["total"],2)
        self.assertEqual([self.ok(self.api.get_item(x["id"]))["source_id"] for x in (left,right)],["10","20"])

    def test_primary_and_secondary_steam_ids_require_review_without_any_guess(self):
        item=self.game()
        with self.api._store._connection(write=True) as c:game_sources.attach(c,item["id"],"steam","999")
        job=self.create([item]);self.assertEqual(job["counts"]["review"],1)
        self.assertIn("Several Steam AppIDs",job["rows"][0]["message"])
        self.run_job(job);self.assertEqual(self.http.calls,[])

    def test_manual_values_intentional_empty_fields_and_cover_removal_are_preserved(self):
        item=self.game(description="Manual notes",genres=["Mine"],release_year=1998)
        item=self.ok(self.api.update_item(item["id"],dict(description="",genres=[],release_year=None,cover_mode="none")))
        job=self.run_job(self.create([item]));self.assertEqual(job["counts"]["filled"],1)
        self.assertEqual(self.ok(self.api.get_item(item["id"])),item);self.assertEqual(self.http.calls,[])

    def test_user_cover_is_not_requested_or_replaced(self):
        item=self.game();self.ok(self.api.update_item(item["id"],{"cover_mode":"user"}))
        job=self.run_job(self.create([item]));saved=self.ok(self.api.get_item(item["id"]))
        self.assertEqual(saved["cover_mode"],"user");self.assertFalse(any(c[2].get("image") for c in self.http.calls))

    def test_changed_after_check_is_not_silently_refreshed(self):
        item=self.game();job=self.create([item]);changed=self.ok(self.api.set_status(item["id"],"completed"))
        job=self.run_job(job);self.assertEqual(job["counts"]["review"],1)
        self.assertEqual(self.ok(self.api.get_item(item["id"])),changed);self.assertEqual(self.http.calls,[])
        self.ok(self.api.retry_matching_work(job["id"],0));job=self.run_job(job)
        self.assertEqual(job["counts"]["enriched"],1)

    def test_change_during_download_preserves_all_user_fields(self):
        item=self.game();original=self.http.request
        def request(provider,url,**kwargs):
            result=original(provider,url,**kwargs)
            if kwargs.get("image"):self.api.set_status(item["id"],"completed")
            return result
        self.http.request=request
        job=self.run_job(self.create([item]));saved=self.ok(self.api.get_item(item["id"]))
        self.assertEqual(job["counts"]["review"],1);self.assertEqual(saved["status"],"completed")
        self.assertEqual(saved["description"],"");self.assertFalse(saved["has_cover"])

    def test_missing_screen_keys_are_an_offline_result(self):
        item=self.screen(title="Русское название")
        job=self.create([item]);self.assertEqual(job["counts"]["not_configured"],1)
        self.assertIn("not configured",job["rows"][0]["message"]);self.assertEqual(self.http.calls,[])
        self.assertEqual(self.ok(self.api.get_item(item["id"])),item)

    def test_rate_limit_pauses_and_explicit_retry_keeps_completed_work(self):
        items=[self.game("10"),self.game("20")];job=self.create(items)
        self.http.failure=CatalogError("rate_limited","Synthetic request limit",60)
        job=self.run_job(job);self.assertEqual((job["counts"]["rate_limited"],job["counts"]["pending"]),(1,1))
        calls=len(self.http.calls);self.assertFalse(self.ok(self.api.next_matching_work(job["id"]))["processed"])
        self.assertEqual(len(self.http.calls),calls)
        self.http.failure=None;self.ok(self.api.retry_matching_errors(job["id"]))
        job=self.run_job(job);self.assertEqual(job["counts"]["enriched"],2)

    def test_cover_rate_limit_saves_text_then_retries_only_the_cover(self):
        item=self.game();original=self.http.request;blocked=True
        def request(provider,url,**kwargs):
            if kwargs.get("image") and blocked:raise CatalogError("rate_limited","Synthetic image quota",60)
            return original(provider,url,**kwargs)
        self.http.request=request;job=self.run_job(self.create([item]))
        self.assertEqual(job["counts"]["rate_limited"],1);self.assertEqual(self.ok(self.api.get_item(item["id"]))["description"],ENGLISH)
        blocked=False;self.ok(self.api.retry_matching_errors(job["id"]))
        job=self.run_job(job);self.assertEqual(job["counts"]["enriched"],1)
        self.assertEqual(sum(not call[2].get("image") for call in self.http.calls),1)

    def test_stop_and_restart_recover_running_row_from_cached_details(self):
        item=self.game();job=self.create([item]);self.ok(self.api.resume_matching_job(job["id"],1,True))
        original=self.http.request;stopped=False
        def request(provider,url,**kwargs):
            nonlocal stopped
            if kwargs.get("image") and not stopped:
                stopped=True;self.api.pause_matching_job(job["id"])
                raise CatalogError("cancelled","Stopped")
            return original(provider,url,**kwargs)
        self.http.request=request;job=self.ok(self.api.next_matching_work(job["id"]))["batch"]
        self.assertEqual(job["counts"]["pending"],1)
        restarted=LibraryAPI(self.api._store.path,ROOT);restarted._catalog.http=self.http
        restarted._cover_manager.decoder=self.api._cover_manager.decoder
        self.api=restarted
        # Also model a process exiting while a row is running.
        with self.api._store._connection(write=True) as c:c.execute("UPDATE matching_work SET state='running' WHERE job_id=?",(job["id"],))
        job=self.run_job(job);self.assertEqual(job["counts"]["enriched"],1)
        self.assertEqual(sum(not call[2].get("image") for call in self.http.calls),1)

    def test_exact_screen_id_fills_english_text_and_preserves_russian_title(self):
        self.provider("tmdb",[candidate(_aliases=["Русское название"])]);item=self.screen(title="Русское название",source_provider="tmdb",source_id="movie:51")
        job=self.run_job(self.create([item]));saved=self.ok(self.api.get_item(item["id"]))
        self.assertEqual(job["counts"]["enriched"],1);self.assertEqual(saved["title"],item["title"])
        self.assertEqual(saved["description"],ENGLISH);self.assertEqual(self.adapters["tmdb"].calls,[("details","movie:51")])

    def test_translated_russian_alias_year_and_type_allow_conservative_auto_match(self):
        self.provider("tmdb",[candidate(_aliases=["Русское название"])])
        item=self.screen(title="Русское название")
        job=self.run_job(self.create([item]));self.assertEqual(job["counts"]["enriched"],1)
        self.assertEqual(self.ok(self.api.get_item(item["id"]))["title"],"Русское название")

    def test_real_csv_import_enrichment_and_reimport_keep_the_import_identity(self):
        from tests.test_importers import csv_fixture
        path=self.folder/"source.csv"
        path.write_bytes(csv_fixture([{"Title":"Русское название","Original Title":"A Verified Film","Year":"2001","Type":"Фильм"}]))
        self.api._transfer_picker=lambda *_:path
        imported=self.ok(self.api.prepare_library_import("csv"));result=self.ok(self.api.confirm_library_import(imported["token"],imported["revision"],True))
        item=self.ok(self.api.get_item(result["item_ids"][0]));self.assertEqual(item["source_provider"],"kinopoisk_csv")
        self.provider("tmdb",[candidate(_aliases=["Русское название"])])
        batch=self.run_job(self.create([item]));saved=self.ok(self.api.get_item(item["id"]))
        self.assertEqual(batch["counts"]["enriched"],1);self.assertEqual(saved["title"],"A Verified Film")
        self.assertEqual((saved["description"],saved["source_provider"],saved["source_id"]),(ENGLISH,"tmdb","movie:51"))
        self.assertTrue(any(old["source_provider"]=="kinopoisk_csv" for old in self.ok(self.api.matching_provenance(item["id"]))))
        preview=self.ok(self.api.prepare_library_import("csv"));self.assertEqual(preview["counts"]["selected"],0)

    def test_anime_international_original_title_and_verified_animation_type(self):
        self.provider("tmdb",[candidate(number="tv:51",title="International Anime",category="anime",_animation=True,_japanese=True)])
        item=self.screen(title="Аниме",original_title="International Anime",category="anime")
        job=self.run_job(self.create([item]));self.assertEqual(job["counts"]["enriched"],1)
        self.assertEqual(self.ok(self.api.get_item(item["id"]))["original_title"],"International Anime")

    def test_ambiguous_missing_year_truncated_and_wrong_type_require_review(self):
        cases=[([candidate(),candidate(number="movie:52")],{}),([candidate()],{"release_year":None}),
               ([{**candidate(),"_search_complete":False}],{}),([candidate(category="series",number="tv:51")],{})]
        for rows,fields in cases:
            with self.subTest(fields=fields,rows=len(rows)):
                self.provider("tmdb",rows);item=self.screen(title="A Verified Film "+str(self.ok(self.api.get_library())["total"]),**fields)
                self.ok(self.api.update_item(item["id"],{"original_title":"A Verified Film"}))
                item=self.ok(self.api.get_item(item["id"]))
                job=self.run_job(self.create([item]));self.assertEqual(job["counts"]["review"],1)
                self.assertEqual(self.ok(self.api.get_item(item["id"])),item)

    def test_foreign_description_goes_to_review_while_independent_year_is_saved(self):
        row=candidate();row["description"]="Это описание на русском языке, его нельзя массово сохранить как английское."
        self.provider("tmdb",[row]);item=self.screen(release_year=None,source_provider="tmdb",source_id="movie:51")
        job=self.run_job(self.create([item]));saved=self.ok(self.api.get_item(item["id"]))
        self.assertEqual(job["counts"]["review"],1);self.assertEqual(saved["description"],"")
        self.assertEqual(saved["release_year"],2001)
        p=self.ok(self.api.preview_matching_work(job["id"],0,0));self.assertEqual(p["current"]["release_year"],2001)

    def test_tmdb_imdb_cross_reference_allows_omdb_fill_without_title_search(self):
        row=candidate(_imdb_id="tt1234567");row["description"]=""
        self.provider("tmdb",[row]);omdb=self.provider("omdb",[candidate(provider="omdb",number="tt1234567")])
        item=self.screen(source_provider="tmdb",source_id="movie:51")
        job=self.run_job(self.create([item]));saved=self.ok(self.api.get_item(item["id"]))
        self.assertEqual(job["counts"]["enriched"],1);self.assertEqual(saved["description"],ENGLISH)
        self.assertEqual(saved["source_provider"],"tmdb");self.assertEqual(omdb.calls,[("details","tt1234567")])

    def test_linked_rawg_edition_requires_exact_steam_store_link(self):
        row=candidate(provider="rawg",number="99",category="game",title="Saved game 620");rawg=self.provider("rawg",[row])
        item=self.game();self.http.rows["620"]["basic_info"]={}
        with self.api._store._connection(write=True) as c:game_sources.attach(c,item["id"],"rawg","99")
        rawg.linked=["620"]
        job=self.run_job(self.create([item]));saved=self.ok(self.api.get_item(item["id"]))
        self.assertEqual(saved["description"],ENGLISH);self.assertEqual(saved["genres"],["Adventure"])
        self.assertEqual(saved["source_id"],"620");self.assertFalse(any(call[0]=="search" for call in rawg.calls))
        self.assertEqual(job["counts"]["enriched"],1)

    def test_rawg_other_edition_does_not_fill_missing_steam_description(self):
        rawg=self.provider("rawg",[candidate(provider="rawg",number="99",category="game")]);rawg.linked=["999"]
        item=self.game();self.http.rows["620"]["basic_info"]={}
        with self.api._store._connection(write=True) as c:game_sources.attach(c,item["id"],"rawg","99")
        job=self.run_job(self.create([item]));self.assertEqual(job["counts"]["review"],1)
        self.assertEqual(self.ok(self.api.get_item(item["id"]))["description"],"")

    def test_deleted_record_is_not_recreated(self):
        item=self.game();job=self.create([item]);self.ok(self.api.delete_item(item["id"],True))
        job=self.run_job(job);self.assertEqual(job["counts"]["skipped"],1);self.assertEqual(self.ok(self.api.get_library())["total"],0)

    def test_duplicate_source_is_reviewed_without_merge(self):
        self.provider("tmdb",[candidate()]);owner=self.screen(title="Other owned record",source_provider="tmdb",source_id="movie:51")
        item=self.screen();job=self.run_job(self.create([item]))
        self.assertEqual(job["counts"]["review"],1);self.assertEqual(self.ok(self.api.get_item(item["id"])),item)
        self.assertEqual(self.ok(self.api.get_item(owner["id"])),owner)

    def test_json_zip_restore_preserve_data_sources_manual_markers_and_local_covers(self):
        item=self.game();self.ok(self.api.update_item(item["id"],{"original_title":"My title"}))
        self.run_job(self.create([item]));saved=self.ok(self.api.get_item(item["id"]))
        for kind in ("json","zip"):
            with self.subTest(kind=kind):
                output=self.folder/("export."+kind);self.api._transfer_picker=lambda *_:output;self.ok(self.api.export_library(kind))
                folder=self.folder/("restore-"+kind);folder.mkdir();api=LibraryAPI(folder/"library.sqlite3",ROOT)
                api._cover_manager.decoder=self.api._cover_manager.decoder;api._transfer_picker=lambda *_:output
                preview=self.ok(api.prepare_library_import(kind));self.ok(api.confirm_library_import(preview["token"],preview["revision"],True))
                restored=self.ok(api.get_library())["items"][0]
                for field in ("title","description","original_title","release_year","source_id","source_provider","status","category"):
                    self.assertEqual(restored[field],saved[field])
                self.assertEqual(restored["has_cover"],kind=="zip")
                self.assertTrue(any(row["source_id"]=="620" for row in self.ok(api.matching_provenance(restored["id"]))))
                with api._store._connection() as c:
                    self.assertTrue(c.execute("SELECT 1 FROM manual_edits WHERE item_id=? AND field='original_title'",(restored["id"],)).fetchone())
                    self.assertIsNone(c.execute("SELECT 1 FROM sqlite_master WHERE name='matching_jobs'").fetchone())
                self.assertFalse((folder/"api_keys.json").exists())
                preview=self.ok(api.prepare_library_import(kind));self.assertEqual(preview["counts"]["selected"],0)

    def test_language_gate_is_conservative_and_does_not_translate(self):
        self.assertTrue(english_description(ENGLISH))
        for value in ("A title",None,"Это русский текст про the and with.","Una historia de aventuras para toda la familia y sus amigos."):
            self.assertFalse(english_description(value))

    def test_explicitly_clearing_already_empty_fields_protects_them(self):
        item=self.game()
        self.ok(self.api.update_item(item["id"],dict(description="",genres=[],release_year=None,source_url=None,cover_mode="none")))
        saved=self.ok(self.api.get_item(item["id"]));job=self.run_job(self.create([saved]))
        self.assertEqual(job["counts"]["filled"],1);self.assertEqual(self.http.calls,[])
        self.assertEqual(self.ok(self.api.get_item(item["id"])),saved)
        manifest,_,_=self.api._transfer.snapshot(False)
        self.assertIn("source",manifest["items"][0]["manual_edits"])
        self.assertTrue(self.api._transfer._manifest(json.dumps(manifest).encode()))

    def test_newly_configured_source_is_shown_on_retry_before_any_requests(self):
        item=self.screen(source_provider="tmdb",source_id="movie:51");job=self.create([item])
        self.assertEqual(job["sources"],{})
        adapter=self.provider("tmdb",[candidate()]);self.ok(self.api.retry_matching_errors(job["id"]))
        checked=self.ok(self.api.get_matching_job(job["id"]))
        self.assertEqual(checked["sources"],{"tmdb":1});self.assertEqual(adapter.calls,[])
        job=self.run_job(job);self.assertEqual(job["counts"]["enriched"],1)

    def test_new_source_is_not_used_without_checking_it_first(self):
        item=self.screen(source_provider="tmdb",source_id="movie:51");job=self.create([item])
        adapter=self.provider("tmdb",[candidate()])
        # Even changing configuration in another window cannot widen a
        # previously confirmed source plan silently.
        self.run_job(job);self.assertEqual(adapter.calls,[])

    def test_saved_imdb_not_found_in_tmdb_does_not_fall_back_to_name_guessing(self):
        adapter=self.provider("tmdb",[candidate()]);item=self.screen(source_provider="omdb",source_id="tt1234567")
        job=self.run_job(self.create([item]));self.assertEqual(adapter.calls,[("find","tt1234567")])
        self.assertEqual(self.ok(self.api.get_item(item["id"])),item);self.assertEqual(job["counts"]["missing"],1)

    def test_poster_candidates_try_another_exact_appid_resource_after_404(self):
        item=self.game();assets={"asset_url_format":"steam/apps/620/${FILENAME}","library_capsule_2x":"a"*40+"/library_capsule_2x.jpg","library_capsule":"library_600x900.jpg"}
        self.http.rows["620"]["assets"]=assets;original=self.http.request
        def request(provider,url,**kwargs):
            if kwargs.get("image") and "2x" in url:raise CatalogError("http_404","Missing first capsule")
            return original(provider,url,**kwargs)
        self.http.request=request;job=self.run_job(self.create([item]))
        self.assertEqual(job["counts"]["enriched"],1);self.assertTrue(self.ok(self.api.get_item(item["id"]))["has_cover"])

    def test_library_write_and_terminal_queue_result_commit_atomically(self):
        item=self.game();job=self.create([item]);original=self.api._matching._checkpoint
        def interrupted(*args,**kwargs):raise RuntimeError("Simulated process exit after committed application")
        self.api._matching._checkpoint=interrupted
        self.ok(self.api.resume_matching_job(job["id"],1,True))
        with self.assertRaises(RuntimeError):self.api._matching._enrichment_next(job["id"])
        self.api._matching._checkpoint=original
        persisted=self.ok(self.api.get_matching_job(job["id"]))
        self.assertEqual(persisted["counts"]["enriched"],1)
        calls=len(self.http.calls);self.run_job(job);self.assertEqual(len(self.http.calls),calls)

    def test_ten_thousand_checked_rows_have_bounded_pages_and_summary_reads(self):
        from feinlist.storage import now
        with self.api._store._connection(write=True) as c:
            c.executemany("INSERT INTO library_items(title,category,description,source_provider,source_id,created_at,updated_at) VALUES (?,'game',?,'steam',?,?,?)",
                          [("Bulk work "+str(i),"Existing English description. "*50,str(1000000+i),now(),now()) for i in range(10000)])
        job=self.ok(self.api.create_enrichment_job(list(range(1,10001)),True))
        self.assertEqual(job["total"],10000);self.assertEqual(len(job["rows"]),50);self.assertEqual(job["pages"],200)
        self.assertLess(len(json.dumps(job)),50000);self.assertNotIn("Existing English description",json.dumps(job))
        with self.api._store._connection() as c:
            max_snapshot=c.execute("SELECT max(length(snapshot)) FROM matching_work WHERE job_id=?",(job["id"],)).fetchone()[0]
            self.assertLess(max_snapshot,1000)
        self.assertEqual(self.http.calls,[])

    def test_tmdb_details_keep_verified_translated_aliases_and_imdb_cross_reference(self):
        response=dict(id=51,title="A Verified Film",original_title="Original",original_language="ja",overview=ENGLISH,genres=[{"id":16,"name":"Animation"}],external_ids={"imdb_id":"tt1234567"},
                      translations={"translations":[{"iso_639_1":"ru","data":{"title":"Русское название"}},{"iso_639_1":"en","data":{"title":"A Verified Film"}}]})
        with patch.object(self.http,"request",return_value=response):result=TMDB(self.http,{"tmdb_access_token":"fixture"}).details(dict(source_id="movie:51",category="anime"))
        self.assertIn("Русское название",result["_aliases"]);self.assertEqual(result["_imdb_id"],"tt1234567")
        self.assertTrue(result["_animation"] and result["_japanese"])

    def test_known_work_without_missing_fields_is_not_reported_as_not_found(self):
        row=candidate();row.update(description="",genres=[],original_title="",release_year=None)
        adapter=self.provider("tmdb",[row])
        item=self.screen(source_provider="tmdb",source_id="movie:51",source_url=source_url("tmdb","movie:51"),release_year=None)
        item=self.ok(self.api.set_cover(item["id"],None,True))
        job=self.run_job(self.create([item]))
        self.assertEqual(job["counts"]["not_supplied"],1)
        self.assertEqual(job["counts"]["missing"],0)
        self.assertEqual(adapter.calls,[("details","movie:51")])
        self.assertEqual(self.ok(self.api.get_item(item["id"])),item)

    def test_omdb_missing_original_title_is_explained_without_a_request(self):
        adapter=self.provider("omdb",[])
        item=self.screen(source_provider="omdb",source_id="tt1234567",source_url=source_url("omdb","tt1234567"),description=ENGLISH,genres=["Drama"])
        item=self.ok(self.api.set_cover(item["id"],None,True))
        job=self.create([item])
        self.assertEqual(job["counts"]["not_supplied"],1)
        self.assertIn("separate original title",job["rows"][0]["message"])
        self.assertEqual(adapter.calls,[])
        self.assertEqual(self.ok(self.api.get_item(item["id"])),item)

    def test_rawg_store_links_are_parsed_as_exact_ids_on_the_official_host(self):
        rows=[{"url":"https://store.steampowered.com/app/620/Portal_2/"},{"url":"https://store.steampowered.com.evil.test/app/620/"},{"url":"https://store.steampowered.com/app/6200/"}]
        with patch.object(self.http,"request",return_value={"results":rows}):result=RAWG(self.http,{"rawg_api_key":"fixture"}).steam_ids({"source_id":"99"})
        self.assertEqual(result,["620","6200"])


class ReviewedEnrichmentTests(EnrichmentFixture):
    def reviewed(self,items):return self.ok(self.api.create_enrichment_job([i["id"] for i in items],True,True))

    def test_search_stages_without_changing_records_apply_is_local_and_idempotent(self):
        items=[self.game("10"),self.game("20")];job=self.run_job(self.reviewed(items))
        self.assertTrue(job["review_first"]);self.assertEqual(job["counts"]["ready"],2)
        self.assertEqual(job["ready_to_apply"],2)
        self.assertIn("description",job["rows"][0]["proposed_fields"])
        self.assertEqual(job["rows"][0]["proposed_values"]["description"],ENGLISH)
        for item in items:self.assertEqual(self.ok(self.api.get_item(item["id"])),item)
        self.assertFalse(self.api.apply_enrichment_job(job["id"])["ok"])
        calls=len(self.http.calls)
        result=self.ok(self.api.apply_enrichment_job(job["id"],True));self.assertEqual(result["applied"],2)
        self.assertEqual(result["batch"]["ready_to_apply"],0);self.assertEqual(len(self.http.calls),calls)
        self.assertEqual(self.ok(self.api.apply_enrichment_job(job["id"],True))["applied"],0)
        for item in items:
            saved=self.ok(self.api.get_item(item["id"]))
            self.assertEqual(saved["description"],ENGLISH);self.assertEqual(saved["status"],"paused");self.assertEqual(saved["title"],item["title"])

    def test_edits_after_search_are_protected_at_apply(self):
        item=self.game();job=self.run_job(self.reviewed([item]))
        changed=self.ok(self.api.update_item(item["id"],dict(description="New personal description",cover_mode="none")))
        result=self.ok(self.api.apply_enrichment_job(job["id"],True))
        self.assertEqual(result["applied"],0);self.assertEqual(result["batch"]["counts"]["review"],1)
        self.assertEqual(self.ok(self.api.get_item(item["id"])),changed)

    def test_proposals_survive_restarting_and_paginate(self):
        item=self.game();job=self.run_job(self.reviewed([item]))
        other=LibraryAPI(self.folder/"library.sqlite3",ROOT)
        other._catalog.http.request=lambda *a,**k:(_ for _ in ()).throw(AssertionError("Network during apply"))
        restored=self.ok(other.get_matching_job(job["id"],0,True))
        self.assertEqual(restored["selection_ids"],[item["id"]]);self.assertEqual(restored["ready_to_apply"],1)
        self.assertEqual(self.ok(other.apply_enrichment_job(job["id"],True))["applied"],1)

    def test_ambiguous_matches_cannot_be_bulk_applied(self):
        item=self.screen();self.provider("tmdb",[candidate(),candidate(number="movie:52")])
        job=self.run_job(self.reviewed([item]));self.assertEqual(job["counts"]["review"],1)
        self.assertEqual(job["ready_to_apply"],0);self.assertEqual(len(job["rows"][0]["candidates"]),2)
        self.assertEqual(self.ok(self.api.apply_enrichment_job(job["id"],True))["applied"],0)
        self.assertEqual(self.ok(self.api.get_item(item["id"])),item)

    def test_partial_search_resume_preserves_unapplied_results(self):
        items=[self.game("10"),self.game("20")];job=self.run_job(self.reviewed(items),1)
        self.assertEqual(job["counts"]["pending"],1);self.assertEqual(job["ready_to_apply"],1)
        self.ok(self.api.pause_matching_job(job["id"]));calls=len(self.http.calls)
        job=self.run_job(job);self.assertEqual(job["ready_to_apply"],2)
        self.assertGreater(len(self.http.calls),calls)
        for item in items:self.assertEqual(self.ok(self.api.get_item(item["id"])),item)

    def test_skipping_discards_a_proposal_and_never_applies_it(self):
        item=self.game();job=self.run_job(self.reviewed([item]))
        job=self.ok(self.api.skip_matching_work(job["id"],0));self.assertEqual(job["ready_to_apply"],0)
        self.assertEqual(self.ok(self.api.apply_enrichment_job(job["id"],True))["applied"],0)
        self.assertEqual(self.ok(self.api.get_item(item["id"])),item)

    def test_changed_cached_cover_is_not_applied(self):
        item=self.game();job=self.run_job(self.reviewed([item]))
        with self.api._store._connection() as c:proposal=json.loads(c.execute("SELECT payload FROM matching_requests WHERE job_id=? AND request_key='enrichment-proposal'",(job["id"],)).fetchone()[0])
        (ROOT/proposal["patch"]["cover_path"]).write_bytes(png(400,600))
        result=self.ok(self.api.apply_enrichment_job(job["id"],True))
        self.assertEqual(result["applied"],0);self.assertEqual(result["batch"]["counts"]["review"],1)
        self.assertEqual(self.ok(self.api.get_item(item["id"])),item)


if __name__=="__main__":unittest.main()
