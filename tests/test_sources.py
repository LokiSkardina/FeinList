"""Registry and keyless television integration, entirely isolated/offline."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError

from feinlist.api import LibraryAPI
from feinlist.catalog_http import CatalogError,HTTPSClient
from feinlist.catalogs import source_url
from feinlist.sources import SOURCES,Source,Credential
from feinlist.tvmaze import TVmaze
from feinlist.storage import ValidationError
from tests.tvmaze_fixtures import TVmazeHTTP,ENGLISH

ROOT=Path(__file__).resolve().parents[1]


class SourcesTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(dir=ROOT/".cache/tmp");self.addCleanup(self.temp.cleanup)
        self.folder=Path(self.temp.name);self.api=LibraryAPI(self.folder/"library.sqlite3",ROOT)
        self.ok(self.api.get_library());self.http=TVmazeHTTP();self.api._catalog.http=self.http
        self.api._cover_manager.decoder=lambda _:dict(ok=True,width=48,height=72)
        self.adapter=TVmaze(self.http,{})

    def ok(self,result):self.assertTrue(result["ok"],result);return result["data"]

    def add(self,**fields):
        return self.ok(self.api.add_item({"title":"Fixture Show","category":"series","status":"paused",**fields}))

    def search_job(self,job):
        self.ok(self.api.resume_matching_job(job["id"],25,True))
        return self.ok(self.api.next_matching_work(job["id"]))["batch"]

    def test_registry_exposes_capabilities_but_not_credentials_or_disabled_connections(self):
        self.ok(self.api.save_api_key("tmdb","synthetic-private-value"))
        settings=self.ok(self.api.get_settings());sources={s["id"]:s for s in settings["registry"]}
        self.assertNotIn("synthetic-private-value",json.dumps(settings))
        self.assertEqual({s["id"] for s in sources.values() if s["builtin"] and s["enabled"]},{"tvmaze","steam_store","steam_posters"})
        self.assertEqual(sources["tmdb"]["credentials"][0]["label"],"API Read Access Token (Bearer)")
        self.assertNotIn("movie",sources["tvmaze"]["categories"])
        self.assertFalse(sources["anilist"]["enabled"]);self.assertNotIn("anilist",settings["sources"])
        self.assertFalse(self.api.check_source("anilist")["ok"]);self.assertEqual(self.http.calls,[])

    def test_no_key_status_and_connection_probe_do_not_create_keys_or_library_records(self):
        state=self.ok(self.api.catalog_status("series"));self.assertEqual((state["provider"],state["configured"]),("tvmaze",True))
        self.assertEqual(self.http.calls,[]);self.ok(self.api.check_source("tvmaze"))
        self.assertTrue(self.ok(self.api.get_settings())["sources"]["tvmaze"]["verified"])
        self.assertEqual(len(self.http.calls),1)
        self.assertFalse(self.api._configuration.keys.exists());self.assertEqual(self.ok(self.api.get_library())["total"],0)

    def test_search_preserves_ambiguous_editions_and_unsupported_categories_stay_offline(self):
        rows,notice=self.adapter.search("series","Fixture Show",release_year=2000)
        self.assertEqual([row["release_year"] for row in rows],[2000,2020]);self.assertIsNone(notice)
        self.assertTrue(all(not row["_search_complete"] for row in rows))
        before=len(self.http.calls)
        for category in ("movie","game"):
            self.assertFalse(self.api.search_catalog(category,"Fixture Show","tvmaze")["ok"])
        self.assertEqual(len(self.http.calls),before)

    def test_normalization_and_aliases_keep_html_and_unsafe_images_out(self):
        item=self.adapter.details(dict(source_id="3",category="anime"))
        self.assertEqual(item["description"],ENGLISH);self.assertEqual(item["original_title"],"")
        self.assertEqual(item["_aliases"],["Fixture alternate name"])
        self.assertTrue(item["_animation"] and item["_japanese"])
        self.assertFalse(item["_title_confirmed"] or item["_description_confirmed"])
        bad={**self.http.shows["1"],"image":{"original":"https://example.invalid/poster.jpg"}}
        self.assertIsNone(TVmaze.normalize(bad,"series")["_image"])
        self.http.shows["1"]["id"]=2
        with self.assertRaises(CatalogError):self.adapter.details(dict(source_id="1",category="series"))

    def test_imdb_lookup_does_not_search_by_title_and_rejects_wrong_identity(self):
        rows,_=self.adapter.search("series","tt1234561")
        self.assertEqual(rows[0]["source_id"],"1")
        self.assertEqual(self.http.calls[0][1],"https://api.tvmaze.com/lookup/shows")
        self.assertEqual(self.adapter.find_imdb("tt9999999","series"),[])
        with patch.object(self.http,"request",return_value=self.http.shows["2"]):
            with self.assertRaises(CatalogError):self.adapter.find_imdb("tt1234561","series")

    def test_http_rate_limit_is_retryable_without_repeated_requests(self):
        client=HTTPSClient()
        with patch.object(client._opener,"open",side_effect=HTTPError("https://api.tvmaze.com/shows/1",429,"Limited",{"Retry-After":"2"},None)) as request:
            for _ in range(2):
                with self.assertRaises(CatalogError) as error:client.request("tvmaze","https://api.tvmaze.com/shows/1")
                self.assertEqual(error.exception.code,"rate_limited")
            request.assert_called_once()

    def test_transport_cannot_send_a_sources_credentials_to_another_registered_host(self):
        client=HTTPSClient()
        with patch.object(client._opener,"open") as request:
            with self.assertRaises(CatalogError):client.request("tmdb","https://api.tvmaze.com/shows/1",headers={"Authorization":"Bearer test-only"})
            with self.assertRaises(CatalogError):client.request("tvmaze","https://image.tmdb.org/t/p/w92/test.jpg",image=True)
            request.assert_not_called()

    def test_known_id_matching_and_import_use_the_existing_preview_and_local_images(self):
        item=self.add(source_provider="tvmaze",source_id="1",description="My own description")
        job=self.ok(self.api.create_matching_job([item["id"]],"auto",True));job=self.search_job(job)
        self.assertEqual(job["counts"]["review"],1)
        preview=self.ok(self.api.preview_matching_work(job["id"],0,0))
        self.assertIn("description",preview["protected"])
        result=self.ok(self.api.apply_matching_work(job["id"],0,0,preview["revision"],["description","genres","release_year","cover","source"],True))
        saved=result["item"]
        self.assertEqual((saved["title"],saved["description"],saved["status"]),(item["title"],"My own description","paused"))
        self.assertEqual(saved["release_year"],2000);self.assertTrue(saved["has_cover"])
        self.assertTrue((ROOT/saved["cover_path"]).is_relative_to(self.folder))
        self.assertEqual(saved["source_url"],source_url("tvmaze","1"))

    def test_fuzzy_fill_requires_review_and_a_known_id_fills_only_missing_fields(self):
        item=self.add(release_year=2000)
        job=self.ok(self.api.create_enrichment_job([item["id"]],True));self.assertEqual(job["sources"],{"tvmaze":1})
        self.assertEqual(self.http.calls,[]);job=self.search_job(job)
        self.assertEqual(job["counts"]["review"],1);self.assertEqual(self.ok(self.api.get_item(item["id"])),item)
        known=self.add(title="Fixture alternate name",source_provider="tvmaze",source_id="3",description="My own description")
        job=self.search_job(self.ok(self.api.create_enrichment_job([known["id"]],True)))
        self.assertEqual(job["counts"]["enriched"],1)
        saved=self.ok(self.api.get_item(known["id"]))
        self.assertEqual((saved["title"],saved["description"],saved["status"]),(known["title"],"My own description","paused"))
        self.assertEqual(saved["release_year"],2005);self.assertTrue(saved["has_cover"])

    def test_add_import_and_attribution_survive_json_and_zip_roundtrips(self):
        choices=self.ok(self.api.search_catalog("series","tt1234561","tvmaze"))
        saved=self.ok(self.api.import_catalog(choices["items"][0]["token"]))["item"]
        for kind in ("json","zip"):
            path=self.folder/("export."+kind);self.api._transfer.export(path,kind)
            target=LibraryAPI(self.folder/("target-"+kind)/"library.sqlite3",ROOT);self.ok(target.get_library())
            target._cover_manager.decoder=lambda _:dict(ok=True,width=48,height=72)
            preview=target._transfer.prepare(path,kind)
            self.ok(target.confirm_library_import(preview["token"],preview["revision"],True))
            manifest,_,_=target._transfer.snapshot(include_images=False)
            self.assertEqual(manifest["attributions"][0]["license"],"CC BY-SA 4.0")
            self.assertEqual(manifest["attributions"][0]["sources"],[saved["source_url"]])
            self.assertEqual(manifest["attributions"][0]["records"],[manifest["items"][0]["export_id"]])
        manifest,_,_=self.api._transfer.snapshot(False)
        manifest["attributions"][0]["notice"]="Earlier TVmaze attribution; saved text may be edited."
        self.assertEqual(len(self.api._transfer._manifest(json.dumps(manifest).encode())),1)
        manifest["attributions"][0]["license"]="Wrong license"
        with self.assertRaises(ValidationError):self.api._transfer._manifest(json.dumps(manifest).encode())

    def test_credential_fields_come_from_the_registry_and_removal_preserves_other_keys(self):
        source=Source("fixture","Fixture","Offline test source",("game",),("library_import",),"https://example.invalid/","Test only",
            credentials=(Credential("fixture_client_id","Client ID","text"),Credential("fixture_client_secret","Client secret")),auth="client_credentials")
        with patch.dict(SOURCES,{source.id:source}):
            self.ok(self.api.save_api_key("omdb","existing-test-value"))
            self.ok(self.api.save_source_credentials("fixture",dict(fixture_client_id="test-id",fixture_client_secret="test-secret")))
            settings=self.ok(self.api.get_settings())
            self.assertTrue(settings["sources"]["fixture"]["saved"])
            self.assertNotIn("test-secret",json.dumps(settings))
            self.ok(self.api.save_source_credentials("fixture",remove=True))
            self.assertTrue(self.ok(self.api.get_settings())["sources"]["omdb"]["saved"])
            self.assertFalse(self.ok(self.api.get_settings())["sources"]["fixture"]["saved"])

    def test_cover_only_provenance_keeps_tvmaze_attribution_after_another_primary_source(self):
        item=self.add(source_provider="tmdb",source_id="tv:99",description="Personal description")
        job=self.search_job(self.ok(self.api.create_matching_job([item["id"]],"tvmaze",True,"cover")))
        preview=self.ok(self.api.preview_matching_work(job["id"],0,0))
        saved=self.ok(self.api.apply_matching_work(job["id"],0,0,preview["revision"],["cover"],True))["item"]
        self.assertEqual((saved["source_provider"],saved["source_id"],saved["description"]),("tmdb","tv:99","Personal description"))
        manifest,_,_=self.api._transfer.snapshot(False)
        self.assertEqual(manifest["attributions"][0]["provider"],"tvmaze")
        self.assertTrue(any(row["source_provider"]=="tvmaze" for row in manifest["items"][0]["source_history"]))
