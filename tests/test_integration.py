"""Isolated cover/metadata integration; no working library or real catalog keys."""
import json
import unittest
from unittest.mock import patch

from feinlist.api import LibraryAPI
from feinlist.catalog_http import CatalogError
from tests import test_matching
from tests.test_covers import png


class IntegrationTests(unittest.TestCase):
    setUp=test_matching.MatchingTests.setUp
    ok=test_matching.MatchingTests.ok
    add=test_matching.MatchingTests.add
    search=test_matching.MatchingTests.search

    def job(self,item,provider="auto",purpose="cover"):
        return self.ok(self.api.create_matching_job([item["id"]],provider,True,purpose))

    def linked(self):
        item=self.add()
        return self.ok(self.api.update_item(item["id"],dict(source_provider="omdb",source_id="tt1000000",source_url="https://www.imdb.com/title/tt1000000/")))

    def apply(self,job,replace=False,fields=None):
        p=self.ok(self.api.preview_matching_work(job["id"],0,0))
        return self.api.apply_matching_work(job["id"],0,0,p["revision"],fields or ["cover"],True,False,replace)

    def test_cover_search_uses_known_id_and_persists_its_purpose_after_restart(self):
        item=self.linked();job=self.search(self.job(item))
        self.assertEqual(len(self.http.calls),1)
        self.assertEqual(self.http.calls[0][2]["params"]["i"],"tt1000000")
        self.assertNotIn("s",self.http.calls[0][2]["params"])
        restarted=LibraryAPI(self.api._store.path,self.api._root)
        self.assertEqual(self.ok(restarted.get_matching_job(job["id"]))["purpose"],"cover")
        self.assertEqual(self.ok(restarted.matching_options())["jobs"][0]["purpose"],"cover")
        self.assertEqual(self.ok(self.api.get_item(item["id"])),item)

    def test_explicit_cover_changes_only_cover_and_preserves_primary_identifier(self):
        item=self.add()
        item=self.ok(self.api.update_item(item["id"],dict(source_provider="tmdb",source_id="movie:51",source_url="https://www.themoviedb.org/movie/51",status="paused",description="My notes")))
        job=self.search(self.job(item,"omdb"));saved=self.ok(self.apply(job))["item"]
        self.assertEqual(saved["cover_mode"],"user");self.assertTrue(saved["has_cover"])
        for field in ("title","original_title","release_year","status","category","genres","description","source_provider","source_id","source_url","created_at"):
            self.assertEqual(saved[field],item[field],field)
        sources=self.ok(self.api.item_sources(item["id"]))
        self.assertEqual({(s["source_provider"],s["source_id"]) for s in sources},{("tmdb","movie:51"),("omdb","tt1000000")})
        snapshot=self.api._transfer.snapshot()[0]
        self.assertIn("tt1000000",json.dumps(snapshot))
        with self.api._store._connection() as c:
            self.assertTrue(c.execute("SELECT 1 FROM manual_edits WHERE item_id=? AND field='cover'",(item["id"],)).fetchone())

    def test_saved_official_cover_keeps_placeholder_until_explicit_variant_selection(self):
        item=self.linked();self.ok(self.api.set_cover(item["id"],None,True))
        job=self.search(self.job(item));self.assertFalse(self.apply(job)["ok"])
        self.assertEqual(self.ok(self.api.get_item(item["id"]))["cover_mode"],"none")
        saved=self.ok(self.apply(job,True))["item"]
        self.assertTrue(saved["cover_variants"]["official"]["available"])
        self.assertFalse(saved["has_cover"]);self.assertEqual(saved["active_cover_type"],"none")
        self.assertTrue(self.ok(self.api.select_cover_type(item["id"],"official"))["has_cover"])

    def test_saved_official_variant_preserves_custom_until_explicit_selection(self):
        item=self.linked();file=self.folder/"manual.png";file.write_bytes(png(48,72))
        self.api._file_picker=lambda:file
        selection=self.ok(self.api.choose_cover());before=self.ok(self.api.set_cover(item["id"],selection["token"]))
        job=self.search(self.job(item));self.assertFalse(self.apply(job)["ok"])
        self.assertEqual(self.ok(self.api.get_item(item["id"])),before)
        saved=self.ok(self.apply(job,True))["item"]
        self.assertTrue(saved["cover_variants"]["official"]["available"])
        self.assertEqual(saved["cover_path"],before["cover_path"])
        self.assertEqual(saved["active_cover_type"],"custom")
        self.assertNotEqual(self.ok(self.api.select_cover_type(item["id"],"official"))["cover_path"],before["cover_path"])

    def test_cover_search_cannot_modify_metadata_or_bypass_regular_metadata_protection(self):
        item=self.linked();job=self.search(self.job(item))
        self.assertFalse(self.apply(job,fields=["cover","title"])["ok"])
        metadata=self.search(self.job(item,purpose="metadata"))
        self.assertFalse(self.apply(metadata,True)["ok"])
        self.assertEqual(self.ok(self.api.get_item(item["id"])),item)

    def test_no_cover_is_distinct_from_no_work_and_missing_key(self):
        item=self.linked();self.http.records[0]["Poster"]="N/A"
        job=self.search(self.job(item));self.assertEqual(job["counts"]["not_supplied"],1)
        self.assertEqual(job["counts"]["not_found"],0)
        self.ok(self.api.save_api_key("omdb",remove=True));calls=len(self.http.calls)
        job=self.search(self.job(item,provider="omdb"));self.assertEqual(job["counts"]["not_configured"],1)
        self.assertEqual(len(self.http.calls),calls)
        self.assertEqual(self.ok(self.api.get_item(item["id"])),item)

    def test_search_candidate_without_cover_has_clear_preview(self):
        item=self.add();self.http.records[0]["Poster"]="N/A"
        job=self.search(self.job(item))
        p=self.ok(self.api.preview_matching_work(job["id"],0,0))
        self.assertFalse(p["cover_available"]);self.assertIsNone(p["cover_token"])
        self.assertFalse(self.apply(job)["ok"])
        self.assertEqual(self.ok(self.api.get_item(item["id"])),item)

    def test_download_failure_preserves_cover_and_keeps_review_retryable(self):
        item=self.linked();self.ok(self.api.set_cover(item["id"],None,True));before=self.ok(self.api.get_item(item["id"]))
        job=self.search(self.job(item))
        with patch.object(self.api._catalog,"_download",return_value=(None,"Image unavailable. Try again.")):
            result=self.apply(job,True);self.assertFalse(result["ok"])
        self.assertEqual(self.ok(self.api.get_item(item["id"])),before)
        self.assertEqual(self.ok(self.api.get_matching_job(job["id"]))["counts"]["review"],1)
        saved=self.ok(self.apply(job,True))["item"]
        self.assertTrue(saved["cover_variants"]["official"]["available"])
        self.assertEqual(saved["active_cover_type"],"none")
        self.assertTrue(self.ok(self.api.select_cover_type(item["id"],"official"))["has_cover"])

    def test_concurrent_edit_prevents_stale_cover_apply(self):
        item=self.linked();job=self.search(self.job(item));p=self.ok(self.api.preview_matching_work(job["id"],0,0))
        self.ok(self.api.set_status(item["id"],"completed"))
        result=self.api.apply_matching_work(job["id"],0,0,p["revision"],["cover"],True)
        self.assertFalse(result["ok"]);saved=self.ok(self.api.get_item(item["id"]))
        self.assertFalse(saved["has_cover"]);self.assertEqual(saved["status"],"completed")

    def test_missing_key_and_transport_failures_have_retryable_distinct_states(self):
        item=self.linked()
        for code,state in (("connection","unavailable"),("rate_limited","rate_limited"),("not_configured","not_configured")):
            with self.subTest(code=code):
                self.http.failure=CatalogError(code,"Synthetic failure")
                job=self.search(self.job(item));self.assertEqual(job["counts"][state],1)
                self.http.failure=None;job=self.ok(self.api.retry_matching_errors(job["id"]))
                self.assertEqual(job["counts"]["pending"],1)
                self.assertEqual(self.search(job)["counts"]["review"],1)

    def test_history_includes_supplying_catalog_without_duplicate_rows(self):
        item=self.linked();job=self.search(self.job(item));self.ok(self.apply(job))
        history=self.ok(self.api.matching_provenance(item["id"]))
        self.assertEqual(history[0]["title"],item["title"])
        self.assertTrue(any(row["title"]=="Toy Story" for row in history))
        self.assertEqual(len(self.ok(self.api.item_sources(item["id"]))),1)

    def test_old_queue_without_purpose_remains_metadata(self):
        item=self.linked();job=self.job(item)
        with self.api._store._connection(write=True) as c:
            c.execute("UPDATE matching_work SET snapshot=json_remove(snapshot,'$._purpose') WHERE job_id=?",(job["id"],))
        self.assertEqual(self.ok(self.api.get_matching_job(job["id"]))["purpose"],"metadata")
        self.assertEqual(self.ok(self.api.matching_options())["jobs"][0]["purpose"],"metadata")
