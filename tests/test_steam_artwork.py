import base64
import json
import tempfile
import threading
import subprocess
import sys
import unittest
from contextlib import closing
from pathlib import Path

from feinlist.api import LibraryAPI
from feinlist.catalog_http import CatalogError
from feinlist.covers import image_info
from feinlist.steam_artwork import capsule_urls
from feinlist.storage import connect
from .artwork_fixtures import ArtworkHTTP
from .steam_fixtures import STEAM_ID,game
from .test_covers import png

ROOT=Path(__file__).resolve().parents[1]


class ArtworkTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(dir=ROOT/".cache/tmp");self.addCleanup(self.temp.cleanup)
        self.folder=Path(self.temp.name);self.http=ArtworkHTTP();self.api=self.make_api()

    def make_api(self):
        api=LibraryAPI(self.folder/"library.sqlite3",ROOT);self.ok(api.get_library());api._catalog.http=self.http
        def decode(url):
            data=base64.b64decode(url.split(",",1)[1]);info=image_info(data,".png")
            return dict(ok=True,width=info["width"],height=info["height"])
        api._cover_manager.decoder=decode
        return api

    def ok(self,response):
        self.assertTrue(response["ok"],response);return response["data"]

    def item(self,appid="10",**fields):
        return self.ok(self.api.add_item(dict(category="game",title="Artwork "+appid,source_provider="steam",source_id=appid,source_url=f"https://store.steampowered.com/app/{appid}/",**fields)))

    def batch(self,items):return self.ok(self.api.create_steam_artwork([item["id"] for item in items],True))

    def step(self,batch,phase,limit=5):
        batch=self.ok(self.api.resume_steam_artwork(batch["id"],phase,limit,True))
        while batch["state"]=="active":batch=self.ok(self.api.next_steam_artwork(batch["id"]))
        return batch

    def test_hashed_capsule_paths_and_untrusted_paths(self):
        assets={"asset_url_format":"steam/apps/10/${FILENAME}?t=123","library_capsule":"a"*40+"/library_600x900.jpg"}
        urls=capsule_urls("10",assets);self.assertEqual(len(urls),1)
        self.assertIn("/10/"+"a"*40+"/library_600x900.jpg",urls[0])
        for value in ("../../library_600x900.jpg","https://evil.invalid/library_600x900.jpg","header.jpg","../library_600x900.jpg"):
            self.assertEqual(capsule_urls("10",{**assets,"library_capsule":value}),[])
        self.assertEqual(capsule_urls("11",assets),[])

    def test_selection_creation_and_opening_do_not_request_or_change_work(self):
        item=self.item();before=self.api._store.path.read_bytes()
        listing=self.ok(self.api.steam_artwork_items());self.assertEqual(listing["ids"],[item["id"]])
        self.assertEqual(self.api._store.path.read_bytes(),before)
        self.assertFalse(self.api.create_steam_artwork([item["id"]])["ok"])
        batch=self.batch([item]);self.ok(self.api.get_steam_artwork(batch["id"]))
        self.assertEqual(self.http.artwork_calls,[])
        self.assertEqual(self.ok(self.api.get_item(item["id"])),item)

    def test_portrait_download_changes_only_cover_and_is_local(self):
        item=self.item(status="played",description="My details",release_year=2020)
        batch=self.step(self.batch([item]),"check")
        self.assertEqual(batch["counts"],{"available":1})
        self.assertFalse(self.ok(self.api.get_item(item["id"]))["has_cover"])
        batch=self.step(batch,"download")
        self.assertEqual(batch["counts"],{"done":1})
        after=self.ok(self.api.get_item(item["id"]))
        for field in item.keys()-{"cover_path","cover_url","has_cover","official_cover_path","generated_cover_path","custom_cover_path","active_cover_type","display_cover_type","cover_choice_explicit","cover_variants"}:self.assertEqual(after[field],item[field],field)
        self.assertTrue(after["has_cover"])
        self.assertEqual(image_info((ROOT/after["cover_path"]).read_bytes(),".png")["height"],900)
        self.assertNotIn("base64",json.dumps(self.ok(self.api.get_library())))
        self.assertEqual([call[1] for call in self.http.artwork_calls],["metadata","head","image"])

    def test_missing_and_html_headers_keep_placeholder(self):
        for appid,mode in (("10","404"),("11","no_assets"),("12","head_html"),("13","huge")):
            self.item(appid);self.http.modes[appid]=mode
        batch=self.step(self.batch(self.ok(self.api.get_library())["items"]),"check")
        self.assertEqual(batch["counts"],{"missing":4})
        self.assertTrue(all(not item["has_cover"] for item in self.ok(self.api.get_library())["items"]))

    def test_wrong_format_proportions_and_small_icons_are_never_attached(self):
        for index,mode in enumerate(("html","damaged","landscape","icon","small")):
            appid=str(10+index);item=self.item(appid);self.http.modes[appid]=mode
            batch=self.step(self.batch([item]),"check")
            batch=self.step(batch,"download")
            self.assertEqual(batch["counts"],{"invalid":1})
            self.assertEqual(self.ok(self.api.get_item(item["id"])),item)

    def test_http_and_timeout_pause_without_losing_other_work(self):
        items=[self.item("10"),self.item("11")]
        for mode in ("http","timeout"):
            self.http.modes["10"]=mode
            batch=self.step(self.batch(items),"check")
            self.assertEqual(batch["counts"],{"error":1,"pending":1})
            self.assertEqual(batch["state"],"paused")

    def test_successful_posters_are_not_downloaded_again(self):
        item=self.item();batch=self.step(self.batch([item]),"check");batch=self.step(batch,"download")
        calls=list(self.http.artwork_calls)
        self.step(batch,"download");self.step(batch,"check")
        self.assertEqual(self.http.artwork_calls,calls)
        self.assertEqual(self.ok(self.api.steam_artwork_items())["total"],0)
        self.assertEqual(self.ok(self.api.get_library())["total"],1)

    def test_manual_none_and_existing_auto_covers_are_preserved(self):
        cover=self.folder/"covers/manual.png";cover.write_bytes(png())
        items=[self.item("10",cover_mode="user",cover_path=cover.relative_to(ROOT).as_posix()),self.item("11",cover_mode="none"),self.item("12",cover_path=cover.relative_to(ROOT).as_posix())]
        self.assertEqual(self.ok(self.api.steam_artwork_items())["total"],0)
        for item in items:self.assertFalse(self.api.create_steam_artwork([item["id"]],True)["ok"])
        self.assertEqual(self.http.artwork_calls,[])

    def test_user_cover_changed_during_download_wins(self):
        item=self.item();batch=self.step(self.batch([item]),"check")
        def hook(appid,stage,kwargs):
            if stage=="image":self.ok(self.api.update_item(item["id"],{"cover_mode":"none"}))
        self.http.hook=hook
        batch=self.step(batch,"download")
        self.assertEqual(batch["counts"],{"skipped":1})
        self.assertEqual(self.ok(self.api.get_item(item["id"]))["cover_mode"],"none")

    def test_metadata_edit_during_download_is_preserved(self):
        item=self.item();batch=self.step(self.batch([item]),"check")
        def hook(appid,stage,kwargs):
            if stage=="image":self.ok(self.api.update_item(item["id"],{"title":"New user title","status":"dropped","description":"User update"}))
        self.http.hook=hook;batch=self.step(batch,"download")
        self.assertEqual(batch["counts"],{"done":1})
        after=self.ok(self.api.get_item(item["id"]))
        self.assertEqual((after["title"],after["status"],after["description"]),("New user title","dropped","User update"))

    def test_partial_batch_and_fresh_service_resume_without_repeating_requests(self):
        items=[self.item(str(10+index)) for index in range(3)];batch=self.step(self.batch(items),"check",1)
        self.assertEqual(batch["counts"],{"available":1,"pending":2})
        self.api=self.make_api();self.assertEqual(len(self.http.artwork_calls),2)
        batch=self.step(batch,"check",2);batch=self.step(batch,"download",1)
        self.assertEqual(batch["counts"],{"available":2,"done":1})
        self.api=self.make_api();self.assertEqual(self.ok(self.api.get_steam_artwork(batch["id"]))["counts"]["done"],1)
        self.step(batch,"download",2)
        self.assertEqual(len([call for call in self.http.artwork_calls if call[1]=="image"]),3)

    def test_cancel_inflight_and_continue_the_same_work(self):
        item=self.item();batch=self.step(self.batch([item]),"check")
        entered=threading.Event();release=threading.Event()
        def hook(appid,stage,kwargs):
            if stage=="image":entered.set();release.wait(3)
        self.http.hook=hook
        self.ok(self.api.resume_steam_artwork(batch["id"],"download",1,True))
        result=[];worker=threading.Thread(target=lambda:result.append(self.api.next_steam_artwork(batch["id"])))
        worker.start();self.assertTrue(entered.wait(2))
        self.ok(self.api.pause_steam_artwork(batch["id"]))
        self.assertTrue(worker.is_alive());release.set();worker.join(3)
        self.assertFalse(worker.is_alive());self.assertTrue(result[0]["ok"])
        self.assertEqual(result[0]["data"]["counts"],{"available":1})
        self.http.hook=None;self.step(batch,"download")
        self.assertEqual(self.ok(self.api.get_library())["total"],1)

    def test_cached_download_is_used_after_stop_without_another_get(self):
        item=self.item();batch=self.step(self.batch([item]),"check")
        decoder=self.api._cover_manager.decoder
        def stop_after_decode(url):
            value=decoder(url);self.ok(self.api.pause_steam_artwork(batch["id"]));return value
        self.api._cover_manager.decoder=stop_after_decode
        batch=self.step(batch,"download")
        self.assertEqual(batch["counts"],{"cached":1})
        self.api=self.make_api();calls=len(self.http.artwork_calls)
        batch=self.step(batch,"download")
        self.assertEqual(batch["counts"],{"done":1});self.assertEqual(len(self.http.artwork_calls),calls)

    def test_stop_wins_if_committed_between_active_check_and_cover_transaction(self):
        item=self.item();batch=self.step(self.batch([item]),"check")
        service=self.api._steam_artwork;active=service._active;stopped=[]
        def stale_active(job):
            result=active(job)
            with self.api._store._connection() as c:
                cached=c.execute("SELECT cached_path FROM steam_artwork_work WHERE job_id=?",(job,)).fetchone()[0]
            if result and cached and not stopped:
                stopped.append(True);self.ok(self.api.pause_steam_artwork(job))
            return result
        service._active=stale_active
        batch=self.step(batch,"download")
        self.assertEqual(batch["counts"],{"cached":1})
        self.assertFalse(self.ok(self.api.get_item(item["id"]))["has_cover"])
        service._active=active
        self.assertEqual(self.step(batch,"download")["counts"],{"done":1})

    def test_retry_keeps_successful_asset_description(self):
        item=self.item()
        def hook(appid,stage,kwargs):
            if stage=="head":raise CatalogError("rate_limited","Synthetic quota",60)
        self.http.hook=hook;batch=self.step(self.batch([item]),"check")
        self.assertEqual(batch["counts"],{"error":1})
        self.http.hook=None;batch=self.ok(self.api.retry_steam_artwork(batch["id"]))
        self.step(batch,"check")
        self.assertEqual([call[1] for call in self.http.artwork_calls].count("metadata"),1)

    def test_steam_appid_linked_to_rawg_record_can_get_poster(self):
        item=self.ok(self.api.add_item({"title":"Linked work","category":"game","source_provider":"rawg","source_id":"123"}))
        from feinlist.game_sources import attach
        with self.api._store._connection(write=True) as c:attach(c,item["id"],"steam","10")
        listing=self.ok(self.api.steam_artwork_items());self.assertEqual(listing["items"][0]["appid"],"10")
        batch=self.step(self.batch([item]),"check");self.step(batch,"download")
        self.assertEqual(self.ok(self.api.get_item(item["id"]))["source_provider"],"rawg")

    def test_interrupted_row_is_recovered_only_on_explicit_resume(self):
        item=self.item();batch=self.batch([item])
        with self.api._store._connection(write=True) as c:
            c.execute("UPDATE steam_artwork_work SET state='checking' WHERE job_id=?",(batch["id"],))
            c.execute("UPDATE steam_artwork_jobs SET state='active' WHERE id=?",(batch["id"],))
        self.api=self.make_api();self.ok(self.api.get_steam_artwork(batch["id"]))
        self.assertEqual(self.http.artwork_calls,[])
        self.assertEqual(self.step(batch,"check")["counts"],{"available":1})

    def test_large_selection_is_paged_without_images(self):
        with self.api._store._connection(write=True) as c:
            c.executemany("INSERT INTO library_items(category,title,source_provider,source_id,created_at,updated_at) VALUES ('game',?,'steam',?,'2020','2020')",[("Large "+str(n),str(n+100)) for n in range(10000)])
        listing=self.ok(self.api.steam_artwork_items());self.assertEqual((listing["total"],len(listing["items"])),(10000,50))
        batch=self.ok(self.api.create_steam_artwork(listing["ids"],True))
        self.assertEqual((batch["total"],len(batch["rows"])),(10000,50))
        self.assertLess(len(json.dumps(batch)),30000);self.assertNotIn("base64",json.dumps(batch))

    def test_import_with_artwork_option_is_immediate_and_idempotent_across_restart(self):
        self.ok(self.api.save_api_key("steam","test-only"));self.http.games=[game(image=True)]
        p=self.ok(self.api.prepare_steam_import(STEAM_ID));before=len(self.http.calls)
        result=self.ok(self.api.confirm_steam_import(p["token"],p["revision"],True,True))
        self.assertEqual((result["added"],result["images"]),(1,0));self.assertEqual(result["artwork_ids"],result["item_ids"])
        self.assertEqual(len(self.http.calls),before);self.assertEqual(self.http.artwork_calls,[])
        self.api=self.make_api()
        self.assertEqual(self.ok(self.api.confirm_steam_import(p["token"],p["revision"],True,True)),result)
        self.assertEqual(self.ok(self.api.get_library())["total"],1)

    def test_resume_download_in_another_process_uses_saved_candidate(self):
        item=self.item();batch=self.step(self.batch([item]),"check")
        script="""import json,sys
from pathlib import Path
from feinlist.api import LibraryAPI
from tests.artwork_fixtures import ArtworkHTTP
folder=Path(sys.argv[1]);root=Path.cwd()
assert folder.resolve().is_relative_to((root/'.cache').resolve())
api=LibraryAPI(folder/'library.sqlite3',root);api._catalog.http=ArtworkHTTP()
api._cover_manager.decoder=lambda _:dict(ok=True,width=600,height=900)
r=api.resume_steam_artwork(sys.argv[2],'download',1,True);assert r['ok'],r
r=api.next_steam_artwork(sys.argv[2]);assert r['ok'],r
print(json.dumps(dict(counts=r['data']['counts'],stages=[v[1] for v in api._catalog.http.artwork_calls])))
"""
        process=subprocess.run([sys.executable,"-c",script,str(self.folder),batch["id"]],cwd=ROOT,capture_output=True,text=True,timeout=15)
        self.assertEqual(process.returncode,0,process.stderr)
        report=json.loads(process.stdout)
        self.assertEqual(report,{"counts":{"done":1},"stages":["image"]})
        self.assertTrue(self.ok(self.api.get_item(item["id"]))["has_cover"])

    def test_changed_cached_file_is_not_applied(self):
        item=self.item();batch=self.step(self.batch([item]),"check")
        decoder=self.api._cover_manager.decoder
        def stop(url):
            value=decoder(url);self.api.pause_steam_artwork(batch["id"]);return value
        self.api._cover_manager.decoder=stop;batch=self.step(batch,"download")
        with self.api._store._connection() as c:path=c.execute("SELECT cached_path FROM steam_artwork_work WHERE job_id=?",(batch["id"],)).fetchone()[0]
        (ROOT/path).write_bytes(png(600,900,compressed=None)+b"modified")
        self.api=self.make_api();batch=self.step(batch,"download")
        self.assertEqual(batch["counts"],{"invalid":1})
        self.assertFalse(self.ok(self.api.get_item(item["id"]))["has_cover"])

    def test_other_window_cannot_start_over_an_inflight_request(self):
        item=self.item();batch=self.step(self.batch([item]),"check")
        entered=threading.Event();release=threading.Event()
        def hook(appid,stage,kwargs):
            if stage=="image":entered.set();release.wait(3)
        self.http.hook=hook;self.ok(self.api.resume_steam_artwork(batch["id"],"download",1,True))
        worker=threading.Thread(target=lambda:self.api.next_steam_artwork(batch["id"]))
        worker.start();self.assertTrue(entered.wait(2))
        other=self.make_api()
        result=other.resume_steam_artwork(batch["id"],"download",1,True)
        self.assertFalse(result["ok"]);self.assertIn("Another window",result["error"]["message"])
        release.set();worker.join(3);self.assertFalse(worker.is_alive())


if __name__=="__main__":unittest.main()
