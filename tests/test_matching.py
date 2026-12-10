import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from feinlist.api import LibraryAPI
from feinlist.catalog_http import CatalogError
from feinlist.catalogs import TMDB
from tests.matching_fixtures import CASES,MatchingHTTP
from tests.test_importers import csv_fixture

ROOT=Path(__file__).resolve().parents[1]


class MatchingTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(dir=ROOT/".cache/tmp")
        self.addCleanup(self.temp.cleanup)
        self.folder=Path(self.temp.name)
        self.api=LibraryAPI(self.folder/"library.sqlite3",ROOT)
        self.api.get_library()
        self.api.save_api_key("omdb","fixture-only")
        self.http=MatchingHTTP();self.api._catalog.http=self.http
        self.api._cover_manager.decoder=lambda _:{"ok":True,"width":48,"height":72}

    def ok(self,value):
        self.assertTrue(value["ok"],value)
        return value["data"]

    def add(self,index=0):
        title,original,_,year,category,_=CASES[index]
        # This test path models imported metadata, without marking it manual.
        item=self.ok(self.api.add_item({"title":title,"original_title":original,"category":category,"release_year":year}))
        with self.api._store._connection(write=True) as connection:connection.execute("DELETE FROM manual_edits WHERE item_id=?",(item["id"],))
        return item

    def job(self,items):
        return self.ok(self.api.create_matching_job([item["id"] for item in items],"omdb",True))

    def search(self,job,limit=25):
        self.ok(self.api.resume_matching_job(job["id"],limit,True))
        while True:
            result=self.ok(self.api.next_matching_work(job["id"]))
            if not result["processed"]:return result["batch"]

    def test_28_diverse_works_search_preview_and_confirmed_application(self):
        items=[self.add(i) for i in range(28)]
        job=self.job(items)
        self.assertEqual(self.http.calls,[])
        job=self.search(job)
        self.assertEqual((job["counts"]["review"],job["counts"]["pending"]),(25,3))
        calls=len(self.http.calls);job=self.search(job)
        self.assertGreater(len(self.http.calls),calls)
        self.assertEqual((job["counts"]["review"],job["counts"]["not_found"]),(26,2))
        for index in range(26):
            with self.subTest(index=index,title=CASES[index][2]):
                preview=self.ok(self.api.preview_matching_work(job["id"],index,0))
                self.assertEqual(preview["candidate"]["title"],CASES[index][2])
                self.assertEqual(preview["candidate"]["release_year"],CASES[index][3])
                self.assertEqual(self.ok(self.api.get_item(items[index]["id"]))["title"],CASES[index][0])
                fields=["source","description","genres"]
                if CASES[index][5]!="Russian":fields.append("title")
                applied=self.ok(self.api.apply_matching_work(job["id"],index,0,preview["revision"],fields,True))
                self.assertEqual(applied["item"]["title"],CASES[index][0] if CASES[index][5]=="Russian" else CASES[index][2])
                self.assertEqual(applied["item"]["original_title"],CASES[index][1])
                self.assertEqual(applied["item"]["category"],items[index]["category"])
                self.assertEqual(self.ok(self.api.matching_provenance(items[index]["id"]))[0]["title"],CASES[index][0])
        for index in (26,27):
            self.assertEqual(self.ok(self.api.get_item(items[index]["id"])),items[index])

    def test_pause_restart_and_completed_requests_are_not_repeated(self):
        items=[self.add(i) for i in (0,1,2)]
        job=self.job(items);self.ok(self.api.resume_matching_job(job["id"],1,True))
        self.ok(self.api.next_matching_work(job["id"]));self.ok(self.api.pause_matching_job(job["id"]))
        calls=len(self.http.calls)
        toy_calls=sum(call[2].get("params",{}).get("s")=="Toy Story" for call in self.http.calls)
        self.assertFalse(self.ok(self.api.next_matching_work(job["id"]))["processed"])
        self.assertEqual(len(self.http.calls),calls)
        restarted=LibraryAPI(self.api._store.path,ROOT);restarted._catalog.http=self.http
        restarted.resume_matching_job(job["id"],25,True)
        while self.ok(restarted.next_matching_work(job["id"]))["processed"]:pass
        self.assertEqual(self.ok(restarted.get_matching_job(job["id"]))["counts"]["review"],3)
        self.assertEqual(sum(call[2].get("params",{}).get("s")=="Toy Story" for call in self.http.calls),toy_calls)
        p=self.ok(restarted.preview_matching_work(job["id"],0,0));count=len(self.http.calls)
        self.ok(restarted.preview_matching_work(job["id"],0,0))
        self.assertEqual(len(self.http.calls),count)

    def test_remakes_without_year_require_choice_and_japanese_title_is_not_assumed_english(self):
        item=self.add(20);self.api.update_item(item["id"],{"release_year":None})
        job=self.search(self.job([item]))
        self.assertEqual(len(job["rows"][0]["candidates"]),2)
        self.assertEqual(self.ok(self.api.get_item(item["id"]))["title"],"Дюна")
        japanese=self.add(2);job=self.search(self.job([japanese]))
        preview=self.ok(self.api.preview_matching_work(job["id"],0,0))
        self.assertFalse(preview["title_confirmed"])
        self.assertEqual(preview["current"]["original_title"],"千と千尋の神隠し")

    def test_manual_fields_status_category_and_cover_removal_are_preserved(self):
        item=self.add()
        with self.api._store._connection(write=True) as connection:connection.execute("UPDATE library_items SET description='Imported description' WHERE id=?",(item["id"],))
        self.api.update_item(item["id"],{"title":"My title","description":"","genres":["My genre"],"status":"paused","cover_mode":"none"})
        job=self.search(self.job([item]))
        p=self.ok(self.api.preview_matching_work(job["id"],0,0))
        self.assertTrue({"title","description","genres","status","category","cover"}.issubset(p["protected"]))
        count=len(self.http.calls)
        result=self.ok(self.api.apply_matching_work(job["id"],0,0,p["revision"],["source","description","genres","cover"],True))
        self.assertEqual((result["item"]["title"],result["item"]["description"],result["item"]["genres"],result["item"]["status"],result["item"]["cover_mode"]),("My title","",["My genre"],"paused","none"))
        self.assertEqual(result["item"]["category"],item["category"])
        self.assertEqual(len(self.http.calls),count)

    def test_changed_work_and_duplicate_source_abort_without_merge(self):
        item=self.add();job=self.search(self.job([item]));p=self.ok(self.api.preview_matching_work(job["id"],0,0))
        self.api.set_status(item["id"],"completed")
        self.assertFalse(self.api.apply_matching_work(job["id"],0,0,p["revision"],["source"],True)["ok"])
        p=self.ok(self.api.preview_matching_work(job["id"],0,0))
        other=self.ok(self.api.add_item({"title":"Already linked","category":"movie","source_provider":"omdb","source_id":p["candidate"]["source_id"]}))
        self.assertFalse(self.api.apply_matching_work(job["id"],0,0,p["revision"],["source"],True)["ok"])
        self.assertIsNone(self.ok(self.api.get_item(item["id"]))["source_provider"])
        self.assertEqual(self.ok(self.api.get_item(other["id"])),other)

    def test_rate_limit_retry_and_missing_keys_do_not_change_work(self):
        item=self.add();job=self.job([item])
        self.http.failure=CatalogError("rate_limited","Fixture rate limit",60)
        job=self.search(job)
        self.assertEqual(job["counts"]["rate_limited"],1)
        self.assertEqual(job["state"],"paused")
        self.assertEqual(self.ok(self.api.get_item(item["id"])),item)
        self.http.failure=None
        self.ok(self.api.retry_matching_errors(job["id"]));job=self.search(job)
        self.assertEqual(job["counts"]["review"],1)
        self.api.save_api_key("omdb",remove=True)
        self.ok(self.api.retry_matching_work(job["id"],0));count=len(self.http.calls)
        self.search(job)
        self.assertEqual(len(self.http.calls),count)

    def test_confirmations_bounds_and_metadata_reads_do_not_create_matching_tables(self):
        item=self.add();self.ok(self.api.matching_options())
        with self.api._store._connection() as connection:self.assertIsNone(connection.execute("SELECT 1 FROM sqlite_master WHERE name='matching_jobs'").fetchone())
        self.assertFalse(self.api.create_matching_job([item["id"]])["ok"])
        job=self.job([item])
        for limit in (0,26,True):self.assertFalse(self.api.resume_matching_job(job["id"],limit,True)["ok"])
        self.assertFalse(self.api.resume_matching_job(job["id"],25,False)["ok"])
        self.assertFalse(self.ok(self.api.next_matching_work(job["id"]))["processed"])
        self.assertEqual(self.http.calls,[])

    def test_csv_offline_import_then_matching_preserves_reimport_identity(self):
        path=self.folder/"source.csv";path.write_bytes(csv_fixture([{"Title":CASES[0][0],"Original Title":CASES[0][1],"Year":"1995","Type":"Мультфильм"}]))
        self.api._transfer_picker=lambda *_:path
        preview=self.ok(self.api.prepare_library_import("csv"))
        imported=self.ok(self.api.confirm_library_import(preview["token"],preview["revision"],True))
        self.assertEqual(self.http.calls,[])
        item=self.ok(self.api.get_item(imported["item_ids"][0]))
        job=self.search(self.job([item]));p=self.ok(self.api.preview_matching_work(job["id"],0,0))
        self.assertNotIn("title",p["protected"])
        self.ok(self.api.apply_matching_work(job["id"],0,0,p["revision"],["title","source","description"],True))
        repeated=self.ok(self.api.prepare_library_import("csv"))
        self.assertEqual((repeated["counts"]["duplicates"],repeated["counts"]["selected"]),(1,0))
        history=self.ok(self.api.matching_provenance(item["id"]))[0]
        self.assertEqual((history["title"],history["source_provider"]),(CASES[0][0],"kinopoisk_csv"))

    def test_tmdb_requests_english_and_never_falls_back_to_foreign_description(self):
        class HTTP:
            def request(inner,provider,url,**kwargs):
                self.assertEqual(kwargs["params"]["language"],"en-US")
                return {"id":42,"title":"Native title","original_title":"原題","original_language":"ja","overview":"","translations":{"translations":[{"iso_639_1":"fr","data":{"overview":"French description"}},{"iso_639_1":"en","data":{"title":"Confirmed English","overview":""}}]}}
        result=TMDB(HTTP(),{"tmdb_access_token":"fixture"}).details({"source_id":"movie:42","category":"anime"})
        self.assertEqual(result["description"],"")
        self.assertEqual(result["title"],"Confirmed English")
        self.assertTrue(result["_title_confirmed"])

    def test_source_history_and_aliases_survive_json_transfer_and_v1_still_imports(self):
        item=self.add();job=self.search(self.job([item]));p=self.ok(self.api.preview_matching_work(job["id"],0,0))
        self.ok(self.api.apply_matching_work(job["id"],0,0,p["revision"],["title","source"],True))
        self.assertEqual(self.ok(self.api.get_library({"query":CASES[0][0],"summary":True}))["total"],1)
        path=self.folder/"matched.json";self.api._transfer_picker=lambda *_:path
        self.ok(self.api.export_library("json"))
        manifest=json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(manifest["version"],5)
        self.assertEqual(manifest["items"][0]["source_history"][0]["title"],CASES[0][0])
        target=LibraryAPI(self.folder/"target.sqlite3",ROOT);target._transfer_picker=lambda *_:path
        preview=self.ok(target.prepare_library_import("json"))
        self.ok(target.confirm_library_import(preview["token"],preview["revision"],True))
        self.assertEqual(self.ok(target.get_library({"query":CASES[0][0]}))["total"],1)
        self.assertEqual(self.ok(target.matching_provenance(1))[0]["source_provider"],None)
        manifest["version"]=1
        for row in manifest["items"]:row.pop("source_history",None)
        legacy=self.folder/"legacy.json";legacy.write_text(json.dumps(manifest),encoding="utf-8")
        target._transfer_picker=lambda *_:legacy
        self.assertTrue(target.prepare_library_import("json")["ok"])

    def test_cover_download_and_explicit_manual_title_replacement(self):
        item=self.ok(self.api.add_item({"title":CASES[0][0],"original_title":CASES[0][1],"category":"cartoon","release_year":1995}))
        job=self.search(self.job([item]));p=self.ok(self.api.preview_matching_work(job["id"],0,0))
        self.assertFalse(self.api.apply_matching_work(job["id"],0,0,p["revision"],["title"],True)["ok"])
        result=self.ok(self.api.apply_matching_work(job["id"],0,0,p["revision"],["title","source","cover"],True,True))
        self.assertEqual(result["item"]["title"],"Toy Story")
        self.assertTrue(result["item"]["has_cover"])

    def test_interrupted_row_can_resume_and_successful_matches_stay_cached(self):
        item=self.add();job=self.job([item])
        with self.api._store._connection(write=True) as connection:connection.execute("UPDATE matching_work SET state='running' WHERE job_id=?",(job["id"],))
        restarted=LibraryAPI(self.api._store.path,ROOT);restarted._catalog.http=self.http
        self.ok(restarted.resume_matching_job(job["id"],1,True))
        self.assertTrue(self.ok(restarted.next_matching_work(job["id"]))["processed"])
        count=len(self.http.calls)
        self.ok(restarted.resume_matching_job(job["id"],1,True))
        self.assertFalse(self.ok(restarted.next_matching_work(job["id"]))["processed"])
        self.assertEqual(len(self.http.calls),count)

    def test_interrupted_single_retry_can_refine_query_after_restart(self):
        item=self.add(10);job=self.job([item])
        with self.api._store._connection(write=True) as connection:
            connection.execute("UPDATE matching_work SET state='running' WHERE job_id=?",(job["id"],))
        restarted=LibraryAPI(self.api._store.path,ROOT);restarted._catalog.http=self.http
        self.assertEqual(self.http.calls,[])
        result=self.ok(restarted.retry_matching_work(job["id"],0,"tt1000011"))
        self.assertEqual((result["rows"][0]["state"],result["rows"][0]["query"]),("pending","tt1000011"))
        self.ok(restarted.resume_matching_job(job["id"],1,True))
        row=self.ok(restarted.next_matching_work(job["id"]))["batch"]["rows"][0]
        self.assertEqual(row["state"],"review")
        self.assertEqual(row["candidates"][0]["release_year"],2005)
        self.assertEqual(self.ok(restarted.get_item(item["id"])),item)

    def test_interrupted_retry_cannot_steal_another_windows_request(self):
        item=self.add();job=self.job([item])
        with self.api._store._connection(write=True) as connection:
            connection.execute("UPDATE matching_work SET state='running' WHERE job_id=?",(job["id"],))
        other=LibraryAPI(self.api._store.path,ROOT)
        with self.api._matching._network():
            self.assertFalse(other.retry_matching_work(job["id"],0,"tt1000000")["ok"])
            self.assertFalse(other.resume_matching_job(job["id"],1,True)["ok"])
        row=self.ok(self.api.get_matching_job(job["id"]))["rows"][0]
        self.assertEqual((row["state"],row["query"]),("running",None))
        self.assertEqual(self.http.calls,[])

    def test_explicit_imdb_id_with_auto_tmdb_searches_once_and_preserves_review(self):
        self.ok(self.api.save_api_key("tmdb","fixture-only"))
        item=self.ok(self.api.add_item(dict(title="Fixture Film",category="cartoon",release_year=1990,
            source_provider="tmdb",source_id="movie:101")))
        job=self.ok(self.api.create_matching_job([item["id"]],"auto",True))
        self.ok(self.api.retry_matching_work(job["id"],0,"tt1234567"))
        response={"movie_results":[{"id":303,"title":"Fixture Film","release_date":"2001-01-01"}],"tv_results":[]}
        with patch.object(self.http,"request",return_value=response) as request:
            job=self.search(job)
            request.assert_called_once()
            self.assertEqual(request.call_args.args[:2],("tmdb","https://api.themoviedb.org/3/find/tt1234567"))
        row=job["rows"][0]
        self.assertEqual(row["state"],"review")
        self.assertEqual(row["candidates"][0]["source_id"],"movie:303")
        self.assertIn("Year is missing or differs",row["candidates"][0]["warning"])
        self.assertEqual(self.ok(self.api.get_item(item["id"])),item)

    def test_tmdb_imdb_retry_replaces_obsolete_title_search_cache(self):
        self.ok(self.api.save_api_key("tmdb","fixture-only"))
        item=self.ok(self.api.add_item(dict(title="Fixture Film",category="movie")))
        job=self.ok(self.api.create_matching_job([item["id"]],"tmdb",True))
        old_key=json.dumps(["tmdb","movie","tt1234567",None,None])
        with self.api._store._connection(write=True) as connection:
            connection.execute("INSERT INTO matching_requests VALUES (?,?,?,?)",(job["id"],0,old_key,json.dumps([[],None])))
        self.ok(self.api.retry_matching_work(job["id"],0,"tt1234567"))
        with patch.object(self.http,"request",return_value={"movie_results":[{"id":303,"title":"Fixture Film"}]}) as request:
            job=self.search(job)
            self.assertEqual(job["counts"]["review"],1)
            request.assert_called_once()
            self.ok(self.api.retry_matching_work(job["id"],0,"tt1234567"))
            self.assertEqual(self.search(job)["counts"]["review"],1)
            request.assert_called_once()  # The corrected lookup is still cached.

    def test_partial_search_success_is_retained_after_a_later_query_fails(self):
        item=self.add();job=self.job([item])
        original=self.http.request;failed=False
        def request(provider,url,**kwargs):
            nonlocal failed
            params=kwargs.get("params",{})
            if params.get("s")==CASES[0][0] and not failed:
                failed=True;raise CatalogError("connection","Fixture connection failure")
            return original(provider,url,**kwargs)
        with patch.object(self.http,"request",side_effect=request):job=self.search(job)
        self.assertEqual(job["counts"]["unavailable"],1)
        count=sum(call[2].get("params",{}).get("s")=="Toy Story" for call in self.http.calls)
        self.ok(self.api.retry_matching_errors(job["id"]));job=self.search(job)
        self.assertEqual(job["counts"]["review"],1)
        self.assertEqual(sum(call[2].get("params",{}).get("s")=="Toy Story" for call in self.http.calls),count)

    def test_keeping_saved_title_completes_the_confirmed_application(self):
        item=self.add(2);job=self.search(self.job([item]));p=self.ok(self.api.preview_matching_work(job["id"],0,0))
        result=self.ok(self.api.apply_matching_work(job["id"],0,0,p["revision"],["description"],True))
        self.assertEqual(result["item"]["title"],item["title"])
        self.assertEqual(result["batch"]["rows"][0]["state"],"applied")
        self.assertIn("Selected metadata applied",result["batch"]["rows"][0]["message"])

    def test_original_csv_title_remains_searchable_after_a_manual_rename(self):
        path=self.folder/"source.csv";path.write_bytes(csv_fixture([{"Title":"Исходное имя","Original Title":"原題"}]))
        self.api._transfer_picker=lambda *_:path
        p=self.ok(self.api.prepare_library_import("csv"))
        imported=self.ok(self.api.confirm_library_import(p["token"],p["revision"],True))
        self.api.update_item(imported["item_ids"][0],{"title":"My saved name","original_title":"My original"})
        result=self.ok(self.api.get_library({"query":"Исходное имя","category":"movie","status":"","sort":"title","limit":6,"summary":True}))
        self.assertEqual(result["total"],1)
        self.assertEqual(result["items"][0]["title"],"My saved name")

    def test_successful_movie_lookup_is_not_repeated_after_series_lookup_fails(self):
        item=self.add();job=self.job([item]);original=self.http.request;failed=False
        def request(provider,url,**kwargs):
            nonlocal failed
            params=kwargs.get("params",{})
            if params.get("s")=="Toy Story" and params.get("type")=="series" and not failed:
                failed=True;raise CatalogError("rate_limited","Fixture limit",60)
            return original(provider,url,**kwargs)
        with patch.object(self.http,"request",side_effect=request):job=self.search(job)
        self.assertEqual(job["counts"]["rate_limited"],1)
        count=sum(call[2].get("params",{}).get("s")=="Toy Story" and call[2].get("params",{}).get("type")=="movie" for call in self.http.calls)
        self.ok(self.api.retry_matching_errors(job["id"]));job=self.search(job)
        self.assertEqual(job["counts"]["review"],1)
        self.assertEqual(sum(call[2].get("params",{}).get("s")=="Toy Story" and call[2].get("params",{}).get("type")=="movie" for call in self.http.calls),count)

    def test_old_unfinished_batches_remain_accessible_through_history_pages(self):
        item=self.add();first=self.job([item])
        for _ in range(20):self.job([item])
        current=self.ok(self.api.matching_options())
        older=self.ok(self.api.matching_options(1))
        self.assertEqual((len(current["jobs"]),len(older["jobs"]),older["jobs_pages"]),(20,1,2))
        self.assertEqual(older["jobs"][0]["id"],first["id"])
        self.assertEqual(self.http.calls,[])

    def test_spoken_language_is_not_used_to_claim_an_english_omdb_title(self):
        item=self.add();job=self.search(self.job([item]))
        p=self.ok(self.api.preview_matching_work(job["id"],0,0))
        self.assertFalse(p["title_confirmed"])
