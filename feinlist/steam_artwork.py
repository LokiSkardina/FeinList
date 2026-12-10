"""Explicit, resumable Steam Library Capsule discovery and local cover downloads."""
from . import posters
import json
import hashlib
import os
import re
import threading
from contextlib import contextmanager
from uuid import uuid4

from . import game_sources
from .catalog_http import CatalogError, safe_url
from .catalog_service import suffix_for
from .covers import MAX_BYTES, image_info
from .storage import ValidationError, now, record_id, serialize

CDN = "https://shared.fastly.steamstatic.com/store_item_assets/"
MIMES = {"image/jpeg", "image/png", "image/webp"}


def capsule_urls(appid, assets):
    """Use each capsule's own path, including its content hash; never a header hash."""
    game_sources.identity("steam", appid)
    if not isinstance(assets, dict):return []
    template = assets.get("asset_url_format", "")
    if not isinstance(template, str):return []
    if template.startswith(CDN):template = template[len(CDN):]
    if not re.fullmatch(r"steam/apps/"+re.escape(appid)+r"/\$\{FILENAME\}(?:\?t=[0-9]{1,20})?", template):return []
    urls = []
    # Steam's legacy non-2x resource is often only 300×450 despite its filename.
    for field in ("library_capsule_2x", "library_capsule"):
        path = assets.get(field)
        if isinstance(path, str) and re.fullmatch(r"(?:[a-fA-F0-9]{16,64}/)?library_(?:600x900|capsule)(?:_2x)?(?:_english)?\.(?:jpg|png|webp)", path):
            url = CDN+template.replace("${FILENAME}", path)
            if url not in urls:urls.append(url)
    return urls


def portrait_info(data, mime):
    if mime.split(";", 1)[0].strip().lower() not in MIMES:
        raise ValidationError("Steam returned a non-image response. The placeholder was kept.")
    suffix = suffix_for(data)
    info = image_info(data, suffix)
    if info["width"] < 600 or info["height"] < 900 or abs(info["width"]/info["height"]-2/3) > 0.015:
        raise ValidationError("This is not a full-size vertical Library Capsule (at least 600 × 900, 2:3). The placeholder was kept.")
    return suffix, info


