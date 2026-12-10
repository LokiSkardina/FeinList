"""Small opt-in public artwork check. No working SQLite, keys or profile access."""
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
    before=protected_files();folder=ROOT/".cache/iteration9_1"/("public-"+uuid4().hex[:10]);folder.mkdir()
    api=LibraryAPI(folder/"library.sqlite3",ROOT)
    def decode(url):
        data=base64.b64decode(url.split(",",1)[1]);info=image_info(data,suffix_for(data))
        return dict(ok=True,width=info["width"],height=info["height"])
    # Header/container validation here; the resulting files are visually decoded
    # separately. Real WebView decoding is exercised by the desktop fixture suite.
    api._cover_manager.decoder=decode
    ids=[]
    for appid in (413150,620,1030300):
        value=api.add_item(dict(category="game",title="Public artwork sample "+str(appid),source_provider="steam",source_id=str(appid)))
        assert value["ok"],value;ids.append(value["data"]["id"])
    batch=api.create_steam_artwork(ids,True)["data"]
    for phase in ("check","download"):
        response=api.resume_steam_artwork(batch["id"],phase,3,True);assert response["ok"],response;batch=response["data"]
        for _ in range(4):
            response=api.next_steam_artwork(batch["id"]);assert response["ok"],response;batch=response["data"]
            if batch["state"]!="active":break
    items=api.get_library()["data"]["items"]
    with api._store._connection() as c:
        rows=[dict(row) for row in c.execute("SELECT appid,state,url,message FROM steam_artwork_work ORDER BY ordinal")]
    report=dict(ok=bool(batch["counts"].get("done")) and protected_files()==before,database=str(api._store.path.relative_to(ROOT)),counts=batch["counts"],rows=rows,files=[item["cover_path"] for item in items if item["cover_path"]],protected_files_unchanged=protected_files()==before)
    (ROOT/".cache/iteration9_1/public-artwork-result.json").write_text(json.dumps(report,indent=2),encoding="utf-8")
    print(json.dumps(report));return 0 if report["ok"] else 1


if __name__=="__main__":raise SystemExit(run())
