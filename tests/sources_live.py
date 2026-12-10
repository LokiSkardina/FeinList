"""Opt-in TVmaze probe using the public IMDb example from its API docs."""
import base64
import hashlib
import json
from pathlib import Path
from uuid import uuid4

from feinlist.api import LibraryAPI
from feinlist.catalog_service import suffix_for
from feinlist.covers import image_info

ROOT=Path(__file__).resolve().parents[1]


def protected():
    return {str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest()
        for name in (".data","exports","backups") for p in (ROOT/name).rglob("*") if p.is_file()}


def run():
    before=protected();folder=ROOT/".cache/extensible-sources-20261023"/("live-"+uuid4().hex[:10]);folder.mkdir()
    api=LibraryAPI(folder/"library.sqlite3",ROOT)
    def ok(result):
        if not result["ok"]:raise RuntimeError(result["error"]["code"]+": "+result["error"]["message"])
        return result["data"]
    def decode(url):
        data=base64.b64decode(url.split(",",1)[1]);info=image_info(data,suffix_for(data))
        return dict(ok=True,width=info["width"],height=info["height"])
    api._cover_manager.decoder=decode
    result=dict(ok=False,database=str(api._store.path.relative_to(ROOT)))
    try:
        choices=ok(api.search_catalog("series","tt0944947","tvmaze"))
        if len(choices["items"])!=1:raise RuntimeError("The documented IMDb example did not resolve uniquely.")
        detail=ok(api.catalog_details(choices["items"][0]["token"]))
        saved=ok(api.import_catalog(detail["token"],"paused"))["item"]
        restored=LibraryAPI(api._store.path,ROOT);item=ok(restored.get_item(saved["id"]))
        manifest,_,_=api._transfer.snapshot(False)
        result.update(ok=bool(item["has_cover"] and item["description"] and manifest.get("attributions")),
            source=item["source_provider"],source_id=item["source_id"],source_url=item["source_url"],
            year=item["release_year"],description_available=bool(item["description"]),genres_available=bool(item["genres"]),
            local_cover=item["cover_path"],license=manifest["attributions"][0]["license"],
            restart_verified=item["status"]=="paused",credentials_created=api._configuration.keys.exists())
    except Exception as error:result["error"]=str(error)
    result["working_files_unchanged"]=before==protected()
    result["ok"]=result["ok"] and result["working_files_unchanged"] and not result.get("credentials_created",False)
    (ROOT/".cache/extensible-sources-20261023/live-output.json").write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps(result,ensure_ascii=True));return 0 if result["ok"] else 1


if __name__=="__main__":raise SystemExit(run())
