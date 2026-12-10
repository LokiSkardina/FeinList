"""Catalog orchestration: backend-only credentials, opaque choices and imports."""

import base64
import json
import threading
import time
from collections import OrderedDict
from uuid import uuid4

from .catalog_http import CatalogError, HTTPSClient, IMAGE_HOSTS, safe_url, pauses_search
from .catalogs import source_url
from .sources import SOURCES, CATALOGS, DEFAULT_CATALOGS, NAMES, catalog_sources, create_adapter
from .covers import image_info
from .storage import EDITABLE_FIELDS, ValidationError, clean_fields


def suffix_for(data):
    if data.startswith(b"\x89PNG\r\n\x1a\n"): return ".png"
    if data.startswith(b"\xff\xd8\xff"): return ".jpg"
    if data.startswith(b"RIFF") and data[8:12] == b"WEBP": return ".webp"
    raise CatalogError("image_format","The catalog returned an unsupported cover format.")


class CatalogService:
    def __init__(self, key_file, store, covers, http=None):
        self.key_file,self.store,self.covers = key_file,store,covers
        self.http = http or HTTPSClient()
        self._lock = threading.RLock()
        self._tokens = OrderedDict()
        self._searches = OrderedDict()
        self._thumbs = OrderedDict()

    def _keys(self):
        if not self.key_file.is_file(): return {}
        try:
            if self.key_file.stat().st_size > 32768: raise ValueError()
            result = json.loads(self.key_file.read_text(encoding="utf-8-sig"))
            if not isinstance(result,dict): raise ValueError()
            for name in {c.field for source in SOURCES.values() for c in source.credentials}:
                value = result.get(name,"")
                if not isinstance(value,str) or len(value)>4096 or any(ord(c)<32 for c in value): raise ValueError()
            return result
        except (OSError,ValueError):
            raise CatalogError("configuration","Could not read .data/api_keys.json. Check its JSON format; keys were not logged.") from None

    def status(self,category,provider=None):
        return self._provider_status(self._resolve_provider(category,provider))

    def _resolve_provider(self,category,provider=None):
        if category not in DEFAULT_CATALOGS: raise ValidationError("Choose a work category.")
        candidates=catalog_sources(category,"search")
        if provider in (None,"auto"):
            keys=self._keys();default=DEFAULT_CATALOGS[category]
            available=[s.provider for s in candidates if s.configured(keys)]
            return default if default in available or not available else available[0]
        if provider not in {s.provider for s in candidates}:
            raise ValidationError("This source is unavailable for the selected category.")
        return provider

    def _provider_status(self,provider):
        if provider == "anilist":
            return {"provider":provider,"name":"AniList","configured":False,"message":"AniList is disabled pending permission to use it in FeinList. Manual entry is available."}
        source=CATALOGS.get(provider)
        if not source:raise ValidationError("Unknown data source.")
        configured=source.configured(self._keys() if source.credentials else {})
        message=f"{source.name} is not configured. Add its credentials in Settings or add a work manually."
        return {"provider":provider,"name":NAMES[provider],"configured":configured,"message":f"Search in {NAMES[provider]}" if configured else message}

    def _adapter_provider(self,provider):
        state = self._provider_status(provider)
        if not state["configured"]: raise CatalogError("not_configured",state["message"])
        source=CATALOGS[state["provider"]]
        return create_adapter(state["provider"],self.http,self._keys() if source.credentials else {})

    @staticmethod
    def _request(function,*args):
        try: return function(*args)
        except (KeyError,TypeError,ValueError,AttributeError):
            raise CatalogError("invalid_response","The source returned incomplete or invalid data. Manual entry is available.") from None

    def _remember(self,item,*,detailed=False):
        with self._lock:
            token = uuid4().hex
            self._tokens[token] = {"item":item,"time":time.monotonic(),"detailed":detailed or bool(item.get("_detailed"))}
            while len(self._tokens)>512: self._tokens.popitem(last=False)
        return token

    def _choice(self,token):
        with self._lock:
            value = self._tokens.get(token) if isinstance(token,str) else None
            if value is None or time.monotonic()-value["time"]>1800:
                raise CatalogError("expired","The search result expired. Search for the work again.")
            return dict(value)

    @staticmethod
    def _public(item,token):
        return {**{key:value for key,value in item.items() if not key.startswith("_")},"token":token}

    def search(self,category,query,provider=None):
        if not isinstance(query,str) or len(query)>300: raise ValidationError("Enter a title up to 300 characters.")
        query = " ".join(query.split())
        if not query: return {"items":[],"notice":None}
        selected = self._resolve_provider(category,provider)
        adapter = self._adapter_provider(selected)
        cache_key = (category,selected,query.casefold())
        with self._lock:
            cached = self._searches.get(cache_key)
            if cached and time.monotonic()-cached[0]<90: return cached[1]
        items,notice = self._request(adapter.search,category,query)
        result = {"items":[self._public(item,self._remember(item)) for item in items],"notice":notice}
        with self._lock:
            self._searches[cache_key] = (time.monotonic(),result)
            while len(self._searches)>32: self._searches.popitem(last=False)
        return result

    def details(self,token):
        choice = self._choice(token)
        if not choice["detailed"]:
            adapter = self._adapter_provider(choice["item"]["source_provider"])
            item = self._request(adapter.details,choice["item"])
            with self._lock:
                self._tokens[token].update(item=item,detailed=True)
        else: item = choice["item"]
        return self._public(item,token)

    def thumbnail(self,token):
        item = self._choice(token)["item"]
        self._adapter_provider(item["source_provider"])
        url = item.get("_thumbnail")
        if not url: return None
        with self._lock:
            if url in self._thumbs: return self._thumbs[url]
        safe_url(url,IMAGE_HOSTS)
        data,content_type = self.http.request(item["source_provider"],url,image=True)
        if len(data)>512*1024: return None
        info = image_info(data,suffix_for(data))
        if item["source_provider"] == "steam":
            from .steam_artwork import portrait_info
            portrait_info(data,content_type)
        if info["width"]*info["height"]>2_000_000: return None
        result = f"data:{info['mime']};base64,"+base64.b64encode(data).decode()
        with self._lock:
            self._thumbs[url] = result
            while len(self._thumbs)>32: self._thumbs.popitem(last=False)
        return result

    def _download(self,item):
        if not item.get("_image"): return None, None
        problems=[]
        for url in list(dict.fromkeys(item.get("_image_candidates") or [item["_image"]]))[:3]:
            try:
                self._adapter_provider(item["source_provider"])
                safe_url(url,IMAGE_HOSTS)
                data,mime = self.http.request(item["source_provider"],url,image=True)
                if item["source_provider"] == "steam":
                    from .steam_artwork import portrait_info
                    portrait_info(data,mime)
                return self.covers.store_catalog(data,suffix_for(data),item["category"]),None
            except CatalogError as error:
                problems.append(str(error))
                # An oversized individual image may have a smaller alternative.
                if pauses_search(error) and error.code!="response_size":break
            except ValidationError as error:problems.append(str(error))
            except OSError:
                problems.append("Could not save the cover locally. Check folder access and free space.")
                break
        reason=" ".join(dict.fromkeys(problems)) or "No suitable cover was returned."
        return None,NAMES.get(item["source_provider"],item["source_provider"])+": "+reason+" Other selected metadata can still be saved. Retry the cover or choose an image manually."

    def import_choice(self,token,status=None,link_id=None):
        self.details(token)
        item = self._choice(token)["item"]
        metadata = {key:value for key,value in item.items() if key in EDITABLE_FIELDS}
        metadata = clean_fields({**metadata,"status":status})
        needs_image = self.store.check_import(metadata,link_id)
        warning = None
        if needs_image:
            metadata["cover_path"],warning = self._download(item)
        saved = self.store.import_item(metadata,link_id)
        return saved,warning

    def retry_cover(self,item_id):
        current = self.store.get_item(item_id)
        if current["cover_mode"] != "auto" or self.covers.available(current["cover_path"]):
            return current
        provider = current["source_provider"]
        if provider not in CATALOGS: raise ValidationError("This work has no connected source.")
        source_url(provider,current["source_id"])
        adapter = self._adapter_provider(provider)
        item = self._request(adapter.details,current)
        path,warning = self._download(item)
        if not path: raise CatalogError("cover_unavailable",warning or "The source does not have a cover yet.")
        return self.store.attach_catalog_cover(current["id"],path,expected_path=current["cover_path"])
