import json
import tempfile
import unittest
from pathlib import Path

from feinlist.api import LibraryAPI
from feinlist.catalog_http import CatalogError
from tests.test_enrichment import ENGLISH
from tests.ux_fixtures import ANIMATION_WORKS,OMDbReviewHTTP

ROOT=Path(__file__).resolve().parents[1]


class FunctionalUXTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(dir=ROOT/".cache/tmp");self.addCleanup(self.temp.cleanup)
        self.api=LibraryAPI(Path(self.temp.name)/"library.sqlite3",ROOT);self.ok(self.api.get_library())
        self.ok(self.api.save_api_key("omdb","fixture-only"));self.http=OMDbReviewHTTP();self.api._catalog.http=self.http

    def ok(self,response):self.assertTrue(response["ok"],response);return response["data"]

    def works(self,count=10):
        items=[]
        for title,original,year in ANIMATION_WORKS[:count]:
            item=self.ok(self.api.add_item(dict(title=title,original_title=original,release_year=year,category="cartoon")))
            with self.api._store._connection(write=True) as c:c.execute("DELETE FROM manual_edits WHERE item_id=?",(item["id"],))
            items.append(item)
        return items

    def run_job(self,job):
        current=self.ok(self.api.resume_matching_job(job["id"],25,True))
        while current["state"]=="active":current=self.ok(self.api.next_matching_work(job["id"]))["batch"]
        return current

    def test_ten_exact_original_animation_matches_skip_broad_translations(self):
        items = self.works()
        job = self.ok(self.api.create_enrichment_job([item["id"] for item in items], True))
        job = self.run_job(job)
        self.assertEqual(job["counts"]["enriched"], 10)
        for state in ("review", "unavailable", "not_configured"):
            self.assertEqual(job["counts"][state], 0)
        searches = [kwargs["params"] for _, _, kwargs in self.http.calls if "s" in kwargs.get("params", {})]
        for item in items:
            with self.subTest(title=item["title"]):
                saved = self.ok(self.api.get_item(item["id"]))
                self.assertEqual(saved["title"], item["title"])
                self.assertEqual(saved["original_title"], item["original_title"])
                self.assertEqual(saved["source_provider"], "omdb")
                self.assertEqual(saved["description"], ENGLISH)
                self.assertIn("Animation", saved["genres"])
                self.assertFalse(any(params["s"] == item["title"] for params in searches))
                calls = [(params["type"], params["y"]) for params in searches if params["s"] == item["original_title"]]
                self.assertCountEqual(calls, [("movie", item["release_year"]), ("series", item["release_year"])])

    def test_all_broad_is_review_and_does_not_stop_following_rows(self):
        self.http.mode="all_broad";items=self.works(2)
        job=self.run_job(self.ok(self.api.create_enrichment_job([i["id"] for i in items],True)))
        self.assertEqual(job["counts"]["review"],2);self.assertEqual(job["counts"]["pending"],0)
        self.assertTrue(all("specific title" in row["message"] for row in job["rows"]))

    def test_complete_omdb_match_uses_animation_genre_without_assuming_anime_origin(self):
        self.http.mode="normal";items=self.works(2)
        job=self.run_job(self.ok(self.api.create_enrichment_job([i["id"] for i in items],True)))
        self.assertEqual(job["counts"]["enriched"],2)
        for item in items:
            saved=self.ok(self.api.get_item(item["id"]));self.assertEqual(saved["title"],item["title"]);self.assertTrue(saved["description"]);self.assertIn("Animation",saved["genres"])
        # A separate imported anime without an exact saved ID still requires
        # evidence of original language, not OMDb's list of spoken languages.
        extra=self.ok(self.api.add_item(dict(category="anime",title="Japanese alias",original_title="Up",release_year=2009)))
        row=self.http.rows["9900004"];row["Language"]="Japanese"
        job=self.run_job(self.ok(self.api.create_enrichment_job([extra["id"]],True)))
        self.assertEqual(job["counts"]["review"],1)

    def test_bad_key_unavailable_and_unconfigured_are_distinct(self):
        item=self.works(1)[0]
        # Movies have no keyless catalog; television animation now has TVmaze.
        self.ok(self.api.update_item(item["id"],{"category":"movie"}))
        self.http.failure=CatalogError("http_401","The OMDb key was not accepted.")
        job=self.run_job(self.ok(self.api.create_enrichment_job([item["id"]],True)))
        self.assertEqual(job["counts"]["unavailable"],1)
        self.assertIn("not accepted",job["rows"][0]["message"])
        self.ok(self.api.save_api_key("omdb",remove=True));count=len(self.http.calls)
        job=self.ok(self.api.create_enrichment_job([item["id"]],True))
        self.assertEqual(job["counts"]["not_configured"],1);self.assertEqual(len(self.http.calls),count)

    def test_manual_find_metadata_keeps_candidates_after_broad_translated_query(self):
        item=self.works(1)[0];job=self.ok(self.api.create_matching_job([item["id"]],"omdb",True))
        job=self.run_job(job);self.assertEqual(job["counts"]["review"],1)
        preview=self.ok(self.api.preview_matching_work(job["id"],0,0));self.assertEqual(preview["candidate"]["title"],"Toy Story")
        result=self.ok(self.api.apply_matching_work(job["id"],0,0,preview["revision"],["description","genres","source"],True))
        self.assertEqual(result["item"]["title"],item["title"]);self.assertTrue(result["item"]["description"])

    def test_selected_listing_is_scoped_and_shows_originals_without_full_descriptions(self):
        items=self.works(10);selected=[items[7]["id"],items[9]["id"]]
        listing=self.ok(self.api.matching_items({"ids":selected}))
        self.assertEqual(listing["total"],2);self.assertEqual(set(listing["ids"]),set(selected))
        self.assertTrue(all(row["original_title"] for row in listing["items"]));self.assertNotIn('"description"',json.dumps(listing))
        for value in ([True],[-1],[],"not-an-array"):
            self.assertFalse(self.api.matching_items({"ids":value})["ok"])

    def test_wrong_year_is_not_promoted_to_auto_match(self):
        self.http.mode="normal";item=self.works(1)[0]
        self.http.rows["9900000"]["Year"]="1996"
        job=self.run_job(self.ok(self.api.create_enrichment_job([item["id"]],True)))
        self.assertEqual(job["counts"]["enriched"],0);self.assertEqual(self.ok(self.api.get_item(item["id"])),item)


if __name__=="__main__":unittest.main()
