import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from contextlib import closing
from unittest.mock import patch

from feinlist.api import LibraryAPI
from feinlist.catalog_http import CatalogError
from feinlist.covers import image_info
from feinlist.steam import parse_profile
from feinlist.storage import STATUSES, SCHEMA, SCHEMA_VERSION, ImportConflict, ValidationError, connect
from .steam_fixtures import STEAM_ID, SteamHTTP, game

ROOT=Path(__file__).resolve().parents[1]
TMP=ROOT/".cache/tmp"
TMP.mkdir(parents=True,exist_ok=True)


class SteamTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(dir=TMP);self.addCleanup(self.temp.cleanup)
        self.folder=Path(self.temp.name)
        self.api=self.make_api(self.folder)
        self.http=SteamHTTP();self.api._catalog.http=self.http
        self.api.save_api_key("steam","test-only")

    def make_api(self,folder):
        folder.mkdir(parents=True,exist_ok=True)
        api=LibraryAPI(folder/"library.sqlite3",ROOT)
        self.assertTrue(api.get_library()["ok"])
        def decode(url):
            import base64
            info=image_info(base64.b64decode(url.split(",",1)[1]), ".jpg")
            return {"ok":True,"width":info["width"],"height":info["height"]}
        api._cover_manager.decoder=decode
        return api

    def prepare(self,profile=STEAM_ID):
        value=self.api.prepare_steam_import(profile)
        self.assertTrue(value["ok"],value)
        return value["data"]

    def review(self,p,changes=None,**kwargs):
        value=self.api.review_steam_import(p["token"],p["page"],changes,**kwargs)
        self.assertTrue(value["ok"],value)
        return value["data"]

    def commit(self,p,images=False):
        value=self.api.confirm_steam_import(p["token"],p["revision"],True,images)
        self.assertTrue(value["ok"],value)
        return value["data"]

    def test_profile_formats_and_rejection_without_arbitrary_url_fetches(self):
        for value in (STEAM_ID,"steamcommunity.com/profiles/"+STEAM_ID,"https://www.steamcommunity.com/profiles/"+STEAM_ID+"/"):
            self.assertEqual(parse_profile(value),("steamid",STEAM_ID))
        self.assertEqual(parse_profile("https://steamcommunity.com/id/test-profile/"),("vanity","test-profile"))
        for value in ("https://evil.invalid/id/user","https://steamcommunity.com.evil.invalid/id/user","https://user:password@steamcommunity.com/id/user","https://steamcommunity.com/id/user?key=x","https://steamcommunity.com/id/user#fragment","steamcommunity.com/groups/user","steamcommunity.com/id/../user","12345","103582791400000001","steamcommunity.com/id/user\n"):
            with self.subTest(value=value):
                with self.assertRaises(ValidationError):parse_profile(value)
        self.assertEqual(self.http.calls,[])

    def test_missing_key_and_settings_do_not_fetch_or_reveal_keys(self):
        self.api.save_api_key("steam",remove=True)
        result=self.api.prepare_steam_import(STEAM_ID)
        self.assertEqual(result["error"]["code"],"not_configured")
        self.assertEqual(self.http.calls,[])
        self.api.save_api_key("omdb","another-test-only")
        self.api.save_api_key("steam","test-only")
        settings=self.api.get_settings()
        self.assertNotIn("test-only",json.dumps(settings))
        keys=json.loads(self.api._configuration.keys.read_text())
        self.assertEqual(set(keys),{"omdb_api_key","steam_api_key"})
        self.assertEqual(self.api.check_source("steam")["error"]["code"],"validation")
        self.assertEqual(self.http.calls,[])

    def test_vanity_resolution_and_initial_status_only_no_rawg(self):
        self.http.games=[game(10,played=1),game(20,"No playtime"),{"appid":30,"name":"Missing time"},game(40,"Invalid time",played="1")]
        before=self.api._store.path.read_bytes()
        p=self.prepare("steamcommunity.com/id/test-profile")
        self.assertEqual([row["status"] for row in p["rows"]],["played",None,None,None])
        self.assertEqual(len(self.http.calls),2)
        self.assertTrue(all(call[0]=="steam" for call in self.http.calls))
        self.assertEqual(self.api._store.path.read_bytes(),before)
        self.assertEqual(self.commit(p)["added"],4)
        manifest,_,_=self.api._transfer.snapshot(False)
        portable=json.dumps(manifest)
        for value in (STEAM_ID,"playtime_forever","test-only"):self.assertNotIn(value,portable)

    def test_private_unavailable_empty_invalid_key_and_rate_limit(self):
        self.http.response={}
        self.assertEqual(self.api.prepare_steam_import(STEAM_ID)["error"]["code"],"profile_unavailable")
        self.http.response={"game_count":0}
        p=self.prepare();self.assertEqual(p["total"],0)
        self.assertFalse(self.api.confirm_steam_import(p["token"],p["revision"],True)["ok"])
        self.http.response=None
        self.http.vanity_success=False
        self.assertEqual(self.api.prepare_steam_import("steamcommunity.com/id/missing")["error"]["code"],"profile_not_found")
        for code in ("http_401","http_403","rate_limited","timeout","connection"):
            self.http.steam_failure=CatalogError(code,"Source unavailable")
            result=self.api.prepare_steam_import(STEAM_ID)
            self.assertEqual(result["error"]["code"],code)
            self.assertNotIn("test-only",json.dumps(result))
        self.assertEqual(self.api.get_library()["data"]["total"],0)

    def test_documented_public_endpoints_and_backend_only_parameters(self):
        with patch.object(self.http,"request",wraps=self.http.request) as request:
            self.prepare("steamcommunity.com/id/test-profile")
            calls=request.call_args_list
        self.assertEqual(len(calls),2)
        self.assertEqual(calls[0].args[:2],("steam","https://api.steampowered.com/ISteamUser/ResolveVanityURL/v1/"))
        self.assertEqual(calls[0].kwargs["params"]["vanityurl"],"test-profile")
        self.assertEqual(calls[1].args[1],"https://api.steampowered.com/IPlayerService/GetOwnedGames/v1/")
        params=calls[1].kwargs["params"]
        self.assertEqual(json.loads(params["input_json"]),{"steamid":STEAM_ID,"include_appinfo":True,"include_played_free_games":True})
        self.assertNotIn("language",params)

    def test_unexpected_transport_error_cannot_leak_credentials_to_ui_or_logs(self):
        with patch.object(self.http,"request",side_effect=RuntimeError("Synthetic secret-bearing URL")),patch("feinlist.api.logging.exception") as log:
            result=self.api.prepare_steam_import(STEAM_ID)
        self.assertEqual(result["error"]["code"],"connection")
        self.assertNotIn("secret-bearing",json.dumps(result));log.assert_not_called()

    def test_import_ignores_optional_image_service_rate_limit(self):
        self.http.games=[game(100+index,"Icon "+str(index),image=True) for index in range(5)]
        p=self.prepare();self.http.steam_failure=CatalogError("rate_limited","Source limit",60)
        result=self.commit(p,True)
        self.assertEqual((result["added"],result["image_failures"]),(5,0))
        self.assertEqual(len(result["artwork_ids"]),5)
        self.assertEqual(len(self.http.calls),1)

    def test_old_version2_export_without_game_links_can_still_be_restored(self):
        self.api.add_item({"title":"Old export game","category":"game","status":"completed"})
        manifest,_,_=self.api._transfer.snapshot(False)
        manifest["version"]=2
        for row in manifest["items"]:row.pop("game_sources",None)
        path=self.folder/"old-v2.json";path.write_text(json.dumps(manifest),encoding="utf-8")
        target=self.make_api(self.folder/"legacy")
        preview=target._transfer.prepare(path,"json")
        self.assertEqual(target._transfer.commit(preview["token"],preview["revision"],True)["added"],1)

    def test_malformed_records_unavailable_title_and_repeated_appids(self):
        for response in ({"game_count":1,"games":[]},{"game_count":True},{"game_count":1,"games":[{"appid":False,"name":"Invalid"}]}):
            self.http.response=response
            self.assertEqual(self.api.prepare_steam_import(STEAM_ID)["error"]["code"],"invalid_response")
        self.http.response=None
        self.http.games=[game(),game(),{"appid":20}]
        p=self.prepare();self.assertEqual((p["total"],p["unavailable"]),(1,1))

    def test_new_game_selection_and_all_game_statuses(self):
        self.http.games=[game(index+1,"Game "+str(index)) for index in range(6)]
        p=self.prepare();p=self.review(p,bulk="none")
        self.assertEqual(p["counts"]["selected"],0)
        p=self.review(p,bulk="new");self.assertEqual(p["counts"]["selected"],6)
        for index,status in enumerate((None,*STATUSES)):
            p=self.review(p,[{"index":index,"status":status}])
        p=self.review(p,[{"index":0,"include":False}])
        self.assertFalse(p["rows"][0]["include"])
        p=self.review(p,[{"index":0,"include":True}])
        self.assertEqual(self.commit(p)["added"],6)
        self.assertEqual({row["status"] for row in self.api.get_library()["data"]["items"]},{None,*STATUSES})

    def test_manual_and_rawg_matches_link_without_any_work_field_changes(self):
        original=self.api.add_item({"category":"game","title":"Portal 2","status":"completed","description":"My description","cover_mode":"none","source_provider":"rawg","source_id":"4200"})["data"]
        self.http.games=[game(620,"Portal™ 2",played=100)]
        p=self.prepare();self.assertEqual(p["rows"][0]["state"],"review")
        self.assertEqual(p["counts"]["selected"],0)
        self.assertEqual(p["rows"][0]["matches"][0]["id"],original["id"])
        p=self.review(p,[{"index":0,"link_id":original["id"],"include":True}])
        result=self.commit(p,True);self.assertEqual((result["added"],result["linked"]),(0,1))
        self.assertEqual(self.api.get_item(original["id"])["data"],original)
        self.assertEqual(len(self.http.calls),1)
        p=self.prepare();self.assertEqual((p["counts"]["duplicates"],p["counts"]["selected"]),(1,0))
        self.api.update_item(original["id"],{"title":"My renamed game"})
        p=self.prepare();self.assertEqual(p["counts"]["duplicates"],1)

    def test_ambiguous_names_require_choice_and_different_game_confirmation(self):
        a=self.api.add_item({"category":"game","title":"Same game","release_year":1998})["data"]
        b=self.api.add_item({"category":"game","title":"Same game","release_year":2020})["data"]
        self.http.games=[game(10,"Same game")]
        p=self.prepare();self.assertEqual(len(p["rows"][0]["matches"]),2)
        p=self.review(p,[{"index":0,"include":True}])
        self.assertFalse(self.api.confirm_steam_import(p["token"],p["revision"],True)["ok"])
        p=self.review(p,[{"index":0,"link_id":b["id"],"include":True}])
        self.assertEqual(self.commit(p)["linked"],1)
        self.assertEqual(self.api.get_library()["data"]["total"],2)
        self.http.games=[game(20,"Same game")];p=self.prepare()
        p=self.review(p,[{"index":0,"separate":True,"link_id":None,"include":True}])
        self.assertEqual(self.commit(p)["added"],1)

    def test_local_search_can_link_a_different_title_without_translation_guessing(self):
        original=self.api.add_item({"category":"game","title":"Моя игра","status":"dropped"})["data"]
        self.http.games=[game(10,"My game")]
        p=self.prepare();self.assertEqual(p["rows"][0]["state"],"new")
        candidates=self.api.steam_link_candidates("Моя")["data"]
        self.assertEqual(candidates["items"][0]["id"],original["id"])
        p=self.review(p,[{"index":0,"link_id":original["id"],"include":True}])
        self.assertEqual(self.commit(p)["linked"],1)
        self.assertEqual(self.api.get_item(original["id"])["data"],original)

    def test_confirmation_cancel_stale_revision_and_concurrent_change(self):
        p=self.prepare()
        self.assertFalse(self.api.confirm_steam_import(p["token"],p["revision"])["ok"])
        changed=self.review(p,[{"index":0,"status":"played"}])
        self.assertFalse(self.api.confirm_steam_import(p["token"],p["revision"],True)["ok"])
        self.api.add_item({"title":"Another game","category":"game"})
        self.assertFalse(self.api.confirm_steam_import(changed["token"],changed["revision"],True)["ok"])
        self.api.discard_steam_import(p["token"])
        self.assertFalse(self.api.review_steam_import(p["token"])["ok"])
        self.assertEqual(self.api.get_library()["data"]["total"],1)

    def test_artwork_option_never_fetches_icons_or_blocks_metadata(self):
        self.http.games=[game(image=True)]
        p=self.prepare();result=self.commit(p,True)
        self.assertEqual(result["images"],0)
        item=self.api.get_library()["data"]["items"][0]
        self.assertFalse(item["has_cover"])
        self.assertEqual(result["artwork_ids"],[item["id"]])
        self.http.games=[game(20,"Icon error",image=True)]
        self.http.image_failure=True
        result=self.commit(self.prepare(),True)
        self.assertEqual((result["added"],result["image_failures"]),(1,0))
        self.http.games=[game(30+index,"Many icons "+str(index),image=True) for index in range(26)]
        p=self.prepare()
        self.assertEqual(self.commit(p,True)["added"],26)
        self.assertFalse(any(call[2] for call in self.http.calls))

    def test_json_zip_restore_keeps_played_and_cross_source_identity(self):
        original=self.api.add_item({"title":"Linked game","category":"game","source_provider":"rawg","source_id":"333","status":"played"})["data"]
        self.http.games=[game(10,"Linked game")]
        p=self.review(self.prepare(),[{"index":0,"link_id":original["id"],"include":True}]);self.commit(p)
        for kind in ("json","zip"):
            path=self.folder/("backup."+kind)
            self.api._transfer.export(path,kind)
            target=self.make_api(self.folder/kind)
            p=target._transfer.prepare(path,kind)
            target._transfer.commit(p["token"],p["revision"],True)
            self.assertEqual(target.get_library()["data"]["items"][0]["status"],"played")
            target._catalog.http=SteamHTTP([game(10,"Renamed on Steam")])
            target.save_api_key("steam","test-only")
            p=target.prepare_steam_import(STEAM_ID)["data"]
            self.assertEqual(p["counts"]["duplicates"],1)
            repeated=target._transfer.prepare(path,kind)
            self.assertEqual(repeated["counts"]["duplicates"],1)

    def test_large_library_is_paged_and_import_is_one_transaction(self):
        self.http.games=[game(index+1,"Large game "+str(index),played=index%2) for index in range(10000)]
        p=self.prepare()
        self.assertEqual((p["total"],len(p["rows"]),p["pages"]),(10000,50,200))
        self.assertLess(len(json.dumps(p)),45000)
        last=self.api.review_steam_import(p["token"],199)["data"]
        self.assertEqual(last["rows"][-1]["appid"],"10000")
        self.assertEqual(self.commit(last)["added"],10000)
        p=self.prepare();self.assertEqual(p["counts"]["duplicates"],10000)

    def test_played_is_rejected_for_every_screen_category_and_sql_enforces_it(self):
        for category in ("movie","series","anime","cartoon"):
            self.assertEqual(self.api.add_item({"title":"Screen","category":category,"status":"played"})["error"]["code"],"validation")
            item=self.api.add_item({"title":"Screen","category":category})["data"]
            self.assertEqual(self.api.set_status(item["id"],"played")["error"]["code"],"validation")
        item=self.api.add_item({"title":"Game","category":"game","status":"played"})["data"]
        self.assertFalse(self.api.update_item(item["id"],{"category":"movie"})["ok"])
        with closing(connect(self.api._store.path)) as connection, connection:
            with self.assertRaises(sqlite3.IntegrityError):connection.execute("UPDATE library_items SET category='movie' WHERE id=?",(item["id"],))

    def test_source_alias_blocks_later_rawg_duplicate_and_survives_deletion(self):
        original=self.api.add_item({"category":"game","title":"Synthetic Steam game","status":"played"})["data"]
        p=self.review(self.prepare(),[{"index":0,"link_id":original["id"],"include":True}]);self.commit(p)
        candidate={"category":"game","title":"Synthetic Steam game","source_provider":"rawg","source_id":"111"}
        with self.assertRaises(ImportConflict):self.api._store.import_item(candidate)
        self.api._store.import_item(candidate,original["id"])
        candidate["title"]="Changed catalog title"
        with self.assertRaises(ImportConflict):self.api._store.import_item(candidate)
        self.assertEqual(self.api.get_library()["data"]["total"],1)
        self.api.delete_item(original["id"],True)
        self.assertEqual(self.commit(self.prepare())["added"],1)


if __name__=="__main__":unittest.main()
