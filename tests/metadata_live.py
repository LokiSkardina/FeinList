"""Opt-in, three fixed public AppIDs. No real library/key/profile access."""
import base64
import json
from pathlib import Path
from uuid import uuid4

from feinlist.api import LibraryAPI
from feinlist.catalog_service import suffix_for
from feinlist.covers import image_info
from tests.performance_run import protected_files

ROOT=Path(__file__).resolve().parents[1]


def run():
    before=protected_files()
    folder=ROOT/".cache/iteration9_2"/("public-"+uuid4().hex[:10]);folder.mkdir()
    api=LibraryAPI(folder/"library.sqlite3",ROOT)
    def decode(url):
        data=base64.b64decode(url.split(",",1)[1]);info=image_info(data,suffix_for(data))
        return dict(ok=True,width=info["width"],height=info["height"])
    # Container validation here; actual decoding is checked by visual inspection
    # of these files and the real WebView fixture suite.
    api._cover_manager.decoder=decode
    def ok(response):
        if not response["ok"]:raise RuntimeError(str(response["error"]))
        return response["data"]
    rows=[]
    for appid in (10,620,1030300):
        item=ok(api.add_item(dict(category="game",title="Public metadata sample "+str(appid),source_provider="steam",source_id=str(appid),status="paused")))
        batch=ok(api.create_matching_job([item["id"]],"auto",True))
        ok(api.resume_matching_job(batch["id"],1,True));batch=ok(api.next_matching_work(batch["id"]))["batch"]
        assert batch["counts"]["review"]==1,batch
        preview=ok(api.preview_matching_work(batch["id"],0,0))
        assert preview["candidate"]["source_id"]==str(appid)
        saved=ok(api.apply_matching_work(batch["id"],0,0,preview["revision"],["title","description","release_year","source","cover"],True,True))["item"]
        assert saved["status"]=="paused" and saved["category"]=="game"
        image=image_info((ROOT/saved["cover_path"]).read_bytes(),Path(saved["cover_path"]).suffix) if saved["cover_path"] else None
        rows.append(dict(appid=appid,title=saved["title"],year=saved["release_year"],description_available=bool(saved["description"]),cover_path=saved["cover_path"],image=image))
    archive=folder/"backup.zip";api._transfer_picker=lambda *args:archive
    ok(api.export_library("zip"))
    restored=folder/"restored";restored.mkdir()
    target=LibraryAPI(restored/"library.sqlite3",ROOT);target._cover_manager.decoder=decode;target._transfer_picker=lambda *args:archive
    preview=ok(target.prepare_library_import("zip"));ok(target.confirm_library_import(preview["token"],preview["revision"],True))
    assert ok(target.get_library())["total"]==3
    report=dict(ok=all(row["cover_path"] and row["year"] for row in rows),database=str(api._store.path.relative_to(ROOT)),rows=rows,zip_restore_records=3,working_files_unchanged=before==protected_files())
    report["ok"]=report["ok"] and report["working_files_unchanged"]
    (ROOT/".cache/iteration9_2/public-metadata-result.json").write_text(json.dumps(report,indent=2),encoding="utf-8")
    print(json.dumps(report,ensure_ascii=True));return 0 if report["ok"] else 1


if __name__=="__main__":raise SystemExit(run())
