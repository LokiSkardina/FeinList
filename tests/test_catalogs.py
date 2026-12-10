import io
import json
import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError, URLError
from urllib.request import Request

from feinlist.api import LibraryAPI
from feinlist.catalog_http import CatalogError, HTTPSClient, SafeRedirect, retry_seconds, safe_url
from feinlist.catalogs import AniList, TMDB, image_url, plain, source_url
from feinlist.storage import SCHEMA, LibraryStore
from tests.catalog_fixtures import FakeCatalogHTTP

ROOT=Path(__file__).resolve().parents[1]


class CatalogTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(dir=ROOT/".cache/tmp")
        self.addCleanup(self.temp.cleanup)
        self.folder=Path(self.temp.name)
        self.api=LibraryAPI(self.folder/"library.sqlite3",ROOT)
        self.api.get_library()
        self.keys=self.folder/"api_keys.json"
        # The consent flag is enabled ONLY with this in-memory fake transport.
        self.keys.write_text(json.dumps({"tmdb_access_token":"test-secret-tmdb","rawg_api_key":"test-secret-rawg","anilist_permission_granted":True}),encoding="utf-8")
        self.http=FakeCatalogHTTP()
        self.api._catalog.http=self.http
        self.api._cover_manager.decoder=lambda _:{"ok":True,"width":48,"height":72}

    def test_tmdb_imdb_search_uses_find_and_filters_work_type(self):
        adapter=TMDB(self.http,{"tmdb_access_token":"fixture-only"})
        response={"movie_results":[{"id":303,"title":"Fixture Film","release_date":"2001-01-01"}],
                  "tv_results":[{"id":404,"name":"Fixture Series","first_air_date":"2005-01-01"}]}
        for category,kind,expected in (("movie",None,["movie:303"]),("series",None,["tv:404"]),
                                       ("anime",None,["movie:303","tv:404"]),("cartoon","tv",["tv:404"])):
            with self.subTest(category=category,kind=kind),patch.object(self.http,"request",return_value=response) as request:
                rows,notice=adapter.search(category,"tt1234567",release_year=1990,media_type=kind)
                self.assertEqual([row["source_id"] for row in rows],expected)
                self.assertIsNone(notice)
                request.assert_called_once_with("tmdb","https://api.themoviedb.org/3/find/tt1234567",
                    params={"language":"en-US","external_source":"imdb_id"},headers={"Authorization":"Bearer fixture-only"})

    def test_tmdb_imdb_search_keeps_empty_results_and_source_errors(self):
        adapter=TMDB(self.http,{"tmdb_access_token":"fixture-only"})
        with patch.object(self.http,"request",return_value={"movie_results":[],"tv_results":[]}):
            self.assertEqual(adapter.search("anime","tt1234567"),([],None))
        with patch.object(self.http,"request",side_effect=CatalogError("connection","Fixture unavailable")):
            with self.assertRaises(CatalogError) as caught:adapter.search("movie","tt1234567")
            self.assertEqual(caught.exception.code,"connection")

    def search(self,category="movie",query="История"):
        result=self.api.search_catalog(category,query)
        self.assertTrue(result["ok"],result)
        return result["data"]["items"]

    def choose(self,category="movie",query="История"):
        token=self.search(category,query)[0]["token"]
        detail=self.api.catalog_details(token)
        self.assertTrue(detail["ok"],detail)
        return token,detail["data"]

    def test_five_categories_use_expected_official_adapters(self):
        for category,provider in (("movie","tmdb"),("series","tmdb"),("cartoon","tmdb"),("anime","tmdb"),("game","rawg")):
            rows=self.search(category,"Анимация" if category=="cartoon" else "日本語")
            self.assertTrue(rows)
            self.assertEqual(rows[0]["source_provider"],provider)
            self.assertEqual(rows[0]["category"],category)
        self.assertFalse(any(provider=="anilist" for provider,url,kw in self.http.calls))

    def test_anime_uses_tmdb_movie_and_tv_with_anilist_disabled(self):
        self.keys.write_text(json.dumps({"tmdb_access_token":"test-only","anilist_permission_granted":False}),encoding="utf-8")
        rows=self.search("anime","Аниме")
        self.assertEqual({item["source_id"] for item in rows},{"movie:404","tv:404"})
        self.assertTrue(all(item["source_provider"]=="tmdb" and item["category"]=="anime" for item in rows))
        self.assertEqual({url.rsplit('/',1)[-1] for provider,url,kw in self.http.calls},{"movie","tv"})
        imported=self.api.import_catalog(rows[0]["token"])
        self.assertTrue(imported["ok"],imported)
        self.assertEqual(imported["data"]["item"]["category"],"anime")
        self.assertEqual(imported["data"]["item"]["source_provider"],"tmdb")
        self.assertFalse(any(provider=="anilist" for provider,url,kw in self.http.calls))

    def test_anime_ranks_japanese_animation_without_hiding_incomplete_metadata(self):
        rows=[{"id":1,"title":"Drama","original_language":"ja","genre_ids":[18]},
              {"id":2,"title":"Animation","original_language":"en","genre_ids":[16]},
              {"id":3,"title":"Anime","original_language":"ja","genre_ids":[16]}]
        with patch.object(self.http,"request",return_value={"results":rows}):
            found,_=TMDB(self.http,{"tmdb_access_token":"fake"}).search("anime","Search")
        self.assertEqual(found[0]["title"],"Anime")
        self.assertEqual({item["title"] for item in found},{"Drama","Animation","Anime"})

    def test_cartoons_include_movie_and_tv_and_distinguish_tmdb_ids(self):
        rows=self.search("cartoon","Анимация")
        self.assertEqual({row["source_id"] for row in rows},{"movie:303","tv:303"})
        self.assertEqual({row["type_label"] for row in rows},{"Movie","Series"})

    def test_same_titles_have_distinct_years_and_selection_tokens(self):
        rows=self.search(query="Два названия")
        self.assertEqual([row["release_year"] for row in rows],[1984,2024])
        self.assertNotEqual(rows[0]["token"],rows[1]["token"])

    def test_metadata_local_image_and_restart_without_network(self):
        token,detail=self.choose()
        response=self.api.import_catalog(token,"completed")
        self.assertTrue(response["ok"],response)
        item=response["data"]["item"]
        self.assertEqual((item["release_year"],item["genres"],item["status"]),(2021,["Драма"],"completed"))
        self.assertIn("Новая строка",item["description"])
        self.assertNotIn("steal",item["description"])
        self.assertTrue(item["has_cover"])
        self.assertEqual(item["cover_mode"],"auto")
        path=ROOT/item["cover_path"]
        self.assertTrue(path.is_relative_to(self.folder/"posters/official/screen"))
        restarted=LibraryAPI(self.folder/"library.sqlite3",ROOT)
        with patch("feinlist.catalog_http.HTTPSClient.request",side_effect=AssertionError("Offline")):
            self.assertEqual(restarted.get_item(item["id"])["data"],item)

    def test_rawg_excludes_ratings_platforms_hours_and_other_unwanted_fields(self):
        token,details=self.choose("game")
        self.assertEqual(details["source_url"],"https://rawg.io/games/catalog-game")
        for field in ("metacritic","ratings","playtime","platforms","stores"):
            self.assertNotIn(field,details)
        item=self.api.import_catalog(token)["data"]["item"]
        self.assertEqual(item["genres"],["RPG"])

    def test_empty_query_does_not_request_and_search_is_cached(self):
        self.assertEqual(self.search(query="   "),[])
        self.assertEqual(self.http.calls,[])
        self.search(); count=len(self.http.calls); self.search()
        self.assertEqual(len(self.http.calls),count)

    def test_missing_keys_and_anilist_disabled_never_call_network(self):
        self.keys.write_text(json.dumps({"anilist_permission_granted":False}),encoding="utf-8")
        for category in ("movie","series","cartoon","game","anime"):
            status=self.api.catalog_status(category)
            self.assertEqual(status["data"]["configured"],category in ("series","cartoon","anime"))
            for provider in (("rawg",) if category=="game" else ("tmdb","omdb")):
                self.assertEqual(self.api.search_catalog(category,"История",provider)["error"]["code"],"not_configured")
        self.assertEqual(self.http.calls,[])
        manual=self.api.add_item({"title":"Без сети","category":"game"})
        self.assertTrue(manual["ok"],manual)

    def test_absent_key_file_keeps_all_categories_and_manual_add_available(self):
        self.keys.unlink()
        for category in ("movie","series","anime","cartoon","game"):
            result=self.api.catalog_status(category)
            self.assertTrue(result["ok"],result)
            self.assertEqual(result["data"]["configured"],category in ("series","anime","cartoon"))
            if category in ("movie","game"):
                self.assertIn("not configured",result["data"]["message"])
                self.assertEqual(self.api.search_catalog(category,"Проверка")["error"]["code"],"not_configured")
        self.assertEqual(self.http.calls,[])
        self.assertTrue(self.api.add_item({"title":"Без ключей","category":"anime"})["ok"])

    def test_no_secret_in_public_responses_or_config_errors(self):
        payload=json.dumps([self.api.catalog_status("movie"),self.api.search_catalog("movie","История")])
        self.assertNotIn("test-secret",payload)
        self.keys.write_text('{"tmdb_access_token":"secret-unclosed',encoding="utf-8")
        with patch("feinlist.api.logging.exception") as logging:
            result=self.api.catalog_status("movie")
        self.assertEqual(result["error"]["code"],"configuration")
        self.assertNotIn("secret-unclosed",json.dumps(result)); logging.assert_not_called()

    def test_duplicate_external_identity_is_blocked_across_categories(self):
        token,_=self.choose()
        saved=self.api.import_catalog(token)["data"]["item"]
        duplicate=self.api.import_catalog(token)
        self.assertEqual(duplicate["error"]["code"],"already_exists")
        self.assertEqual(duplicate["duplicates"][0]["id"],saved["id"])
        self.api.update_item(saved["id"],{"category":"cartoon","title":"Моё название"})
        self.assertEqual(self.api.import_catalog(token)["error"]["code"],"already_exists")
        self.assertEqual(self.api.get_library()["data"]["total"],1)

    def test_link_preserves_user_text_status_id_dates_and_cover(self):
        token,detail=self.choose()
        manual=self.api.add_item({"title":"Catalog Movie","category":"movie","status":"paused","description":"Моё описание","cover_path":"web/assets/dune.svg","cover_mode":"user"})["data"]
        conflict=self.api.import_catalog(token,"completed")
        self.assertEqual(conflict["error"]["code"],"link_candidate")
        linked=self.api.import_catalog(token,"completed",manual["id"])["data"]["item"]
        for field in ("id","title","description","status","created_at","cover_path","cover_mode"):
            self.assertEqual(linked[field],manual[field],field)
        self.assertEqual(linked["release_year"],2021)
        self.assertEqual(linked["genres"],["Драма"])
        self.assertEqual(linked["source_id"],"movie:101")
        self.assertEqual(self.api.get_library()["data"]["total"],1)

    def test_link_fills_missing_description_but_preserves_explicit_clear(self):
        token,detail=self.choose()
        manual=self.api.add_item({"title":"Catalog Movie","category":"movie"})["data"]
        linked=self.api.import_catalog(token,None,manual["id"])["data"]["item"]
        self.assertTrue(linked["description"])
        self.api.delete_item(linked["id"],True)
        manual=self.api.add_item({"title":"Catalog Movie","category":"movie","description":"Убрано"})["data"]
        self.api.update_item(manual["id"],{"description":""})
        self.assertEqual(self.api.import_catalog(token,None,manual["id"])["data"]["item"]["description"],"")

    def test_no_cover_restore_after_intentional_removal_and_retry_preserves_text(self):
        token,_=self.choose()
        self.http.image_error=True
        response=self.api.import_catalog(token)
        item=response["data"]["item"]
        self.assertFalse(item["has_cover"]); self.assertTrue(response["data"]["warning"])
        self.http.image_error=False
        self.api.update_item(item["id"],{"title":"Мой текст","description":"Моё описание","category":"game"})
        retried=self.api.retry_catalog_cover(item["id"])
        self.assertTrue(retried["ok"],retried)
        self.assertTrue(retried["data"]["has_cover"])
        self.assertEqual(retried["data"]["description"],"Моё описание")
        self.api.set_cover(item["id"],remove=True)
        count=len(self.http.calls)
        self.assertFalse(self.api.retry_catalog_cover(item["id"])["data"]["has_cover"])
        self.assertEqual(len(self.http.calls),count)

    def test_identical_cover_data_is_not_saved_twice(self):
        movie=self.api.import_catalog(self.choose()[0])["data"]["item"]
        game=self.api.import_catalog(self.choose("game")[0])["data"]["item"]
        self.assertNotEqual(movie["cover_path"],game["cover_path"])
        self.assertEqual(Path(movie["cover_path"]).name,Path(game["cover_path"]).name)
        repeated=self.api._cover_manager.store_catalog((ROOT/movie["cover_path"]).read_bytes(),".png","movie")
        self.assertEqual(repeated,movie["cover_path"])
        self.assertEqual(len(list((self.folder/"posters/official").rglob("*.png"))),2)

    def test_retry_restores_a_missing_catalog_cover_without_changing_metadata(self):
        item=self.api.import_catalog(self.choose()[0])["data"]["item"]
        path=ROOT/item["cover_path"]
        path.unlink()  # Only this test's temporary cover directory.
        self.assertFalse(self.api.get_item(item["id"])["data"]["has_cover"])
        result=self.api.retry_catalog_cover(item["id"])
        self.assertTrue(result["ok"],result)
        restored=result["data"]
        self.assertTrue(restored["has_cover"])
        self.assertTrue(path.is_file())
        for field in ("title","description","category","status","source_id","cover_mode","created_at"):
            self.assertEqual(restored[field],item[field],field)

    def test_retry_does_not_replace_a_manual_cover_saved_during_download(self):
        item=self.api.import_catalog(self.choose()[0])["data"]["item"]
        (ROOT/item["cover_path"]).unlink()
        manual=self.folder/"covers/manual.png"
        manual.write_bytes((ROOT/"tests/fixtures/sample.png").read_bytes())
        def download(_):
            saved=self.api.update_item(item["id"],{"cover_mode":"user","cover_path":manual.relative_to(ROOT).as_posix()})
            self.assertTrue(saved["ok"],saved)
            return item["cover_path"],None
        with patch.object(self.api._catalog,"_download",side_effect=download):
            result=self.api.retry_catalog_cover(item["id"])
        self.assertTrue(result["ok"],result)
        self.assertEqual((result["data"]["cover_mode"],result["data"]["cover_path"]),("user",manual.relative_to(ROOT).as_posix()))

    def test_invalid_image_or_network_error_never_loses_other_records(self):
        original=self.api.add_item({"title":"Моя запись","category":"anime"})["data"]
        token,_=self.choose()
        with patch.object(self.api._cover_manager,"store_catalog",side_effect=OSError("full")):
            response=self.api.import_catalog(token)
        self.assertTrue(response["ok"])
        self.assertFalse(response["data"]["item"]["has_cover"])
        self.assertEqual(self.api.get_item(original["id"])["data"],original)
        self.http.failure=CatalogError("http_503","Unavailable")
        self.assertEqual(self.api.search_catalog("game","Другой запрос")["error"]["code"],"http_503")

    def test_link_cannot_rebind_other_imported_or_unrelated_record(self):
        token,_=self.choose()
        other=self.api.add_item({"title":"Непохожее название","category":"movie"})["data"]
        self.assertFalse(self.api.import_catalog(token,None,other["id"])["ok"])
        self.assertEqual(self.api.get_item(other["id"])["data"],other)

    def test_parallel_imports_have_one_identity(self):
        token,_=self.choose()
        with ThreadPoolExecutor(max_workers=2) as pool:
            results=list(pool.map(lambda _:self.api.import_catalog(token),range(2)))
        self.assertEqual(sum(result["ok"] for result in results),1)
        self.assertEqual(self.api.get_library()["data"]["total"],1)

    def test_tmdb_description_falls_back_to_translation_without_extra_request(self):
        http=FakeCatalogHTTP()
        response=http.request("tmdb","https://api.themoviedb.org/3/movie/101")
        response["overview"]=""
        response["translations"]={"translations":[{"iso_639_1":"en","data":{"overview":"English fallback"}}]}
        with patch.object(http,"request",return_value=response):
            details=TMDB(http,{"tmdb_access_token":"fake"}).details({"source_id":"movie:101","category":"movie"})
        self.assertEqual(details["description"],"English fallback")

    def test_missing_animation_genre_is_not_excluded_and_partial_search_is_reported(self):
        real=self.http.request
        def response(provider,url,**kwargs):
            result=real(provider,url,**kwargs)
            if url.endswith('/movie'):
                result['results'][0]['genre_ids']=[]
            return result
        with patch.object(self.http,'request',side_effect=response):
            rows=self.search('cartoon','Анимация')
        self.assertEqual(len(rows),2)
        self.assertEqual(rows[0]['source_id'],'tv:303')
        self.api._catalog._searches.clear()
        def partial(provider,url,**kwargs):
            if url.endswith('/movie'): raise CatalogError('http_503','Movie temporarily unavailable')
            return real(provider,url,**kwargs)
        with patch.object(self.http,'request',side_effect=partial):
            result=self.api.search_catalog('cartoon','Другой поиск')
        self.assertTrue(result['ok'],result)
        self.assertTrue(result['data']['notice'])
        self.assertTrue(result['data']['items'])

    def test_catalog_copy_failure_can_be_retried_without_referencing_partial_file(self):
        token,_=self.choose()
        with patch('feinlist.covers.os.fsync',side_effect=OSError('full')):
            response=self.api.import_catalog(token)
        self.assertTrue(response['ok'])
        item=response['data']['item']
        self.assertIsNone(item['cover_path'])
        retried=self.api.retry_catalog_cover(item['id'])
        self.assertTrue(retried['ok'],retried)
        self.assertTrue(retried['data']['has_cover'])
        cover=ROOT/retried['data']['official_cover_path']
        self.assertTrue(cover.is_file())
        self.assertEqual(len(list(cover.parent.glob('cat-*.png'))),1)

    def test_html_is_plain_text_and_unsafe_urls_and_source_ids_are_rejected(self):
        self.assertEqual(plain('<p>Safe<br>Text</p><script>alert(1)</script>'),"Safe\nText")
        for url in ("http://image.tmdb.org/test.jpg","https://evil.invalid/a.jpg","https://image.tmdb.org:90/a.jpg","https://user:pass@image.tmdb.org/a.jpg"):
            with self.assertRaises(CatalogError): safe_url(url,{"image.tmdb.org"})
        self.assertIsNone(image_url("https://media.rawg.io/media/../private.png","media.rawg.io","/media/"))
        with self.assertRaises(CatalogError): source_url("tmdb","movie:1/../../x")
        with self.assertRaises(CatalogError): SafeRedirect().redirect_request(Request("https://api.rawg.io/api/games?key=secret"),None,302,"",{},"https://evil.invalid/")

    def test_source_links_open_only_official_pages_and_never_arbitrary_urls(self):
        with patch("webbrowser.open",return_value=True) as browser:
            self.assertTrue(self.api.open_source("rawg","505","https://rawg.io/games/catalog-game")["ok"])
            browser.assert_called_once_with("https://rawg.io/games/catalog-game",new=2)
            browser.reset_mock()
            self.assertFalse(self.api.open_source("rawg","505","https://evil.invalid")["ok"])
            self.assertFalse(self.api.open_source("tmdb","movie:101","https://www.themoviedb.org/movie/9")["ok"])
            browser.assert_not_called()


