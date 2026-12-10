"""Test-only native-picker substitute. Images stay beside the isolated DB."""

import base64
import re
import json
import hashlib
import zipfile

from feinlist.api import LibraryAPI
from tests.catalog_fixtures import FakeCatalogHTTP


class DesktopTestAPI(LibraryAPI):
    def __init__(self, database, project_root):
        super().__init__(database, project_root)
        self._fixtures = database.parent / "fixtures"
        self._selection = None
        self._file_picker = self._test_pick
        self._catalog.http = FakeCatalogHTTP()
        self._transfer_selection = None
        self._transfer_picker = self._test_transfer_pick

    def test_ux_selection_fixture(self):
        games=[self.add_item(dict(category="game",title=f"UX game {i:02d}",source_provider="steam",source_id=str(997000+i),status="paused"))["data"] for i in range(18)]
        screen=[self.add_item(dict(category="movie" if i<4 else "series",title=f"UX screen {i:02d}",release_year=2000+i,description="User notes",status="completed"))["data"] for i in range(6)]
        conflict=[self.add_item(dict(category=category,title="UX conflicting title",release_year=2001))["data"] for category in ("movie","series")]
        return dict(games=games,screen=screen,conflict=conflict)

    def test_ux_metadata_fixture(self,restore=False):
        from tests.ux_fixtures import ANIMATION_WORKS,OMDbReviewHTTP
        if restore:
            self._catalog.http=FakeCatalogHTTP()
            if hasattr(self,"_ux_keys_before"):
                self._catalog.key_file.write_bytes(self._ux_keys_before);del self._ux_keys_before
            return True
        self._ux_keys_before=self._catalog.key_file.read_bytes()
        self._configuration.save_key("tmdb",remove=True);self._configuration.save_key("rawg",remove=True);self._configuration.save_key("omdb","fixture-only")
        self._catalog.http=OMDbReviewHTTP()
        items=[self.add_item(dict(category="cartoon",title=title,original_title=original,release_year=year))["data"] for title,original,year in ANIMATION_WORKS]
        return items

    def test_enrichment_fixture(self,restore=False):
        from tests.metadata_fixtures import StoreHTTP
        from tests.test_enrichment import ENGLISH
        if restore:
            self._catalog.http=FakeCatalogHTTP()
            if hasattr(self,"_enrichment_keys_before"):
                self._catalog.key_file.write_bytes(self._enrichment_keys_before)
                del self._enrichment_keys_before
            return True
        http=StoreHTTP()
        for i,appid in enumerate(range(996100,996108)):http.rows[str(appid)]={"name":f"Enrichment fixture {i:02d}","basic_info":{"short_description":ENGLISH}}
        http.rows["996101"]["basic_info"]={}
        http.rows["996102"]["assets"]={}
        http.rows["996103"]["basic_info"]={"short_description":"Это неподтверждённое описание на русском языке, его надо проверить вручную."}
        self._catalog.http=http
        self._enrichment_keys_before=self._catalog.key_file.read_bytes()
        games=[self.add_item(dict(category="game",title=f"Enrichment fixture {i:02d}",source_provider="steam",source_id=str(996100+i),source_url=f"https://store.steampowered.com/app/{996100+i}/",status="paused"))["data"] for i in range(8)]
        screen=self.add_item(dict(category="movie",title="Enrichment fixture screen",source_provider="omdb",source_id="tt9999101",source_url="https://www.imdb.com/title/tt9999101/"))["data"]
        # No Screen key in this isolated fixture, regardless of other smoke stages.
        self._configuration.save_key("tmdb",remove=True);self._configuration.save_key("omdb",remove=True);self._configuration.save_key("rawg",remove=True)
        return dict(games=games,screen=screen)

    def _transfer_fixture(self,name):
        if not isinstance(name,str) or not re.fullmatch(r"[a-z0-9-]+\.(json|zip|csv)",name):raise ValueError("Invalid transfer fixture")
        self._fixtures.mkdir(exist_ok=True)
        return self._fixtures/name

    def _test_transfer_pick(self,kind,save=False):
        selected,self._transfer_selection=self._transfer_selection,None
        return selected

    def test_transfer_select(self,name=None):
        self._transfer_selection=self._transfer_fixture(name) if name else None
        return True

    def test_library_import_fixture(self):
        self._fixtures.mkdir(exist_ok=True)
        self._transfer_fixture("library-collection.csv").write_text("Name,Source,ReleaseDate,CompletionStatus,GameId,Id\nImport sample game,Steam,2020-01-01,Owned,internal-id,local-uuid\nImport sample game,GOG,2020-01-01,Owned,internal-id,local-uuid\nExisting import game,Epic Games,2019,Owned,internal-id,local-uuid\n",encoding="utf-8")
        self._transfer_fixture("library-screen.csv").write_text("Title,Original Title,Year,Category,IMDb ID\nScreen import,Original screen,2020,series,tt1234567\n",encoding="utf-8")
        return self.add_item(dict(category="game",title="Existing import game",release_year=2019,status="completed",description="Keep my notes",cover_mode="none"))

    def test_transfer_fixture(self,name,kind="json",large=False):
        manifest,images,_=self._transfer.snapshot(include_images=kind=="zip")
        base=next((row for row in manifest["items"] if row["cover_file"]),manifest["items"][0]) if kind=="zip" else manifest["items"][0]
        rows=[]
        for index in range(1383 if large else 1):
            row={**base,"title":f"Imported {kind.upper()} work"+(f" {index}" if large else ""),"original_title":"","source_provider":None,"source_id":None,"source_url":None,"cover_asset":None,"export_id":hashlib.sha256(f"UI transfer {kind} {large} {index}".encode()).hexdigest()}
            row["game_sources"]=[]
            if kind!="zip":row["cover_file"]=None
            rows.append(row)
        manifest["items"]=rows
        data=json.dumps(manifest,ensure_ascii=False).encode()
        path=self._transfer_fixture(name)
        if kind=="zip":
            with zipfile.ZipFile(path,"w") as archive:
                archive.writestr("library.json",data)
                for key in {row["cover_file"] for row in rows if row["cover_file"]}:archive.writestr(key,images[key])
        else:path.write_bytes(data)
        return True

    def test_transfer_inspect(self,name):
        path=self._transfer_fixture(name)
        if path.suffix==".zip":
            with zipfile.ZipFile(path) as archive:
                data=archive.read("library.json");images=len(archive.namelist())-1
        else:data=path.read_bytes();images=0
        manifest=json.loads(data)
        return {"records":len(manifest["items"]),"images":images,"contains_keys":any(field.encode() in data for field in ("omdb_api_key","rawg_api_key","tmdb_access_token"))}

    def test_csv_fixture(self,name):
        from tests.test_importers import csv_fixture
        data=csv_fixture([{"Title":"CSV synthetic film","Original Title":"","Year":"2020-2026"},{"Title":"CSV synthetic anime","Original Title":"","Type":"Мультсериал","Genres":"аниме, фантастика"},{"Title":"CSV synthetic cartoon","Original Title":"","Type":"Мультфильм"},{"Title":"CSV synthetic unknown","Original Title":"","Type":"Unknown"}])
        self._transfer_fixture(name).write_bytes(data)
        return True

    def test_catalog_call_count(self):
        return len(self._catalog.http.calls)

    def test_sources_fixture(self,restore=False):
        from tests.tvmaze_fixtures import TVmazeHTTP
        if restore:
            self._catalog.http=self._sources_transport
            if self._sources_keys is None:self._catalog.key_file.unlink(missing_ok=True)
            else:self._catalog.key_file.write_bytes(self._sources_keys)
            return True
        self._sources_transport=self._catalog.http
        self._sources_keys=self._catalog.key_file.read_bytes() if self._catalog.key_file.exists() else None
        self._catalog.http=TVmazeHTTP()
        for provider in ("omdb","tmdb","rawg","steam"):self._configuration.save_key(provider,remove=True)
        return True

    def test_source_credentials_fixture(self,restore=False):
        from feinlist.sources import SOURCES,Source,Credential
        if restore:SOURCES.pop("fixture_auth",None)
        else:SOURCES["fixture_auth"]=Source("fixture_auth","Fixture credentials","Offline test of multiple credential fields.",
            ("game",),("search",),"https://example.invalid/","Test fixture only.",
            credentials=(Credential("fixture_client_id","Client ID","text"),Credential("fixture_client_secret","Client secret")),
            auth="client_credentials",check_supported=False)
        return True

    def test_interrupt_matching_work(self,job,ordinal):
        # DesktopTestAPI is only constructed for an isolated smoke-test database.
        with self._store._connection(write=True) as connection:
            self._matching._entry(connection,job,ordinal)
            connection.execute("UPDATE matching_work SET state='running' WHERE job_id=? AND ordinal=?",(job,ordinal))
            connection.execute("UPDATE matching_jobs SET state='active',budget=1 WHERE id=?",(job,))
        return True

    def test_integration_fixture(self,restore=False):
        from tests.matching_fixtures import MatchingHTTP
        if restore:
            self._catalog.http=self._integration_transport
            self._catalog.key_file.write_bytes(self._integration_keys)
            return True
        self._integration_transport=self._catalog.http
        self._integration_keys=self._catalog.key_file.read_bytes()
        self._catalog.http=MatchingHTTP()
        self._configuration.save_key("omdb","fixture-only")
        self._configuration.save_key("tmdb",remove=True)
        self._configuration.save_key("rawg",remove=True)
        self._catalog.http.records[0]["imdbID"]="tt9092000"
        self._catalog.http.records[1]["imdbID"]="tt9092001"
        self._catalog.http.records[1]["Poster"]="N/A"
        return [self.add_item(dict(category="movie",title=f"Integration cover {index}",original_title=title,release_year=year,status="paused",source_provider="omdb",source_id=f"tt909200{index}"))["data"] for index,title,year in ((0,"Toy Story",1995),(1,"Forrest Gump",1994))]

    def test_matching_fixture(self):
        from tests.matching_fixtures import CASES,MatchingHTTP
        from tests.test_importers import csv_fixture
        types={"movie":"Фильм","series":"Сериал","anime":"Мультфильм","cartoon":"Мультфильм"}
        rows=[{"Title":title,"Original Title":original,"Year":str(year),"Type":types[category],"Genres":"аниме" if category=="anime" else "драма"} for title,original,_,year,category,_ in CASES]
        self._transfer_fixture("matching-sample.csv").write_bytes(csv_fixture(rows))
        self._catalog.http=MatchingHTTP()
        return True

    def test_matching_restore_transport(self):
        self._catalog.http=FakeCatalogHTTP()
        return True

    def test_metadata_fixture(self,restore=False):
        if restore:self._catalog.http=FakeCatalogHTTP()
        else:
            from tests.metadata_fixtures import StoreHTTP
            self._catalog.http=StoreHTTP()
        return True

    def test_collection_fixture(self):
        # Called only by DesktopTestAPI, whose DB lives in .cache/test-runs.
        games=[self.add_item(dict(title=f"Collection game {i:02d}",category="game",source_provider="steam",source_id=str(994000+i),description="Fixture game notes",genres=["Adventure"]))["data"] for i in range(12)]
        screen=[self.add_item(dict(title=f"Collection screen {i:02d}",category="movie",source_provider="tmdb",source_id=f"movie:{880000+i}",description="Fixture screen notes",genres=["Drama"]))["data"] for i in range(10)]
        return dict(games=games,screen=screen)

    def test_steam_fixture(self,mode="basic"):
        from tests.steam_fixtures import SteamHTTP,game
        if mode=="restore":
            self._catalog.http=FakeCatalogHTTP();self._configuration.save_key("steam",remove=True)
            return True
        if mode=="persisted":games=[game(900000,"Steam restart fixture",played=1,image=True)]
        elif mode=="large":games=[game(index+10000,"Steam large game "+str(index),played=index%2) for index in range(10000)]
        elif mode=="empty":games=[]
        elif mode in ("private","basic"):
            games=[game(10,"Steam fresh game",played=10,image=True),game(20,"Steam no time"),game(30,"Steam link target",played=5),game(40,"Steam ambiguity",played=10),game(50,"Steam foreign title"),{"appid":60}]
        else:raise ValueError("Unknown Steam test mode")
        self._catalog.http=SteamHTTP(games)
        if mode=="private":self._catalog.http.response={}
        self._configuration.save_key("steam","test-only")
        return True

    def test_capture(self,name):
        if name not in ("library-import-mapping","library-import-preview","home-en","matching-selection","matching-batch","matching-preview","matching-narrow","steam-preview","steam-narrow","transfer-groups","artwork-selection","artwork-batch","artwork-narrow","metadata-preview","metadata-sources","collection-menu","collection-selection","collection-delete","empty-add","enrichment-check","enrichment-results","enrichment-review","ux-selection","ux-drop","ux-metadata","refinement-sources","refinement-candidates","refinement-detail"):raise ValueError("Invalid screenshot name")
        from System import Action
        from System.IO import MemoryStream
        from Microsoft.Web.WebView2.Core import CoreWebView2CapturePreviewImageFormat
        stream=MemoryStream();tasks=[]
        try:
            self._window.native.Invoke(Action(lambda:tasks.append(self._window.native.webview.CoreWebView2.CapturePreviewAsync(CoreWebView2CapturePreviewImageFormat.Png,stream))))
            if not tasks[0].Wait(15000):raise TimeoutError("Screenshot")
            path=self._store.path.parent/(name+".png");path.write_bytes(bytes(stream.ToArray()))
            return str(path.relative_to(self._root))
        finally:stream.Dispose()

    def test_artwork_fixture(self,mode="good"):
        from tests.artwork_fixtures import ArtworkHTTP
        if mode=="restore":self._catalog.http=FakeCatalogHTTP();return True
        if mode not in ("good","slow"):raise ValueError("Invalid artwork fixture")
        self._catalog.http=ArtworkHTTP()
        self._catalog.http.modes={"990002":"404","990003":"icon"}
        if mode=="slow":
            import time
            def hook(appid,stage,kwargs):
                if stage=="image":
                    for _ in range(120):
                        if kwargs["cancel"]():return
                        time.sleep(.05)
            self._catalog.http.hook=hook
        return True

    def test_artwork_call_count(self):
        return len(getattr(self._catalog.http,"artwork_calls",[]))

    def test_resize(self,width,height):
        if (width,height) not in ((980,720),(1360,940)):raise ValueError("Invalid test size")
        self._window.resize(width,height)
        return True

    def test_catalogs(self,enabled=True):
        self._catalog.key_file.write_text(json.dumps({"tmdb_access_token":"test-only" if enabled else "","rawg_api_key":"test-only" if enabled else "","omdb_api_key":"test-only" if enabled else "","anilist_permission_granted":False}),encoding="utf-8")
        return True

    def test_catalog_image_error(self,enabled=True):
        self._catalog.http.image_error = bool(enabled)
        return True

    def _fixture(self, name):
        if not isinstance(name, str) or not re.fullmatch(r"[a-z0-9-]+\.(png|jpg|webp|svg)", name):
            raise ValueError("Invalid test fixture name")
        return self._fixtures / name

    def _test_pick(self):
        selected, self._selection = self._selection, None
        return selected

    def test_image(self, name, data_url):
        path = self._fixture(name)
        data = base64.b64decode(data_url.split(",", 1)[1], validate=True)
        if len(data) > 100_000:
            raise ValueError("Test image too large")
        self._fixtures.mkdir(exist_ok=True)
        path.write_bytes(data)
        return True

    def test_select(self, name=None):
        self._selection = self._fixture(name) if name else None
        return True

    def test_remove_source(self, name):
        self._fixture(name).unlink()
        return True
