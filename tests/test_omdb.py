"""OMDb contract and isolated persistence; credentials below are synthetic."""

import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError

from feinlist.api import LibraryAPI
from feinlist.catalog_http import CatalogError, HTTPSClient, SafeRedirect
from feinlist.catalogs import OMDb, imdb_identifier, source_url
from tests.catalog_fixtures import FakeCatalogHTTP

ROOT = Path(__file__).resolve().parents[1]


class OMDbTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(dir=ROOT / ".cache/tmp")
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name)
        self.api = LibraryAPI(self.folder / "library.sqlite3", ROOT)
        self.assertTrue(self.api.get_library()["ok"])
        self.keys = self.folder / "api_keys.json"
        self.write_keys(omdb_api_key="fake-omdb",tmdb_access_token="fake-tmdb",rawg_api_key="fake-rawg",anilist_permission_granted=False)
        self.http = FakeCatalogHTTP()
        self.api._catalog.http = self.http
        self.api._cover_manager.decoder = lambda _: {"ok":True,"width":48,"height":72}
        self.adapter = OMDb(self.http,{"omdb_api_key":"fake-omdb"})

    def write_keys(self,**keys):
        self.keys.write_text(json.dumps(keys),encoding="utf-8")

    def search(self,category="movie",query="Synthetic",provider="omdb"):
        result = self.api.search_catalog(category,query,provider)
        self.assertTrue(result["ok"],result)
        return result["data"]["items"]

    def test_all_four_categories_use_omdb_without_anilist(self):
        for category,count in (("movie",1),("series",1),("anime",2),("cartoon",2)):
            rows = self.search(category)
            self.assertEqual(len(rows),count)
            self.assertTrue(all(r["source_provider"]=="omdb" and r["category"]==category for r in rows))
        self.assertTrue(all(p=="omdb" for p,u,k in self.http.calls))
        self.assertEqual([k["params"]["type"] for p,u,k in self.http.calls],["movie","series","movie","series","movie","series"])

    def test_title_search_uses_official_https_parameters_and_no_extra_detail_calls(self):
        rows = self.search(query="日本語 A & B")
        self.assertEqual(len(self.http.calls),1)
        provider,url,options = self.http.calls[0]
        self.assertEqual((provider,url),("omdb","https://www.omdbapi.com/"))
        self.assertEqual(options["params"],{"apikey":"fake-omdb","r":"json","s":"日本語 A & B","type":"movie","page":1})
        public = json.dumps(rows)
        self.assertNotIn("fake-omdb",public)
        self.assertNotIn("apikey",public)
        self.assertNotIn("_image",public)

    def test_details_use_selected_source_even_when_tmdb_is_configured(self):
        token = self.search()[0]["token"]
        result = self.api.catalog_details(token)
        self.assertTrue(result["ok"],result)
        item = result["data"]
        self.assertEqual(item["genres"],["Drama","Adventure"])
        self.assertEqual(item["release_year"],2021)
        self.assertIn("Новая строка",item["description"])
        self.assertNotIn("steal",item["description"])
        self.assertEqual(item["source_url"],"https://www.imdb.com/title/tt9000001/")
        self.assertEqual(self.http.calls[-1][2]["params"]["i"],"tt9000001")
        self.assertEqual(self.http.calls[-1][2]["params"]["plot"],"full")
        self.assertNotIn("Ratings",item)
        self.assertNotIn("imdbRating",item)
        self.api.catalog_details(token)
        self.assertEqual(len(self.http.calls),2)

    def test_imdb_id_search_is_detailed_and_reuses_response(self):
        row = self.search(query="tt9000001")[0]
        self.assertTrue(self.api.catalog_details(row["token"])["ok"])
        self.assertEqual(len(self.http.calls),1)
        self.assertEqual(self.http.calls[0][2]["params"]["i"],"tt9000001")
        self.assertEqual(self.search("series","tt9000001"),[])

    def test_automatic_fallback_and_explicit_sources_coexist(self):
        self.assertEqual(self.api.catalog_status("anime")["data"]["provider"],"tmdb")
        self.write_keys(omdb_api_key="fake-omdb",anilist_permission_granted=False)
        self.assertEqual(self.api.catalog_status("anime")["data"]["provider"],"omdb")
        self.assertEqual(self.search("anime",provider="auto")[0]["source_provider"],"omdb")
        self.assertFalse(self.api.catalog_status("movie","tmdb")["data"]["configured"])
        self.assertFalse(self.api.catalog_status("game")["data"]["configured"])

    def test_cache_is_separated_by_provider(self):
        tmdb = self.search(provider="tmdb")
        omdb = self.search()
        self.assertEqual(tmdb[0]["source_provider"],"tmdb")
        self.assertEqual(omdb[0]["source_provider"],"omdb")
        count = len(self.http.calls)
        self.assertEqual(self.search(),omdb)
        self.assertEqual(self.search(provider="tmdb"),tmdb)
        self.assertEqual(len(self.http.calls),count)
        self.assertEqual(self.search("game",provider="rawg")[0]["source_provider"],"rawg")

    def test_wrong_provider_category_pairs_are_rejected(self):
        for category,provider in (("game","omdb"),("movie","rawg"),("anime","anilist"),("movie","evil")):
            self.assertEqual(self.api.search_catalog(category,"Query",provider)["error"]["code"],"validation")
        self.assertEqual(self.http.calls,[])

    def test_missing_omdb_key_does_not_request_and_manual_add_still_works(self):
        self.write_keys(omdb_api_key="",rawg_api_key="fake-rawg")
        state = self.api.catalog_status("movie","omdb")["data"]
        self.assertFalse(state["configured"])
        self.assertIn("OMDb",state["message"])
        self.assertEqual(self.api.search_catalog("movie","Query","omdb")["error"]["code"],"not_configured")
        self.assertEqual(self.http.calls,[])
        self.assertTrue(self.api.add_item({"category":"movie","title":"Manual"})["ok"])

    def test_key_file_reloads_without_restart(self):
        self.write_keys(omdb_api_key="")
        self.assertFalse(self.api.catalog_status("movie","omdb")["data"]["configured"])
        self.write_keys(omdb_api_key="fake-replaced")
        self.search()
        self.assertEqual(self.http.calls[0][2]["params"]["apikey"],"fake-replaced")

    def test_na_fields_and_year_ranges_are_normalized(self):
        for value,expected in (("2020–2024",2020),("2020–",2020),("N/A",None),(None,None)):
            item = OMDb.normalize(dict(Title="Title",Year=value,imdbID="tt9000001",Type="series",Genre="N/A",Plot="N/A",Poster="N/A"),"anime")
            self.assertEqual(item["release_year"],expected)
            self.assertEqual((item["original_title"],item["genres"],item["description"],item["_image"]),("",[],"",None))

    def test_untrusted_posters_are_not_fetched(self):
        for url in ("http://m.media-amazon.com/images/x.jpg","https://evil.invalid/images/x.jpg","https://m.media-amazon.com.evil.invalid/images/x.jpg","https://m.media-amazon.com/images/../private","https://m.media-amazon.com/images/x.jpg?apikey=hidden","https://m.media-amazon.com/images/x.jpg#fragment"):
            item = OMDb.normalize(dict(Title="Title",imdbID="tt9000001",Type="movie",Poster=url),"movie")
            self.assertIsNone(item["_image"])

    def test_valid_imdb_poster_hosts_are_supported(self):
        for host in ("m.media-amazon.com","ia.media-imdb.com","images-na.ssl-images-amazon.com"):
            url = f"https://{host}/images/M/abc._V1_SX300.jpg"
            item = OMDb.normalize(dict(Title="Title",imdbID="tt9000001",Type="movie",Poster=url),"movie")
            self.assertEqual(item["_image"],url)

    def test_imdb_identifiers_and_open_links_are_strict(self):
        for bad in ("123","tt123","tt1234567/../../",None,True,"tt1234567?apikey=hidden"):
            with self.assertRaises(CatalogError): imdb_identifier(bad)
        self.assertEqual(source_url("omdb","tt12345678"),"https://www.imdb.com/title/tt12345678/")
        with patch("webbrowser.open",return_value=True) as opened:
            self.assertTrue(self.api.open_source("omdb","tt9000001","https://www.imdb.com/title/tt9000001/")["ok"])
            opened.assert_called_once_with("https://www.imdb.com/title/tt9000001/",new=2)
            opened.reset_mock()
            self.assertFalse(self.api.open_source("omdb","tt9000001","https://evil.invalid")["ok"])
            opened.assert_not_called()

    def test_not_found_200_is_empty_search_but_missing_details_are_404(self):
        self.assertEqual(self.search(query="Пусто"),[])
        with patch.object(self.http,"request",return_value={"Response":"False","Error":"Movie not found!"}):
            with self.assertRaises(CatalogError) as caught:
                self.adapter.details({"source_id":"tt9000001","category":"movie"})
            self.assertEqual(caught.exception.code,"http_404")

    def test_response_false_errors_are_sanitized_and_quota_cools_down(self):
        for message,code in (("Invalid API key! fake-secret","http_401"),("Request limit reached! fake-secret","rate_limited"),("Too many results. fake-secret","query"),("Failure fake-secret","provider_error")):
            with patch.object(self.http,"request",return_value={"Response":"False","Error":message}):
                result = self.api.search_catalog("movie",message,"omdb")
                self.assertEqual(result["error"]["code"],code)
                self.assertNotIn("fake-secret",json.dumps(result))
        self.assertEqual(self.http.last_cooldown,("omdb",60))

    def test_invalid_response_and_episodes_cannot_be_imported(self):
        for data in (None,[],{}, {"Response":"True","Search":{}}, {"Response":"True","Search":[{"Title":"Episode","Type":"episode","imdbID":"tt9000001"}]}):
            with patch.object(self.http,"request",return_value=data):
                result = self.api.search_catalog("movie",str(data),"omdb")
                self.assertTrue(not result["ok"] or result["data"]["items"]==[])

    def test_partial_animation_search_retains_successful_results_with_notice(self):
        original = self.http.request
        def request(provider,url,**kwargs):
            if kwargs["params"].get("type")=="series": raise CatalogError("timeout","Try later")
            return original(provider,url,**kwargs)
        with patch.object(self.http,"request",side_effect=request):
            result = self.api.search_catalog("anime","Partial","omdb")
        self.assertTrue(result["ok"],result)
        self.assertEqual(len(result["data"]["items"]),1)
        self.assertEqual(result["data"]["notice"],"Try later")

    def test_omdb_import_is_local_and_survives_offline_restart(self):
        row = self.search()[0]
        result = self.api.import_catalog(row["token"],"completed")
        self.assertTrue(result["ok"],result)
        item = result["data"]["item"]
        self.assertEqual((item["source_provider"],item["source_id"],item["status"]),("omdb","tt9000001","completed"))
        self.assertTrue(item["has_cover"])
        self.assertTrue((ROOT / item["cover_path"]).is_relative_to(self.folder / "posters/official/screen"))
        self.assertTrue(item["cover_url"].startswith("/local-posters/"))
        self.assertNotIn("fake-omdb",(self.folder / "library.sqlite3").read_bytes().decode("latin1"))
        restarted = LibraryAPI(self.folder / "library.sqlite3",ROOT)
        with patch.object(restarted._catalog.http,"request",side_effect=AssertionError("offline")):
            self.assertEqual(restarted.get_item(item["id"])["data"],item)

    def test_duplicate_imdb_id_is_blocked_across_categories(self):
        row = self.search()[0]
        self.assertTrue(self.api.import_catalog(row["token"])["ok"])
        anime = self.search("anime")[0]
        self.assertEqual(self.api.import_catalog(anime["token"])["error"]["code"],"already_exists")
        self.assertEqual(self.api.get_library()["data"]["total"],1)

    def test_linking_preserves_manual_text_status_and_cover(self):
        row = self.search()[0]
        manual = self.api.add_item({"category":"movie","title":row["title"],"status":"paused","description":"My text","cover_path":"web/assets/dune.svg","cover_mode":"user"})["data"]
        self.assertEqual(self.api.import_catalog(row["token"])["error"]["code"],"link_candidate")
        result = self.api.import_catalog(row["token"],"completed",manual["id"])
        self.assertTrue(result["ok"],result)
        item = result["data"]["item"]
        self.assertEqual((item["id"],item["status"],item["description"],item["cover_path"]),(manual["id"],"paused","My text",manual["cover_path"]))
        self.assertEqual(item["source_provider"],"omdb")
        self.assertFalse(any(k.get("image") for p,u,k in self.http.calls))

    def test_poster_failure_saves_metadata_and_can_be_retried(self):
        self.http.image_error = True
        row = self.search()[0]
        result = self.api.import_catalog(row["token"])
        self.assertTrue(result["ok"],result)
        self.assertTrue(result["data"]["warning"])
        self.assertFalse(result["data"]["item"]["has_cover"])
        self.http.image_error = False
        retried = self.api.retry_catalog_cover(result["data"]["item"]["id"])
        self.assertTrue(retried["ok"],retried)
        self.assertTrue(retried["data"]["has_cover"])

    def test_http_error_does_not_expose_omdb_key_or_request_url(self):
        client = HTTPSClient()
        error = HTTPError("https://www.omdbapi.com/?apikey=fake-secret",401,"fake-secret",{},io.BytesIO())
        with patch.object(client._opener,"open",side_effect=error):
            with self.assertRaises(CatalogError) as caught:
                client.request("omdb","https://www.omdbapi.com/",params={"apikey":"fake-secret"})
        self.assertNotIn("fake-secret",str(caught.exception))
        self.assertEqual(caught.exception.code,"http_401")
        with self.assertRaises(CatalogError):
            from urllib.request import Request
            SafeRedirect().redirect_request(Request("https://www.omdbapi.com/?apikey=fake-secret"),None,302,"",{},"https://m.media-amazon.com/images/x.jpg")


if __name__ == "__main__":
    unittest.main()
