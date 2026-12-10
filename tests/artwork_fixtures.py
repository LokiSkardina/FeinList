"""Controlled public Steam asset descriptions and images; no real requests."""
import json
import re
from .steam_fixtures import SteamHTTP
from .test_covers import png
from feinlist.catalog_http import CatalogError


class ArtworkHTTP(SteamHTTP):
    def __init__(self):
        super().__init__()
        self.artwork_calls=[];self.modes={};self.failure=None;self.hook=None
        self.poster=png(600,900)

    def request(self,provider,url,**kwargs):
        if "IStoreBrowseService/GetItems" not in url and "/store_item_assets/" not in url:return super().request(provider,url,**kwargs)
        stage="metadata" if "IStoreBrowseService" in url else "head" if kwargs.get("head") else "image"
        appid=str(json.loads(kwargs["params"]["input_json"])["ids"][0]["appid"]) if stage=="metadata" else re.search(r"/apps/([0-9]+)/",url)[1]
        self.artwork_calls.append((appid,stage,url))
        if self.hook:self.hook(appid,stage,kwargs)
        if kwargs.get("cancel") and kwargs["cancel"]():raise CatalogError("cancelled","Stopped fixture")
        if self.failure:raise self.failure
        mode=self.modes.get(appid,"")
        if mode=="timeout":raise CatalogError("timeout","Synthetic timeout")
        if mode=="http":raise CatalogError("http_503","Synthetic unavailable source")
        if stage=="metadata":
            assets={"asset_url_format":f"steam/apps/{appid}/${{FILENAME}}?t=123","library_capsule":"a"*40+"/library_capsule.jpg","library_capsule_2x":"b"*40+"/library_capsule_2x.jpg"}
            return {"response":{"store_items":[{"appid":int(appid),"success":1,"assets":{} if mode=="no_assets" else assets}]}}
        if mode=="404":raise CatalogError("http_404","Synthetic missing poster")
        if stage=="head":return {"content_type":"text/html" if mode=="head_html" else "image/png","content_length":100000000 if mode=="huge" else len(self.poster)}
        if mode=="html":return b"<html>not an image</html>","text/html"
        if mode=="damaged":return b"not a PNG","image/png"
        if mode=="landscape":return png(900,600),"image/png"
        if mode=="icon":return png(48,48),"image/png"
        if mode=="small":return png(300,450),"image/png"
        return self.poster,"image/png"