class SteamArtwork:
    def __init__(self, store, catalog, covers):
        self.store, self.catalog, self.covers = store, catalog, covers
        self._lock = threading.Lock()

    @contextmanager
    def _worker(self):
        if not self._lock.acquire(blocking=False):raise ValidationError("A Steam artwork request is already running.")
        try:
            with (self.store.path.parent/".steam-artwork.lock").open("a+b") as stream:
                stream.seek(0,2)
                if not stream.tell():stream.write(b"0");stream.flush()
                stream.seek(0)
                try:
                    if os.name == "nt":
                        import msvcrt
                        msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
                    else:
                        import fcntl
                        fcntl.flock(stream.fileno(), fcntl.LOCK_EX|fcntl.LOCK_NB)
                except OSError:raise ValidationError("Another window is processing Steam artwork. Wait for its request to finish.") from None
                try:yield
                finally:
                    stream.seek(0)
                    if os.name == "nt":msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
                    else:fcntl.flock(stream.fileno(), fcntl.LOCK_UN)
        finally:self._lock.release()

    @staticmethod
    def _exists(c):return bool(c.execute("SELECT 1 FROM sqlite_master WHERE name='steam_artwork_jobs' AND type='table'").fetchone())

    @staticmethod
    def _schema(c):
        c.execute("CREATE TABLE IF NOT EXISTS steam_artwork_jobs(id TEXT PRIMARY KEY,state TEXT NOT NULL DEFAULT 'paused',phase TEXT NOT NULL DEFAULT 'check',budget INTEGER NOT NULL DEFAULT 0,created_at TEXT NOT NULL)")
        c.execute("""CREATE TABLE IF NOT EXISTS steam_artwork_work(
            job_id TEXT NOT NULL REFERENCES steam_artwork_jobs(id) ON DELETE CASCADE,
            ordinal INTEGER NOT NULL,item_id INTEGER NOT NULL,appid TEXT NOT NULL,title TEXT NOT NULL,
            expected_path TEXT,state TEXT NOT NULL DEFAULT 'pending',candidates TEXT,url TEXT,
            size INTEGER,cached_path TEXT,message TEXT NOT NULL DEFAULT '',stage TEXT NOT NULL DEFAULT 'check',
            PRIMARY KEY(job_id,ordinal))""")
        c.execute("CREATE INDEX IF NOT EXISTS steam_artwork_queue ON steam_artwork_work(job_id,state,ordinal)")

    def _job(self,c,job):
        if not isinstance(job,str) or not re.fullmatch(r"[a-f0-9]{32}",job) or not self._exists(c):raise ValidationError("Steam artwork batch not found.")
        row=c.execute("SELECT * FROM steam_artwork_jobs WHERE id=?",(job,)).fetchone()
        if row is None:raise ValidationError("Steam artwork batch not found.")
        return dict(row)

    def _appid(self,item,identities):
        ids=identities.get(item["id"],set())
        if item["source_provider"]=="steam" and item["source_id"] in ids:return item["source_id"]
        return next(iter(ids)) if len(ids)==1 else None

    @staticmethod
    def _identities(c):
        result={}
        for (provider,source_id),ids in game_sources.index(c).items():
            if provider=="steam":
                try:game_sources.identity(provider,source_id)
                except ValidationError:continue
                for item_id in ids:result.setdefault(item_id,set()).add(source_id)
        return result

    def _eligible(self,item):
        return item["category"]=="game" and item["cover_mode"]=="auto" and not self.covers.available(item["cover_path"])

    def listing(self,page=0):
        if type(page) is not int or page<0:raise ValidationError("Invalid artwork page.")
        with self.store._connection() as c:
            identities=self._identities(c)
            items=[dict(row) for row in c.execute("SELECT id,title,category,source_provider,source_id,cover_path,cover_mode FROM library_items WHERE category='game' ORDER BY id")]
        selected=[dict(id=item["id"],title=item["title"],appid=self._appid(item,identities)) for item in items if self._eligible(item) and self._appid(item,identities)]
        page=min(page,max(0,(len(selected)-1)//50))
        return dict(items=selected[page*50:page*50+50],ids=[item["id"] for item in selected],total=len(selected),page=page,pages=max(1,(len(selected)+49)//50))

    def jobs(self,page=0):
        if type(page) is not int or page<0:raise ValidationError("Invalid batch history page.")
        with self.store._connection() as c:
            if not self._exists(c):return dict(jobs=[],page=0,pages=1)
            total=c.execute("SELECT count(*) FROM steam_artwork_jobs").fetchone()[0];pages=max(1,(total+19)//20);page=min(page,pages-1)
            rows=[dict(row) for row in c.execute("SELECT j.*,(SELECT count(*) FROM steam_artwork_work WHERE job_id=j.id) AS total FROM steam_artwork_jobs j ORDER BY created_at DESC,rowid DESC LIMIT 20 OFFSET ?",(page*20,))]
        return dict(jobs=rows,page=page,pages=pages)

    def create(self,ids,confirmed=False):
        if confirmed is not True or not isinstance(ids,list) or not 1<=len(ids)<=20000:raise ValidationError("Confirm a selection of 1–20,000 games.")
        ids=list(dict.fromkeys(record_id(value) for value in ids));job=uuid4().hex
        with self.store._connection(write=True) as c:
            identities=self._identities(c)
            items={row["id"]:dict(row) for row in c.execute("SELECT id,title,category,source_provider,source_id,cover_path,cover_mode FROM library_items WHERE category='game'")}
            rows=[]
            for item_id in ids:
                item=items.get(item_id)
                if not item or not self._eligible(item) or not self._appid(item,identities):raise ValidationError("Some selected games now have a cover, are protected, or have no unambiguous Steam AppID. Refresh the selection.")
                rows.append((job,len(rows),item_id,self._appid(item,identities),item["title"],item["cover_path"]))
            self._schema(c);c.execute("INSERT INTO steam_artwork_jobs(id,created_at) VALUES (?,?)",(job,now()))
            c.executemany("INSERT INTO steam_artwork_work(job_id,ordinal,item_id,appid,title,expected_path) VALUES (?,?,?,?,?,?)",rows)
        return self.get(job)

    def get(self,job,page=0):
        if type(page) is not int or page<0:raise ValidationError("Invalid artwork page.")
        with self.store._connection() as c:
            batch=self._job(c,job)
            counts={row["state"]:row["n"] for row in c.execute("SELECT state,count(*) AS n FROM steam_artwork_work WHERE job_id=? GROUP BY state",(job,))}
            total=sum(counts.values());pages=max(1,(total+49)//50);page=min(page,pages-1)
            rows=[dict(row) for row in c.execute("SELECT ordinal,item_id,appid,title,state,size,message,stage FROM steam_artwork_work WHERE job_id=? ORDER BY ordinal LIMIT 50 OFFSET ?",(job,page*50))]
        return dict(**batch,counts=counts,total=total,rows=rows,page=page,pages=pages)

    def resume(self,job,phase,limit=5,confirmed=False):
        if confirmed is not True or phase not in ("check","download") or type(limit) is not int or not 1<=limit<=100:raise ValidationError("Confirm a batch of 1–100 games. Start with 5–10 games.")
        with self._worker(),self.store._connection(write=True) as c:
            self._job(c,job)
            c.execute("UPDATE steam_artwork_work SET state=CASE WHEN cached_path IS NOT NULL THEN 'cached' WHEN state='checking' THEN 'pending' ELSE 'available' END WHERE job_id=? AND state IN ('checking','downloading')",(job,))
            c.execute("UPDATE steam_artwork_jobs SET state='active',phase=?,budget=? WHERE id=?",(phase,limit,job))
        return self.get(job)

    def pause(self,job):
        with self.store._connection(write=True) as c:
            self._job(c,job);c.execute("UPDATE steam_artwork_jobs SET state='paused',budget=0 WHERE id=?",(job,))
        return self.get(job)

    def _active(self,job):
        with self.store._connection() as c:return self._job(c,job)["state"]=="active"

    def _update(self,job,ordinal,**fields):
        with self.store._connection(write=True) as c:
            c.execute("UPDATE steam_artwork_work SET "+",".join(key+"=?" for key in fields)+" WHERE job_id=? AND ordinal=?",[*fields.values(),job,ordinal])

    def _current(self,c,row):
        current=c.execute("SELECT * FROM library_items WHERE id=?",(row["item_id"],)).fetchone()
        if current is None:return None
        item=serialize(current)
        if not self._eligible(item) or item["cover_path"]!=row["expected_path"] or row["item_id"] not in game_sources.owners(c,"steam",row["appid"]):return None
        return item

    def _request(self,job,url,**kwargs):
        try:return self.catalog.http.request("steam",url,timeout=4,cancel=lambda:not self._active(job),**kwargs)
        except CatalogError:raise
        except Exception:raise CatalogError("connection","Could not read Steam artwork. Retry later; existing data was preserved.") from None

    def _check(self,job,row):
        candidates=json.loads(row["candidates"]) if row["candidates"] is not None else None
        if candidates is None:
            params=dict(ids=[dict(appid=int(row["appid"]))],context=dict(language="english",country_code="US"),data_request=dict(include_assets=True))
            result=self._request(job,"https://api.steampowered.com/IStoreBrowseService/GetItems/v1/",params={"input_json":json.dumps(params,separators=(",",":"))})
            items=result.get("response",{}).get("store_items") if isinstance(result,dict) and isinstance(result.get("response"),dict) else None
            if not isinstance(items,list):raise CatalogError("invalid_response","Steam's public artwork description is unavailable or changed. Manual covers remain available.")
            item=next((item for item in items if isinstance(item,dict) and item.get("appid")==int(row["appid"]) and item.get("success")==1),None)
            candidates=capsule_urls(row["appid"],item.get("assets")) if item else []
            self._update(job,row["ordinal"],candidates=json.dumps(candidates))
        for url in candidates:
            if not self._active(job):raise CatalogError("cancelled","Stopped.")
            try:
                info=self._request(job,url,image=True,head=True)
                if not isinstance(info,dict):raise CatalogError("invalid_response","Steam returned invalid image headers.")
                size=info.get("content_length");mime=str(info.get("content_type","")).split(";",1)[0].lower().strip()
                if mime not in MIMES or (size is not None and (type(size) is not int or not 0<size<=MAX_BYTES)):continue
                self._update(job,row["ordinal"],state="available",url=url,size=size,message="Available. Format and 2:3 dimensions are validated during download.")
                return
            except CatalogError as error:
                if error.code in ("http_404","http_410","response_size"):continue
                raise
        self._update(job,row["ordinal"],state="missing",message="No suitable public Library Capsule was found. The placeholder was kept.")

    def _download(self,job,row):
        path=row["cached_path"]
        if not path or not self.covers.available(path):
            path=None
            urls=list(dict.fromkeys([row["url"],*json.loads(row["candidates"] or "[]")]))
            failure=None
            for url in urls:
                safe_url(url,{"shared.fastly.steamstatic.com"})
                if not re.fullmatch(r"https://shared\.fastly\.steamstatic\.com/store_item_assets/steam/apps/"+re.escape(row["appid"])+r"/(?:[a-fA-F0-9]{16,64}/)?library_(?:600x900|capsule)(?:_2x)?(?:_english)?\.(?:jpg|png|webp)(?:\?t=[0-9]{1,20})?",url):raise ValidationError("The saved artwork URL is invalid. Retry the availability check.")
                try:
                    data,mime=self._request(job,url,image=True)
                    suffix,_=portrait_info(data,mime)
                    if not self._active(job):raise CatalogError("cancelled","Stopped.")
                    path=self.covers.store_catalog(data,suffix,"game")
                    break
                except CatalogError as error:
                    if error.code not in ("http_404","http_410","image_format","response_size"):raise
                    failure=error
                except ValidationError as error:failure=error
            if not path:raise failure or ValidationError("No suitable vertical poster was returned.")
            self._update(job,row["ordinal"],cached_path=path,state="cached",message="Validated poster cached locally.")
        else:
            file=(self.covers.root/path).resolve();data=file.read_bytes()
            if not file.name.startswith("cat-"+hashlib.sha256(data).hexdigest()[:32]+"."):
                raise ValidationError("The cached poster changed. It was not applied; retry or choose a manual cover.")
            portrait_info(data,image_info(data,file.suffix)["mime"])
        if not self._active(job):return
        with self.store._connection(write=True) as c:
            if self._job(c,job)["state"]!="active":return
            if self._current(c,row) is None:
                c.execute("UPDATE steam_artwork_work SET state='skipped',message='The cover or Steam identity changed; user data was preserved.' WHERE job_id=? AND ordinal=?",(job,row["ordinal"]))
                return
            # Only the cover reference changes, never metadata, timestamps or source links.
            current=self.store._get(c,row["item_id"])
            p=posters.record(c,current,{"cover_path":path,"cover_mode":"auto"},self.store.cover_preference())
            c.execute("UPDATE library_items SET cover_path=?,cover_mode=? WHERE id=?",(p["cover_path"],p["cover_mode"],row["item_id"]))
            c.execute("UPDATE steam_artwork_work SET state='done',message='Vertical poster saved locally.' WHERE job_id=? AND ordinal=?",(job,row["ordinal"]))

    def next(self,job,page=0):
        with self._worker():
            with self.store._connection(write=True) as c:
                batch=self._job(c,job);phase=batch["phase"]
                states=("pending",) if phase=="check" else ("available","cached")
                row=c.execute("SELECT * FROM steam_artwork_work WHERE job_id=? AND state IN ("+",".join("?" for _ in states)+") ORDER BY ordinal LIMIT 1",(job,*states)).fetchone() if batch["state"]=="active" and batch["budget"]>0 else None
                if row is None:
                    c.execute("UPDATE steam_artwork_jobs SET state='paused',budget=0 WHERE id=?",(job,))
                else:
                    row=dict(row)
                    c.execute("UPDATE steam_artwork_jobs SET budget=budget-1 WHERE id=?",(job,))
                    c.execute("UPDATE steam_artwork_work SET state=?,stage=? WHERE job_id=? AND ordinal=?",("checking" if phase=="check" else "downloading",phase,job,row["ordinal"]))
            if row is not None:
                try:
                    with self.store._connection() as c:current=self._current(c,row)
                    if current is None:self._update(job,row["ordinal"],state="skipped",message="An existing cover, user choice or changed Steam identity was preserved.")
                    elif phase=="check":self._check(job,row)
                    else:self._download(job,row)
                except CatalogError as error:
                    if error.code=="cancelled":
                        with self.store._connection() as c:cached=c.execute("SELECT cached_path FROM steam_artwork_work WHERE job_id=? AND ordinal=?",(job,row["ordinal"])).fetchone()[0]
                        self._update(job,row["ordinal"],state="cached" if cached else "pending" if phase=="check" else "available",message="Stopped. This game can be continued later.")
                        self.pause(job)
                    elif phase=="download" and error.code in ("image_format","response_size"):
                        self._update(job,row["ordinal"],state="invalid",message=str(error))
                    elif phase=="download" and error.code in ("http_404","http_410"):
                        self._update(job,row["ordinal"],state="missing",message="The poster is no longer available. The placeholder was kept.")
                    else:
                        self._update(job,row["ordinal"],state="error",message=str(error));self.pause(job)
                except ValidationError as error:self._update(job,row["ordinal"],state="invalid",message=str(error))
            with self.store._connection(write=True) as c:
                batch=self._job(c,job)
                if batch["budget"]<=0:c.execute("UPDATE steam_artwork_jobs SET state='paused' WHERE id=?",(job,))
        return self.get(job,page)

    def retry(self,job):
        with self._worker(),self.store._connection(write=True) as c:
            self._job(c,job)
            c.execute("UPDATE steam_artwork_jobs SET state='paused',budget=0 WHERE id=?",(job,))
            c.execute("UPDATE steam_artwork_work SET state=CASE WHEN cached_path IS NOT NULL THEN 'cached' WHEN stage='download' AND url IS NOT NULL THEN 'available' ELSE 'pending' END,message='' WHERE job_id=? AND state IN ('error','invalid')",(job,))
        return self.get(job)
