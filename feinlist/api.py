"""Small pywebview bridge: structured results, no database errors in the UI."""

import json
import os
import logging
import re
import sqlite3
import stat
import threading
from pathlib import Path

from .storage import DuplicateWarning, ImportConflict, LibraryError, LibraryStore, RecordNotFound, ValidationError
from .covers import CoverManager
from .catalog_http import CatalogError
from .catalog_service import CatalogService
from .catalogs import source_url
from .configuration import Configuration, VERSION
from .sources import SOURCES, catalog_sources
from .transfer import TransferService
from .asset_app import AssetApp
from .matching import MatchingService
from .steam import SteamImport
from .steam_artwork import SteamArtwork
from .collection import CollectionActions
from .posters import PosterService
from .poster_packs import PosterPacks
from .automatic_backups import AutomaticBackups
from .automatic_completion import AutomaticCompletion


class LibraryAPI:
    def __init__(self, database: Path, project_root: Path):
        self._store = LibraryStore(database)
        self._root = project_root.resolve()
        self._covers = database.parent / "covers"
        self._assets = AssetApp(self._root, self._covers)
        self._ready = False
        self._initialize_lock = threading.Lock()
        self._window = None
        self._file_picker = self._pick_file
        self._picker_lock = threading.Lock()
        self._cover_manager = CoverManager(self._covers, self._root, self._decode_image)
        self._catalog = CatalogService(database.parent / "api_keys.json", self._store, self._cover_manager)
        self._configuration = Configuration(database.parent)
        self._posters=PosterService(self._store,self._cover_manager,self._configuration)
        self._store.cover_preference=self._posters.preference
        self._poster_packs=PosterPacks(self._posters)
        self._poster_picker=self._pick_poster_folder
        self._verified_sources = {}
        self._transfer = TransferService(self._store,self._cover_manager,self._root)
        self._automatic_backups = AutomaticBackups(self._transfer)
        self._transfer_picker = self._pick_transfer_file
        self._matching = MatchingService(self._store,self._catalog,self._cover_manager)
        self._completion = AutomaticCompletion(self._matching,self._configuration)
        self._steam = SteamImport(self._store,self._catalog,self._cover_manager)
        self._steam_artwork = SteamArtwork(self._store,self._catalog,self._cover_manager)
        self._collection = CollectionActions(self._store)

    def change_collection(self,selection,changes):
        return self._run(lambda:self._collection.change(selection,changes))

    def delete_collection(self,selection,confirmed=False):
        return self._run(lambda:self._collection.delete(selection,confirmed))

    def steam_artwork_items(self,page=0):
        return self._run(lambda:self._steam_artwork.listing(page))

    def steam_artwork_jobs(self,page=0):
        return self._run(lambda:self._steam_artwork.jobs(page))

    def create_steam_artwork(self,ids,confirmed=False):
        return self._run(lambda:self._steam_artwork.create(ids,confirmed))

    def get_steam_artwork(self,job,page=0):
        return self._run(lambda:self._steam_artwork.get(job,page))

    def resume_steam_artwork(self,job,phase,limit=5,confirmed=False):
        return self._run(lambda:self._steam_artwork.resume(job,phase,limit,confirmed))

    def next_steam_artwork(self,job,page=0):
        return self._run(lambda:self._steam_artwork.next(job,page))

    def pause_steam_artwork(self,job):
        return self._run(lambda:self._steam_artwork.pause(job))

    def retry_steam_artwork(self,job):
        return self._run(lambda:self._steam_artwork.retry(job))

    def prepare_steam_import(self,profile):
        return self._run(lambda:self._steam.prepare(profile))

    def review_steam_import(self,token,page=0,changes=None,bulk=None):
        return self._run(lambda:self._steam.review(token,page,changes,bulk))

    def confirm_steam_import(self,token,revision,confirmed=False,images=False):
        def operation():
            result=self._steam.commit(token,revision,confirmed,images)
            result['completion_job']=self._enqueue_completion(result['item_ids'])
            return result
        return self._run(operation)

    def discard_steam_import(self,token):
        return self._run(lambda:self._steam.discard(token))

    def steam_link_candidates(self,query="",page=0):
        def operation():
            if not isinstance(query,str) or len(query)>500 or type(page) is not int or page<0:raise ValidationError("Invalid game search.")
            items=self._store.get_library({"category":"game","query":query,"summary":True,"sort":"title"})["items"]
            selected=min(page,max(0,(len(items)-1)//25))
            return {"items":[{key:item[key] for key in ("id","title","release_year","status","source_provider")} for item in items[selected*25:selected*25+25]],"page":selected,"pages":max(1,(len(items)+24)//25),"total":len(items)}
        return self._run(operation)

    def matching_items(self,filters=None,page=0):
        def operation():
            if type(page) is not int or page<0:raise ValidationError("Invalid selection page.")
            if filters is not None and not isinstance(filters,dict):raise ValidationError("Invalid selection filters.")
            query=dict(filters or {});ids=query.pop("ids",None);missing=query.pop("missing_metadata",False)
            if type(missing) is not bool:raise ValidationError("Invalid missing information filter.")
            fields=query.pop("missing_fields",["release_year","cover"])
            empty={"release_year":"release_year IS NULL","description":"description=''","genres":"genres='[]'","original_title":"original_title='' AND category!='game'"}
            if not isinstance(fields,list) or any(not isinstance(name,str) or name not in (*empty,"cover") for name in fields):
                raise ValidationError("Choose valid information to fill.")
            if ids is not None:
                if not isinstance(ids,list) or not 1<=len(ids)<=20000 or any(type(i) is not int or not 0<i<=9223372036854775807 for i in ids):raise ValidationError("Invalid selected works.")
                ids=set(ids)
            value=self._store.get_library({**query,"summary":True})
            items=[item for item in value["items"] if ids is None or item["id"] in ids]
            if missing:
                requested=list(dict.fromkeys(name for name in fields if name!="cover"))
                with self._store._connection() as connection:
                    # Return only IDs, not the full descriptions of a large library.
                    conditions=["("+empty[name]+" AND NOT EXISTS (SELECT 1 FROM manual_edits WHERE item_id=library_items.id AND field=?))" for name in requested]
                    missing_ids={row[0] for row in connection.execute("SELECT id FROM library_items WHERE "+" OR ".join(conditions),requested)} if conditions else set()
                    cover_locks={row[0] for row in connection.execute("SELECT item_id FROM manual_edits WHERE field='cover'")} if "cover" in fields else set()
                items=[item for item in items if item["id"] in missing_ids or
                    ("cover" in fields and item["cover_mode"]=="auto" and item["id"] not in cover_locks and not self._cover_manager.available(item["cover_path"]))]
            pages=max(1,(len(items)+49)//50);selected=min(page,pages-1);visible=items[selected*50:selected*50+50]
            with self._store._connection() as connection:
                originals={row[0]:row[1] for row in connection.execute("SELECT id,original_title FROM library_items WHERE id IN (SELECT value FROM json_each(?))",(json.dumps([item["id"] for item in visible]),))}
            category_ids={}
            for item in items:category_ids.setdefault(item["category"],[]).append(item["id"])
            return {"items":[{**item,"original_title":originals.get(item["id"],"")} for item in visible],"ids":[item["id"] for item in items],"category_ids":category_ids,"page":selected,"pages":pages,"total":len(items)}
        return self._run(operation)

    def matching_options(self,page=0):
        def operation():
            keys=self._catalog._keys()
            return {"providers":{source.provider:source.configured(keys) for source in catalog_sources()},**self._matching.jobs(page)}
        return self._run(operation)

    def create_matching_job(self,ids,provider="auto",confirmed=False,purpose="metadata"):
        return self._run(lambda:self._matching.create(ids,provider,confirmed,purpose))

    def item_sources(self,item_id):
        return self._run(lambda:self._matching.sources(item_id))

    def create_enrichment_job(self,ids,confirmed=False,review_first=False,options=None):
        return self._run(lambda:self._matching.create_enrichment(ids,confirmed,review_first,options))

    def apply_enrichment_job(self,job,confirmed=False):
        return self._run(lambda:self._matching.apply_enrichment(job,confirmed))

    def get_matching_job(self,job,page=0,include_ids=False,state=None):
        def operation():
            value=self._matching.get(job,page,include_ids,state)
            value["rows"]=[self._cover(row) for row in value["rows"]]
            return value
        return self._run(operation)

    def resume_matching_job(self,job,limit=25,confirmed=False):
        def operation():
            result=self._matching.resume(job,limit,confirmed)
            self._completion.manual(job)
            return result
        return self._run(operation)

    def pause_matching_job(self,job):
        def operation():
            if self._completion.is_automatic(job):self._completion.pause(job)
            return self._matching.pause(job)
        return self._run(operation)

    def start_automatic_completion(self):
        return self._run(self._completion.start)

    def _enqueue_completion(self,ids):
        try:return self._completion.enqueue(ids)
        except Exception as error:
            from .metadata_diagnostics import unexpected_failure
            self._completion._error=unexpected_failure(error)
            return None  # An already committed import/add must remain successful.

    def automatic_completion_status(self):return self._run(self._completion.status)

    def control_automatic_completion(self,resume=False):
        def operation():
            if type(resume) is not bool:raise ValidationError('Choose Stop or Resume.')
            if resume:return self._completion.resume()
            self._completion.pause();return self._completion.status()
        return self._run(operation)

    def next_matching_work(self,job):
        return self._run(lambda:self._matching.next(job))

    def retry_matching_work(self,job,ordinal,query=None):
        return self._run(lambda:self._matching.retry(job,ordinal,query))

    def skip_matching_work(self,job,ordinal):
        return self._run(lambda:self._matching.skip(job,ordinal))

    def retry_matching_errors(self,job):
        return self._run(lambda:self._matching.retry_errors(job))

    def preview_matching_work(self,job,ordinal,index):
        def operation():
            value=self._matching.preview(job,ordinal,index)
            value["current"]=self._cover(value["current"])
            return value
        return self._run(operation)

    def apply_matching_work(self,job,ordinal,index,revision,fields,confirmed=False,replace_title=False,replace_cover=False,origin=None):
        def operation():
            value=self._matching.apply(job,ordinal,index,revision,fields,confirmed,replace_title,replace_cover,origin)
            value["item"]=self._cover(value["item"])
            return value
        return self._run(operation)

    def matching_provenance(self,item_id):
        return self._run(lambda:self._matching.provenance(item_id))

    def _bind_window(self, window):
        self._window = window

    def _pick_file(self):
        if self._window is None:
            raise ValidationError("The image picker is not ready. Try again.")
        import webview
        selected = self._window.create_file_dialog(webview.FileDialog.OPEN, directory=str(self._covers), allow_multiple=False, file_types=("Images (*.jpg;*.jpeg;*.png;*.webp)",))
        return selected[0] if selected else None

    def _decode_image(self, url):
        if self._window is None:
            raise ValidationError("Image validation is not ready. Try again.")
        received = threading.Event()
        result = {}
        def finish(value):
            if isinstance(value, dict):
                result.update(value)
            received.set()
        script = """(async () => {
            try {
                // Image.decode() can wait for a rendering frame indefinitely
                // in a hidden/minimized WebView. Decode the same bytes without
                // depending on window visibility or a network request.
                const url = %s, comma = url.indexOf(',');
                const raw = atob(url.slice(comma+1)), bytes = new Uint8Array(raw.length);
                for (let i=0;i<raw.length;i++) bytes[i]=raw.charCodeAt(i);
                const image = await createImageBitmap(new Blob([bytes], {type:url.slice(5,url.indexOf(';'))}));
                try { return {ok:true, width:image.width, height:image.height}; }
                finally { image.close(); }
            } catch (_) { return {ok:false}; }
        })()""" % json.dumps(url)
        self._window.evaluate_js(script, callback=finish)
        if not received.wait(12):
            raise ValidationError("Image validation timed out. The previous cover was preserved.")
        return result

    def _pick_transfer_file(self,kind,save=False):
        if self._window is None:raise ValidationError("The file picker is not ready.")
        import webview
        from datetime import datetime,timezone
        directory=self._store.path.parent/"exports"
        directory.mkdir(exist_ok=True)
        options={"directory":str(directory),"file_types":(("CSV and TSV (*.csv;*.tsv;*.txt)",) if kind in ("screen_csv","game_csv") else ("Text (*.txt)",) if kind=="text" else (f"FeinList (*.{kind})",))}
        if save:options["save_filename"]=f"FeinList-{datetime.now(timezone.utc):%Y%m%dT%H%M%S}-{__import__('uuid').uuid4().hex[:6]}.{kind}"
        selected=self._window.create_file_dialog(webview.FileDialog.SAVE if save else webview.FileDialog.OPEN,**options)
        if isinstance(selected,str):return selected
        return selected[0] if selected else None

    def export_library(self,kind="json"):
        def operation():
            if kind not in ("json","zip"):raise ValidationError("Choose JSON or ZIP.")
            if not self._picker_lock.acquire(blocking=False):raise ValidationError("The file picker is already open.")
            try:
                destination=self._transfer_picker(kind,True)
                return self._transfer.export(destination,kind) if destination else None
            finally:self._picker_lock.release()
        return self._run(operation)

    def automatic_backup_status(self):
        return self._run(self._automatic_backups.status)

    def configure_automatic_backups(self,changes):
        def operation():
            result=self._automatic_backups.configure(changes)
            self._automatic_backups.start()
            return result
        return self._run(operation)

    def choose_automatic_backup_folder(self):
        def operation():
            if not self._picker_lock.acquire(blocking=False):raise ValidationError('A file picker is already open.')
            try:
                selected=self._pick_poster_folder()
                if selected is None:return self._automatic_backups.status()
                result=self._automatic_backups.configure(folder=selected)
                self._automatic_backups.start()
                return result
            finally:self._picker_lock.release()
        return self._run(operation)

    def open_automatic_backup_folder(self):
        def operation():
            folder=self._automatic_backups.folder()
            if folder is None or not folder.is_dir():raise ValidationError('The backup folder is unavailable. Connect the drive or choose another folder.')
            os.startfile(folder)
            return True
        return self._run(operation)

    def automatic_backup_now(self):
        return self._run(self._automatic_backups.request)

    def start_automatic_backups(self):
        return self._run(self._automatic_backups.start)

    def prepare_library_import(self,kind="json"):
        def operation():
            if kind not in ("json","zip","csv","screen_csv","game_csv","text"):raise ValidationError("This import format is not supported.")
            if not self._picker_lock.acquire(blocking=False):raise ValidationError("The file picker is already open.")
            try:
                source=self._transfer_picker(kind,False)
                return self._transfer.prepare(source,kind) if source else None
            finally:self._picker_lock.release()
        return self._run(operation)

    def inspect_import_columns(self,token,options=None,status_column=None):
        return self._run(lambda:self._transfer.inspect_columns(token,options,status_column))

    def map_import_columns(self,token,config):
        return self._run(lambda:self._transfer.configure_columns(token,config))

    def prepare_title_import(self,text):
        return self._run(lambda:self._transfer.prepare_titles(text))

    def item_collection(self,item_id):
        def operation():
            from . import collection_data
            item=self._store.get_item(item_id)
            with self._store._connection() as connection:
                return collection_data.read(connection,item["id"]).get(item["id"],{"locations":[],"identifiers":[]})
        return self._run(operation)

    def review_library_import(self,token,page=0,changes=None):
        return self._run(lambda:self._transfer.review(token,page,changes))

    def confirm_library_import(self,token,revision,confirmed=False):
        def operation():
            kind=self._transfer._session(token)['kind']
            result=self._transfer.commit(token,revision,confirmed)
            result['completion_job']=self._enqueue_completion(result['item_ids']) if kind not in ('json','zip') else None
            return result
        return self._run(operation)

    def bulk_library_import(self,token,field,value,selected_only=False,page=0):
        return self._run(lambda:self._transfer.bulk(token,field,value,selected_only,page))

    def discard_library_import(self,token):
        return self._run(lambda:self._transfer.discard(token))

    def _cover(self, item, poster_state=None, detailed=True, *, cover_lookup=None):
        if cover_lookup is None:
            cover_lookup = self._cover_manager.cover_lookup()
        item=dict(item)
        display_path=item.get("cover_path")
        display=None
        if type(item.get("id")) is int:
            if poster_state is None:poster_state=self._posters.states([item["id"]]).get(item["id"])
            resolved = self._posters.resolve(item, poster_state, available=lambda value: cover_lookup(value) is not None)
            # Keep the stored reference for revision checks; fallback affects only display.
            display_path=resolved.pop("cover_path")
            if detailed:item.update(resolved)
            display=resolved["display_cover_type"]
            if detailed:
                variants={}
                for kind in ("official","generated","custom"):
                    url=self._image_url(item.get(kind+"_cover_path"), cover_lookup)
                    variants[kind]={"available":url!="assets/blank.svg","url":url}
                item["cover_variants"]=variants
        if item.get("cover_mode")=="none":url="assets/blank.svg"
        elif detailed and display in ("official","generated","custom"):url=item["cover_variants"][display]["url"]
        else:url=self._image_url(display_path, cover_lookup)
        item["cover_url"]=url;item["has_cover"]=url!="assets/blank.svg"
        return item

    def _image_url(self, value, cover_lookup=None):
        if cover_lookup is None:
            cover_lookup = self._cover_manager.cover_info
        cover = cover_lookup(value)
        if cover is None:
            return "assets/blank.svg"
        path, info = cover
        try:
            if path.is_relative_to(self._assets.web/"assets"):return "assets/"+path.relative_to(self._assets.web/"assets").as_posix()
            return self._assets.cover_url(path, info)
        except (OSError,ValueError):return "assets/blank.svg"

    def _validate_cover(self, data):
        if not isinstance(data, dict) or not data.get("cover_path"):
            return
        value = data["cover_path"]
        if not isinstance(value, str) or Path(value).is_absolute():
            raise ValidationError("The cover must be inside the FeinList data directory.")
        path = (self._root / value).resolve()
        if not path.is_relative_to(self._root) or not (path.is_relative_to(self._covers.resolve()) or path.is_relative_to(self._cover_manager.posters.resolve()) or path.is_relative_to((self._root / "web/assets").resolve())):
            raise ValidationError("The cover must be inside the FeinList data directory.")

    def _run(self, operation):
        try:
            with self._initialize_lock:
                if not self._ready:
                    self._store.initialize()
                    self._covers.mkdir(parents=True, exist_ok=True)
                    self._ready = True
            return {"ok": True, "data": operation()}
        except ImportConflict as error:
            return {"ok":False,"error":{"code":"already_exists" if error.exact else "link_candidate","message":str(error)},"duplicates":[{"id":i["id"],"title":i["title"],"release_year":i["release_year"],"category":i["category"],"can_link":i["category"]=="game" or (not i["source_provider"] and not i["source_id"])} for i in error.items]}
        except CatalogError as error:
            return {"ok":False,"error":{"code":error.code,"message":str(error),"retry_after":error.retry_after}}
        except DuplicateWarning as error:
            return {"ok": False, "error": {"code": "duplicate", "message": str(error)}, "duplicates": [{"id": item["id"], "title": item["title"], "release_year": item["release_year"], "category": item["category"]} for item in error.items]}
        except (ValidationError, RecordNotFound, LibraryError) as error:
            return {"ok": False, "error": {"code": "not_found" if isinstance(error, RecordNotFound) else "validation", "message": str(error)}}
        except (sqlite3.Error, OSError):
            logging.exception("Local library operation failed")
            return {"ok": False, "error": {"code": "database_error", "message": "Could not read or save the library. Check access to the FeinList folder and try again. Data was not cleared."}}
        except Exception:
            logging.exception("Unexpected library operation failure")
            return {"ok": False, "error": {"code": "internal_error", "message": "Could not complete the action. Try again. Details were saved in the FeinList log."}}

    def get_library(self, filters=None):
        def operation():
            result = self._store.get_library(filters)
            states=self._posters.states([item["id"] for item in result["items"]])
            cover_lookup = self._cover_manager.cover_lookup()
            detailed = (filters or {}).get("summary") is not True
            result["items"] = [self._cover(item, states[item["id"]], detailed=detailed, cover_lookup=cover_lookup) for item in result["items"]]
            return result
        return self._run(operation)

    def get_settings(self):
        def operation():
            keys=self._catalog._keys()
            sources={}
            for source in SOURCES.values():
                if not source.enabled:continue
                if source.credentials:
                    signature=source.signature(keys)
                    sources[source.id]={"saved":bool(signature),"verified":bool(signature and self._verified_sources.get(source.id)==signature)}
                else:sources[source.id]={"key_required":False,"verified":self._verified_sources.get(source.id) is True}
            return {"preferences":self._configuration.get(),"sources":sources,"registry":[source.public() for source in SOURCES.values()],"version":VERSION,"automatic_backups":self._automatic_backups.status()}
        return self._run(operation)

    def save_settings(self,changes):
        def operation():
            result=self._configuration.save(changes)
            if "cover_preference" in changes:self._posters.update_preference()
            if 'automatic_completion' in changes:
                if changes['automatic_completion']:self._completion.resume()
                else:self._completion.pause()
            return result
        return self._run(operation)

    def save_api_key(self,provider,value=None,remove=False):
        def operation():
            result=self._configuration.save_key(provider,value,remove)
            self._verified_sources.pop(provider,None)
            return result
        return self._run(operation)

    def save_source_credentials(self,provider,values=None,remove=False):
        def operation():
            result=self._configuration.save_credentials(provider,values,remove)
            self._verified_sources.pop(provider,None)
            return result
        return self._run(operation)

    def check_source(self,provider):
        def operation():
            source=SOURCES.get(provider)
            if not source or not source.enabled:raise ValidationError("Unknown data source.")
            self._verified_sources.pop(provider,None)
            if not source.check_supported:raise ValidationError(source.probe_hint)
            if provider=="steam_posters":
                item=self._catalog._adapter_provider("steam").details({"category":"game","source_id":"620"})
                if not item.get("_image"):raise CatalogError("cover_unavailable","Steam did not return a Library Capsule for the connection sample.")
                info=self._catalog.http.request("steam",item["_image"],image=True,head=True,timeout=4)
                if info.get("content_type","").split(";",1)[0].strip().lower() not in ("image/jpeg","image/png","image/webp"):
                    raise CatalogError("invalid_response","Steam did not return image headers. Downloads still validate actual dimensions.")
                self._verified_sources[provider]=True
                return {"verified":True}
            adapter=self._catalog._adapter_provider(source.provider)
            self._catalog._request(adapter.check)
            # Verify the credential used by this request, never a replacement saved meanwhile.
            self._verified_sources[provider]=source.signature(adapter.keys) if source.credentials else True
            return {"verified":True}
        return self._run(operation)

    def get_item(self, item_id):
        return self._run(lambda: self._cover(self._store.get_item(item_id)))

    def catalog_status(self,category,provider=None):
        return self._run(lambda:self._catalog.status(category,provider))

    def search_catalog(self,category,query,provider=None):
        return self._run(lambda:self._catalog.search(category,query,provider))

    def catalog_details(self,token):
        return self._run(lambda:self._catalog.details(token))

    def catalog_thumbnail(self,token):
        return self._run(lambda:self._catalog.thumbnail(token))

    def import_catalog(self,token,status=None,link_id=None):
        def operation():
            saved,warning = self._catalog.import_choice(token,status,link_id)
            return {"item":self._cover(saved),"warning":warning}
        return self._run(operation)

    def retry_catalog_cover(self,item_id):
        return self._run(lambda:self._cover(self._catalog.retry_cover(item_id)))

    def open_source(self,provider,source_id=None,page_url=None):
        def operation():
            import webbrowser
            homepages = {"steam-terms":"https://steamcommunity.com/dev/apiterms"}
            for source in SOURCES.values():
                homepages[source.id]=source.homepage
                if source.keys_url:homepages[source.id+"-keys"]=source.keys_url
                if source.license_url:homepages[source.id+"-license"]=source.license_url
            url = source_url(provider,source_id) if source_id is not None else homepages.get(provider)
            if not url: raise ValidationError("Unknown data source.")
            if source_id is not None and page_url is not None:
                if provider == "rawg" and isinstance(page_url,str) and re.fullmatch(r"https://rawg\.io/games/[a-z0-9][a-z0-9-]{0,200}/?",page_url):
                    url = page_url
                elif page_url != url:
                    raise ValidationError("The link does not match the official source page.")
            return bool(webbrowser.open(url,new=2))
        return self._run(operation)

    def add_item(self, data, allow_duplicate=False, cover_change=None):
        def operation():
            if not isinstance(data, dict):
                raise ValidationError("Invalid work fields.")
            self._validate_cover(data)
            with self._cover_manager.lock:
                fields = {**data, **self._cover_manager.fields(cover_change,data.get("category","movie"))}
                saved = self._store.add_item(fields, allow_duplicate)
                self._cover_manager.finish(cover_change)
            self._enqueue_completion([saved['id']])
            return self._cover(saved)
        return self._run(operation)

    def update_item(self, item_id, changes, allow_duplicate=False, cover_change=None):
        def operation():
            if not isinstance(changes, dict):
                raise ValidationError("Invalid work fields.")
            self._validate_cover(changes)
            with self._cover_manager.lock:
                fields = {**changes, **self._cover_manager.fields(cover_change,changes.get("category",self._store.get_item(item_id)["category"]))}
                saved = self._store.update_item(item_id, fields, allow_duplicate)
                self._cover_manager.finish(cover_change)
            return self._cover(saved)
        return self._run(operation)

    def choose_cover(self):
        def operation():
            if not self._picker_lock.acquire(blocking=False):
                raise ValidationError("The image picker is already open.")
            try:
                selected = self._file_picker()
                return self._cover_manager.stage_selected(selected) if selected else None
            except OSError:
                raise ValidationError("Could not read or copy the selected image. Check file access. The previous cover was preserved.") from None
            finally:
                self._picker_lock.release()
        return self._run(operation)

    def discard_cover(self, token):
        return self._run(lambda: self._cover_manager.discard(token))

    def set_cover(self, item_id, token=None, remove=False):
        if remove is not True and not isinstance(token, str):
            return {"ok": False, "error": {"code": "validation", "message": "Choose a cover image."}}
        change = {"action": "remove"} if remove is True else {"action": "replace", "token": token}
        return self.update_item(item_id, {}, cover_change=change)

    def select_cover_type(self,item_id,kind):
        return self._run(lambda:self._cover(self._posters.choose(item_id,kind)))

    def remove_custom_cover(self,item_id):
        return self._run(lambda:self._cover(self._posters.remove_custom(item_id)))

    def _pick_poster_folder(self):
        if self._window is None:raise ValidationError('The folder picker is not ready.')
        import webview
        selected=self._window.create_file_dialog(webview.FileDialog.FOLDER,allow_multiple=False)
        return selected[0] if selected else None

    def prepare_poster_pack(self,rescan=False):
        def operation():
            if type(rescan) is not bool:raise ValidationError('Invalid poster scan.')
            if not self._picker_lock.acquire(blocking=False):raise ValidationError('A file picker is already open.')
            try:
                folder=self._posters.directory/'generated' if rescan else self._poster_picker()
                if not folder:return None
                if rescan:folder.mkdir(parents=True,exist_ok=True)
                return self._poster_packs.prepare(folder,rescan)
            finally:self._picker_lock.release()
        return self._run(operation)

    def import_poster_pack(self,token,confirmed=False):
        return self._run(lambda:self._poster_packs.commit(token,confirmed))

    def open_poster_folder(self,kind):
        def operation():
            if kind not in ('official','generated','custom'):raise ValidationError('Choose a poster folder.')
            path=(self._posters.directory/kind).resolve()
            if not path.is_relative_to(self._root):raise ValidationError('The poster folder must stay inside FeinList.')
            for scope in ('screen','games'):(path/scope).mkdir(parents=True,exist_ok=True)
            os.startfile(path)
            return True
        return self._run(operation)

    def set_status(self, item_id, status):
        return self._run(lambda: self._cover(self._store.update_item(item_id, {"status": status})))

    def delete_item(self, item_id, confirmed=False):
        def operation():
            if confirmed is not True:
                raise ValidationError("Confirm removal of the work.")
            return self._store.delete_item(item_id)
        return self._run(operation)
