"""Synthetic Steam Store data for metadata/UI tests. Never uses local keys."""
import json
from .catalog_fixtures import FakeCatalogHTTP
from .test_covers import png


class StoreHTTP(FakeCatalogHTTP):
    def __init__(self):
        super().__init__()
        self.rows={};self.change=None;self.poster=png(600,900)

    def request(self,provider,url,**kwargs):
        if provider!="steam":return super().request(provider,url,**kwargs)
        self.calls.append((provider,url,kwargs))
        if self.failure:raise self.failure
        if kwargs.get("head"):return {"content_type":"image/png","content_length":len(self.poster)}
        if kwargs.get("image"):return self.poster,"image/png"
        request=json.loads(kwargs["params"]["input_json"])
        appid=request["ids"][0]["appid"]
        row=dict(id=appid,appid=appid,item_type=0,success=1,visible=True,type=0,name=f"Store fixture {appid}",
                 release={"steam_release_date":1303186800},basic_info={"short_description":"A short <b>English</b> description.<script>bad()</script>"},
                 assets={"asset_url_format":f"steam/apps/{appid}/${{FILENAME}}?t=123","library_capsule_2x":"a"*40+"/library_capsule_2x.jpg"})
        row.update(self.rows.get(str(appid),{}))
        if self.change:row=self.change(row)
        return {"response":{"store_items":[row]}}