class TransportTests(unittest.TestCase):
    def test_bounded_response_and_bad_json_are_rejected_without_body_in_errors(self):
        for headers,body in (({'Content-Length':str(3*1024*1024)},b''),({},b'private-invalid-json')):
            client=HTTPSClient()
            response=io.BytesIO(body); response.headers=headers
            with patch.object(client._opener,'open',return_value=response):
                with self.assertRaises(CatalogError) as error: client.request('tmdb','https://api.themoviedb.org/3/search/movie')
            self.assertNotIn('private',str(error.exception))

    def test_graphql_retry_after_from_http_200_is_honored(self):
        client=HTTPSClient()
        response=io.BytesIO(b'{"errors":[{"status":429}]}');response.headers={'Retry-After':'125'}
        with patch.object(client._opener,'open',return_value=response):
            result=client.request('anilist','https://graphql.anilist.co',payload={'query':'test'})
        with self.assertRaises(CatalogError) as error: client.graphql_error(result['errors'])
        self.assertEqual(error.exception.retry_after,125)

    def test_http_errors_are_structured_secret_free_and_429_has_cooldown(self):
        for status in (401,403,404,429,500):
            client=HTTPSClient()
            error=HTTPError("https://api.rawg.io/api/games?key=SECRET",status,"SECRET",{"Retry-After":"120"},io.BytesIO())
            with patch.object(client._opener,"open",side_effect=error):
                with self.assertRaises(CatalogError) as result:
                    client.request("rawg","https://api.rawg.io/api/games",params={"key":"SECRET"})
            self.assertNotIn("SECRET",str(result.exception))
            if status==429:
                self.assertEqual(result.exception.retry_after,120)
                with patch.object(client._opener,"open") as network:
                    with self.assertRaises(CatalogError): client.request("rawg","https://api.rawg.io/api/games")
                    network.assert_not_called()

    def test_graphql_http_200_errors_and_rate_limit_are_not_success(self):
        client=HTTPSClient()
        with self.assertRaises(CatalogError) as result: client.graphql_error([{"status":429,"message":"secret"}])
        self.assertEqual(result.exception.code,"rate_limited")
        http=FakeCatalogHTTP()
        with patch.object(http,"request",return_value={"errors":[{"message":"Error"}],"data":None}):
            with self.assertRaises(CatalogError): AniList(http,{}).search("anime","Test")

    def test_timeout_connection_retry_after_and_no_arbitrary_http(self):
        for error in (TimeoutError("secret"),URLError("secret")):
            client=HTTPSClient()
            with patch.object(client._opener,"open",side_effect=error):
                with self.assertRaises(CatalogError) as result: client.request("tmdb","https://api.themoviedb.org/3/search/movie")
            self.assertNotIn("secret",str(result.exception))
        self.assertEqual(retry_seconds("invalid"),60)
        self.assertEqual(retry_seconds("0"),1)


class Migration4Tests(unittest.TestCase):
    def test_v3_migration_preserves_rows_and_copies_database(self):
        with tempfile.TemporaryDirectory(dir=ROOT/".cache/tmp") as folder:
            database=Path(folder)/"library.sqlite3"
            with closing(sqlite3.connect(database)) as con,con:
                con.execute(SCHEMA)
                con.execute("INSERT INTO library_items (id,category,title,created_at,updated_at) VALUES (17,'movie','Сохранить','old','old')")
                con.execute("PRAGMA user_version=3")
                before=con.execute("SELECT * FROM library_items").fetchall()
            LibraryStore(database).initialize()
            with closing(sqlite3.connect(database)) as con:
                self.assertEqual(con.execute("SELECT * FROM library_items").fetchall(),before)
                self.assertEqual(con.execute("PRAGMA user_version").fetchone()[0],5)
                self.assertEqual(con.execute("SELECT * FROM manual_edits").fetchall(),[(17,"description")])
                self.assertEqual(con.execute("PRAGMA integrity_check").fetchone()[0],"ok")
            self.assertEqual(len(list(Path(folder).glob("migrations/library-v3-*.sqlite3"))),1)
