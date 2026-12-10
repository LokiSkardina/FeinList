"""Versioned library transfer. No credentials, remote requests or implicit merges."""

import hashlib
import json
import os
import re
import stat
import threading
import time
import zipfile
from collections import OrderedDict
from datetime import datetime
from pathlib import Path
from uuid import uuid4

from .covers import MAX_BYTES, image_info
from .storage import CATEGORIES, EDITABLE_FIELDS, STATUSES, ValidationError, clean_fields, normalize_title, now, serialize
from .importers import KinopoiskCSV
from . import history, game_sources, collection_data, collection_importers, collection_review, posters
from .sources import CATALOGS
from .catalogs import source_url
from .catalog_http import CatalogError

FORMAT = "feinlist-library"
VERSION = 5
MAX_ITEMS = 20_000
MAX_JSON = 64 * 1024 * 1024
MAX_ARCHIVE = 512 * 1024 * 1024
MAX_UNPACKED = 1024 * 1024 * 1024
LOCKED_FIELDS = {"title","original_title","description","genres","release_year","source","cover"}
IMAGE_NAME = re.compile(r"covers/([a-f0-9]{64})\.(png|jpg|webp)\Z")


def fingerprint(rows):
    return hashlib.sha256(json.dumps(rows,ensure_ascii=False,sort_keys=True).encode()).hexdigest()


def timestamp(value):
    if not isinstance(value,str) or len(value)>64: raise ValidationError("The file contains an invalid date.")
    try: datetime.fromisoformat(value.replace("Z","+00:00"))
    except ValueError: raise ValidationError("The file contains an invalid date.") from None
    return value


def read_json(data):
    try:
        def unique(pairs):
            result={}
            for key,value in pairs:
                if key in result: raise ValueError()
                result[key]=value
            return result
        def invalid(_): raise ValueError()
        return json.loads(data.decode("utf-8-sig"),object_pairs_hook=unique,parse_constant=invalid)
    except (ValueError,UnicodeError,RecursionError):
        raise ValidationError("The JSON is damaged or unsupported. The library was not changed.") from None


class TransferService:
    def __init__(self,store,covers,root):
        self.store,self.covers,self.root=store,covers,Path(root).resolve()
        self._lock=threading.RLock()
        self._sessions=OrderedDict()
        self.importers={"csv":KinopoiskCSV()}

    @staticmethod
    def _origins(connection):
        if not connection.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='transfer_origins'").fetchone():return {}
        return {row["origin"]:row["item_id"] for row in connection.execute("SELECT origin,item_id FROM transfer_origins")}

    @staticmethod
    def _attributions(items):
        notices={};seen_records={};seen_urls={}
        for item in items:
            for record in [item,*item.get("source_history",[])]:
                provider=record.get("source_provider");source=CATALOGS.get(provider)
                if not source or not source.license_name.startswith("CC BY-SA"):continue
                notice=notices.setdefault(provider,dict(provider=provider,name=source.name,license=source.license_name,
                    license_url=source.license_url,notice=source.attribution,records=[],sources=[]))
                if item["export_id"] not in seen_records.setdefault(provider,set()):
                    seen_records[provider].add(item["export_id"]);notice["records"].append(item["export_id"])
                try:url=source_url(provider,record.get("source_id"))
                except (CatalogError,TypeError,ValueError):url=source.homepage
                if url not in seen_urls.setdefault(provider,set()):seen_urls[provider].add(url);notice["sources"].append(url)
        return list(notices.values())

    def snapshot(self,include_images=True):
        with self.store._connection(write=True) as connection:
            rows=[serialize(row) for row in connection.execute("SELECT * FROM library_items ORDER BY id")]
            if len(rows)>MAX_ITEMS:raise ValidationError("A transfer file supports up to 20,000 works.")
            # Allocate persistent per-record transfer IDs, independent of filenames,
            # local numeric IDs and legacy day-only creation timestamps.
            connection.execute("CREATE TABLE IF NOT EXISTS transfer_origins (origin TEXT PRIMARY KEY, item_id INTEGER NOT NULL REFERENCES library_items(id) ON DELETE CASCADE)")
            origins={item_id:origin for origin,item_id in self._origins(connection).items()}
            for row in rows:
                if row["id"] not in origins:
                    origin=uuid4().hex+uuid4().hex
                    connection.execute("INSERT INTO transfer_origins VALUES (?,?)",(origin,row["id"]))
                    origins[row["id"]]=origin
            locked={}
            for row in connection.execute("SELECT item_id,field FROM manual_edits ORDER BY field"):
                locked.setdefault(row["item_id"],[]).append(row["field"])
            poster_states=posters.states(connection,[r["id"] for r in rows])
            source_history=history.portable(connection)
            collections=collection_data.read(connection)
            identities={}
            for source in game_sources.read(connection):
                identities.setdefault(source["item_id"],[]).append({"provider":source["provider"],"source_id":source["source_id"]})
        items,images,missing,total_image_bytes=[],{},set(),0
        for row in rows:
            item={key:row[key] for key in EDITABLE_FIELDS-{"cover_path"}}
            item.update(export_id=origins[row["id"]],created_at=row["created_at"],updated_at=row["updated_at"],manual_edits=locked.get(row["id"],[]),cover_file=None,cover_asset=None)
            item["source_history"]=source_history.get(row["id"],[])
            item["game_sources"]=identities.get(row["id"],[])
            if row["id"] in collections:
                item["collection"] = collection_data.clean(collections[row["id"]], row["category"], legacy_transfer=True)
            if len(item["source_history"])>100:raise ValidationError("A work has too many source history entries for one transfer file.")
            if row["cover_path"] and row["cover_mode"]!="none":
                path=(self.root/row["cover_path"]).resolve()
                assets=(self.root/"web/assets").resolve()
                if path.parent==assets and path.is_file() and path.suffix==".svg":
                    item["cover_asset"]=path.name
                elif not include_images:
                    # JSON carries metadata only. Never read, hash or decode a
                    # local cover just to export records without image files.
                    pass
                elif (path.is_relative_to(self.covers.directory.resolve()) or path.is_relative_to(self.covers.posters.resolve())) and path.is_file() and path.stat().st_size<=MAX_BYTES:
                    data=path.read_bytes()
                    try: info=image_info(data,path.suffix)
                    except ValidationError:missing.add(path)
                    else:
                        suffix="jpg" if info["kind"]=="jpeg" else info["kind"]
                        name=f"covers/{hashlib.sha256(data).hexdigest()}.{suffix}"
                        item["cover_file"]=name
                        if include_images and name not in images:
                            total_image_bytes+=len(data)
                            if total_image_bytes>MAX_ARCHIVE:raise ValidationError("The backup exceeds the 512 MB limit.")
                            images[name]=data
                else:missing.add(path)
            state=poster_states[row["id"]]
            item.update(posters={},active_cover_type=state["kind"],cover_choice_explicit=state["explicit"])
            for kind,value in state["paths"].items():
                path=(self.root/value).resolve();record={"path":None,"file":None,"asset":None}
                if path.is_relative_to(self.covers.directory.parent.resolve()):
                    record["path"]=path.relative_to(self.covers.directory.parent.resolve()).as_posix()
                    if include_images and self.covers.available(value):
                        data=path.read_bytes()
                        try:info=image_info(data,path.suffix)
                        except ValidationError:missing.add(path)
                        else:
                            suffix="jpg" if info["kind"]=="jpeg" else info["kind"]
                            name=f"covers/{hashlib.sha256(data).hexdigest()}.{suffix}";record["file"]=name
                            if name not in images:
                                total_image_bytes+=len(data)
                                if total_image_bytes>MAX_ARCHIVE:raise ValidationError("The backup exceeds the 512 MB limit.")
                                images[name]=data
                    elif include_images:missing.add(path)
                elif path.parent==(self.root/"web/assets").resolve() and path.suffix==".svg":
                    record["asset"]=path.name
                    if include_images and not path.is_file():missing.add(path)
                elif include_images:missing.add(path)
                item["posters"][kind]=record
            items.append(item)
        manifest={"format":FORMAT,"version":VERSION,"created_at":now(),"categories":list(CATEGORIES),"items":items}
        attributions=self._attributions(items)
        if attributions:manifest["attributions"]=attributions
        return manifest,images,len(missing)

    def export(self,destination,kind):
        if kind not in ("json","zip"):raise ValidationError("Choose JSON or ZIP.")
        destination=Path(destination)
        if destination.suffix.lower()!="."+kind:raise ValidationError("The file extension does not match the selected format.")
        if destination.exists():raise ValidationError("This file already exists. Choose a new name; the existing backup was not replaced.")
        manifest,images,missing=self.snapshot(include_images=kind=="zip")
        return self.write_snapshot(destination,kind,manifest,images,missing)

    @staticmethod
    def write_snapshot(destination,kind,manifest,images,missing=0):
        """Publish an already captured snapshot in the existing transfer format."""
        destination=Path(destination)
        if destination.exists():raise ValidationError("This file already exists. Choose a new name; the existing backup was not replaced.")
        data=json.dumps(manifest,ensure_ascii=False,indent=2).encode("utf-8")
        if len(data)>MAX_JSON:raise ValidationError("The library file exceeds the size limit.")
        if sum(map(len,images.values()))+len(data)>MAX_ARCHIVE:raise ValidationError("The backup exceeds the 512 MB limit.")
        temporary=destination.with_name("."+destination.name+"-"+uuid4().hex+".tmp")
        try:
            with temporary.open("xb") as stream:
                if kind=="zip":
                    with zipfile.ZipFile(stream,"w",compression=zipfile.ZIP_STORED) as archive:
                        archive.writestr("library.json",data)
                        for name,image in images.items():archive.writestr(name,image)
                else:stream.write(data)
                stream.flush();os.fsync(stream.fileno())
            # Windows rename is atomic and refuses to replace an existing target.
            # It needs no hard-link privileges and cannot overwrite an older backup.
            if os.name=="nt":os.rename(temporary,destination)
            else:os.link(temporary,destination)
        finally:temporary.unlink(missing_ok=True)
        return {"filename":destination.name,"records":len(manifest["items"]),"images":len(images) if kind=="zip" else 0,"missing_images":missing,"format":kind}

    def _manifest(self,data):
        manifest=read_json(data)
        if not isinstance(manifest,dict) or manifest.get("format")!=FORMAT or set(manifest)-{"format","version","created_at","categories","items","attributions"}:
            raise ValidationError("This is not a FeinList library export.")
        if type(manifest.get("version")) is not int or manifest["version"] not in (1,2,3,4,VERSION):
            raise ValidationError("This export format version is not supported.")
        timestamp(manifest.get("created_at"))
        if manifest.get("categories")!=list(CATEGORIES):raise ValidationError("The export contains unsupported categories.")
        raw=manifest.get("items")
        if not isinstance(raw,list) or len(raw)>MAX_ITEMS:raise ValidationError("Invalid number of works in the file.")
        rows=[]
        for item in raw:
            allowed=(EDITABLE_FIELDS-{"cover_path"})|{"export_id","created_at","updated_at","manual_edits","cover_file","cover_asset","source_history","game_sources","collection","posters","active_cover_type","cover_choice_explicit"}
            if not isinstance(item,dict) or set(item)-allowed or not re.fullmatch(r"[a-f0-9]{64}",str(item.get("export_id",""))):
                raise ValidationError("An exported work contains unknown or invalid fields.")
            fields=clean_fields({key:value for key,value in item.items() if key in EDITABLE_FIELDS})
            # Credentials and arbitrary file paths never come from a manifest.
            fields["cover_path"]=None
            file=item.get("cover_file");asset=item.get("cover_asset")
            if file is not None and (not isinstance(file,str) or not IMAGE_NAME.fullmatch(file)):raise ValidationError("The file contains an invalid cover path.")
            if asset is not None and (not isinstance(asset,str) or not re.fullmatch(r"[a-z0-9-]+\.svg",asset)):raise ValidationError("The file references an invalid bundled asset.")
            if fields["cover_mode"]=="none" and (file or asset):raise ValidationError("A work with no cover cannot reference an image file.")
            locks=item.get("manual_edits",[])
            if not isinstance(locks,list) or any(not isinstance(field,str) or field not in LOCKED_FIELDS for field in locks):raise ValidationError("Invalid manual edit markers.")
            previous=item.get("source_history",[])
            if not isinstance(previous,list) or len(previous)>100:raise ValidationError("Invalid source history.")
            validated=[]
            for old in previous:
                if not isinstance(old,dict) or set(old)-set(history.HISTORY_FIELDS):raise ValidationError("Invalid source history fields.")
                normalized=clean_fields(old)
                validated.append({key:normalized[key] for key in history.HISTORY_FIELDS})
            sources=item.get("game_sources",[])
            if not isinstance(sources,list) or len(sources)>32 or (sources and fields["category"]!="game"):raise ValidationError("Invalid game source links.")
            for source in sources:
                if not isinstance(source,dict) or set(source)!={"provider","source_id"}:raise ValidationError("Invalid game source link.")
                game_sources.identity(source["provider"],source["source_id"])
            variants=item.get("posters")
            if variants is not None:
                if not isinstance(variants,dict) or set(variants)-set(posters.KINDS):raise ValidationError("Invalid poster variants.")
                for kind,record in variants.items():
                    if not isinstance(record,dict) or set(record)!={"path","file","asset"}:raise ValidationError("Invalid poster reference.")
                    ref=record["path"]
                    if ref is not None:
                        from pathlib import PurePosixPath
                        relative=PurePosixPath(ref) if isinstance(ref,str) else None
                        if not relative or relative.is_absolute() or "\\" in ref or ":" in ref or any(p.startswith(".") for p in relative.parts) or relative.parts[0] not in ("covers","posters") or relative.suffix.lower() not in (".png",".jpg",".jpeg",".webp"):
                            raise ValidationError("Unsafe poster reference.")
                        if relative.parts[0]=="posters" and (len(relative.parts)!=4 or relative.parts[1]!=kind or relative.parts[2] not in ("screen","games")):raise ValidationError("Invalid poster folder.")
                    if record["file"] is not None and (not isinstance(record["file"],str) or not IMAGE_NAME.fullmatch(record["file"])):raise ValidationError("Invalid poster archive file.")
                    if record["asset"] is not None and (not isinstance(record["asset"],str) or not re.fullmatch(r"[a-z0-9-]+\.svg",record["asset"])):raise ValidationError("Invalid poster asset.")
                if item.get("active_cover_type") not in (*posters.KINDS,"none") or type(item.get("cover_choice_explicit")) is not bool:raise ValidationError("Invalid active poster choice.")
            collection = collection_data.clean(item.get("collection"), fields["category"], legacy_transfer=True)
            rows.append({"posters":variants,"active_cover_type":item.get("active_cover_type"),"cover_choice_explicit":item.get("cover_choice_explicit"),"fields":fields,"origin":item["export_id"],"created_at":timestamp(item.get("created_at")),"updated_at":timestamp(item.get("updated_at")),"manual_edits":locks,"source_history":validated,"game_sources":sources,"collection":collection,"cover_file":file,"cover_asset":asset,"include":True})
        if "attributions" in manifest:
            expected=self._attributions(raw);actual=manifest["attributions"]
            # Credit wording can change between releases without invalidating a
            # backup. License, record identities and source links must still match.
            valid=isinstance(actual,list) and len(actual)==len(expected)
            if valid:
                for notice,reference in zip(actual,expected):
                    if not isinstance(notice,dict) or any(not isinstance(notice.get(k),str) or not 0<len(notice[k])<=5000 for k in ("name","notice")):
                        valid=False;break
                    if {**notice,"name":reference["name"],"notice":reference["notice"]}!=reference:valid=False;break
            if not valid:raise ValidationError("The source attribution does not match the exported records. No records were imported.")
        return rows

    def prepare(self,path,kind):
        """Path must have been selected by the native picker, never by JavaScript."""
        path=Path(path)
        if kind not in ("json","zip","screen_csv","game_csv","text",*self.importers):raise ValidationError("This import format is not supported.")
        if not path.is_file() or path.stat().st_size>(MAX_JSON if kind=="json" else MAX_ARCHIVE):raise ValidationError("The file is unavailable or exceeds the size limit.")
        images={};info={}
        if kind in ("screen_csv","game_csv"):
            data=path.read_bytes()
            if len(data)>MAX_JSON:raise ValidationError("The library file exceeds the size limit.")
            # Keep the established Kinopoisk adapter, including anime/genres
            # and stable row identities, behind the single Screen file action.
            if kind=="screen_csv":
                try:headers,_,_=collection_importers.table(data,MAX_ITEMS)
                except ValidationError:headers=[]
                if self.importers["csv"].required.issubset(headers):
                    preview=self.prepare(path,"csv")
                    preview["info"]["profile"]="Kinopoisk"
                    return preview
            with self._lock:
                token=uuid4().hex;self._sessions.clear()
                self._sessions[token]={"data":data,"scope":"game" if kind=="game_csv" else "screen","filename":path.name,"time":time.monotonic(),"mapping_stage":True}
                try:inspection=collection_importers.inspect(data,MAX_ITEMS,self._sessions[token]["scope"])
                except ValidationError as error:
                    inspection={"stage":"mapping","columns":[],"sample":[],"mapping":{},"status_values":[],"options":{"encoding":"auto","delimiter":"auto"},"info":{"scope":self._sessions[token]["scope"]},"error":str(error)}
                if inspection.get("info",{}).get("recognized"):
                    try:return self.configure_columns(token,inspection["config"])
                    except ValidationError as error:inspection["error"]=str(error)
                return {"token":token,"filename":path.name,**inspection}
        if kind=="text":
            data=path.read_bytes()
            if len(data)>4*1024*1024:raise ValidationError("The title list is too large.")
            try:text=data.decode("utf-16" if data[:2] in (b"\xff\xfe",b"\xfe\xff") else "utf-8-sig")
            except UnicodeError:raise ValidationError("Text title files must use UTF-8 or UTF-16.") from None
            return self.prepare_titles(text,path.name)
        if kind=="json":
            with path.open("rb") as stream:rows=self._manifest(stream.read(MAX_JSON+1))
        elif kind in self.importers:
            with path.open("rb") as stream:data=stream.read(MAX_JSON+1)
            if len(data)>MAX_JSON:raise ValidationError("The library file exceeds the size limit.")
            rows,info=self.importers[kind].parse(data,MAX_ITEMS)
        else:
            try:
                with zipfile.ZipFile(path) as archive:
                    members=archive.infolist();names=[i.filename for i in members]
                    if len(members)>3*MAX_ITEMS+1 or len(set(names))!=len(names) or "library.json" not in names:
                        raise ValidationError("The ZIP has an unsupported structure or duplicate files.")
                    if sum(i.file_size for i in members)>MAX_UNPACKED:raise ValidationError("The uncompressed archive exceeds the size limit.")
                    for member in members:
                        if member.flag_bits&1 or stat.S_ISLNK(member.external_attr>>16) or (member.filename!="library.json" and not IMAGE_NAME.fullmatch(member.filename)):
                            raise ValidationError("The ZIP contains invalid paths, links or encrypted files.")
                        if member.file_size>(MAX_JSON if member.filename=="library.json" else MAX_BYTES):raise ValidationError("A ZIP member exceeds the size limit.")
                    rows=self._manifest(archive.read("library.json"))
                    expected={row["cover_file"] for row in rows if row["cover_file"]}
                    expected.update(record["file"] for row in rows for record in (row.get("posters") or {}).values() if record["file"])
                    if set(names)-{"library.json"}!=expected:raise ValidationError("The ZIP cover list does not match the library.")
                    for name in expected:
                        data=archive.read(name)
                        if hashlib.sha256(data).hexdigest()!=IMAGE_NAME.fullmatch(name)[1]:raise ValidationError("A ZIP cover checksum does not match.")
                        image_info(data,Path(name).suffix)
                        images[name]=data
            except (zipfile.BadZipFile,RuntimeError,NotImplementedError,EOFError):
                raise ValidationError("The ZIP is damaged or unsupported. The library was not changed.") from None
        with self._lock:
            token=uuid4().hex
            for row in rows:row["file_status"]=row["fields"]["status"]
            self._sessions.clear()
            self._sessions[token]={"rows":rows,"images":images,"filename":path.name,"kind":kind,"info":info,"common_status":None if kind=="csv" else "keep","revision":0,"time":time.monotonic()}
            return self.review(token)

    def inspect_columns(self,token,options=None,status_column=None):
        with self._lock:
            session=self._session(token)
            if "data" not in session:raise ValidationError("Choose a CSV file again.")
            options=options or session.get("config")
            result={"token":token,"filename":session["filename"],**collection_importers.inspect(session["data"],MAX_ITEMS,session["scope"],options)}
            if session.get("config"):
                result["mapping"]=session["config"]["mapping"]
                result["config"]=session["config"]
            if status_column is not None:result["status_values"]=collection_importers.status_values(session["data"],MAX_ITEMS,options,status_column)
            return result

    def configure_columns(self,token,config):
        with self._lock:
            session=self._session(token)
            if "data" not in session:raise ValidationError("Choose a CSV file again.")
            if session.get("config")==config and "rows" in session:return self.review(token)
            rows,info=collection_importers.parse(session["data"],MAX_ITEMS,session["scope"],config)
            info.update(profile=collection_importers.inspect(session["data"],MAX_ITEMS,session["scope"],config)["info"]["profile"])
            preview=self._collection_session(rows,session["filename"],"mapped_csv",info,token)
            self._sessions[token].update(data=session["data"],scope=session["scope"],config=config)
            preview["can_map"]=True
            return preview

    def prepare_titles(self,text,filename="Pasted game titles"):
        with self._lock:return self._collection_session(collection_importers.titles(text,MAX_ITEMS),filename,"titles",{})

    def _collection_session(self,rows,filename,kind,info,token=None):
        token=token or uuid4().hex
        for row in rows:row["file_status"]=row["fields"]["status"]
        self._sessions.clear()
        self._sessions[token]={"rows":rows,"images":{},"filename":filename,"kind":kind,"info":info,"common_status":"keep" if kind=="mapped_csv" else None,"revision":0,"time":time.monotonic(),"collection_mode":True}
        return self.review(token)

    @staticmethod
    def _fingerprint(existing,identities,collections):
        return fingerprint([existing,sorted((provider,key,sorted(ids)) for (provider,key),ids in identities.items()),collections])

    def _session(self,token):
        session=self._sessions.get(token) if isinstance(token,str) else None
        if session is None or time.monotonic()-session["time"]>1800:raise ValidationError("The preview has expired. Select the file again.")
        return session

    @staticmethod
    def _classify(session,existing,origins,identities=()):
        sources={(row["source_provider"],row["source_id"]) for row in existing if row["source_provider"] and row["source_id"]}
        sources.update(identities)
        aliases={}
        for row in existing:
            for name in {normalize_title(row["title"]),normalize_title(row["original_title"])}-{""}:
                aliases.setdefault((row["category"],name),[]).append(row["release_year"])
        seen=set(origins)
        counts={"new":0,"duplicates":0,"probable":0,"review":0,"selected":0}
        categories={category:0 for category in CATEGORIES}
        for row in session["rows"]:
            item=row["fields"];source=(item["source_provider"],item["source_id"])
            names={normalize_title(item["title"]),normalize_title(item["original_title"])}-{""}
            additional={(value["provider"],value["source_id"]) for value in row.get("game_sources",[])}
            exact=row["origin"] in seen or (all(source) and source in sources) or bool(additional & sources)
            possible=any(year is None or item["release_year"] is None or year==item["release_year"] for name in names for year in aliases.get((item["category"],name),[]))
            unresolved=item["category"] not in CATEGORIES
            row["state"]="duplicate" if exact else "unresolved" if unresolved else "review" if possible else "new"
            counts["duplicates" if exact else "review" if possible or unresolved else "new"]+=1
            if possible and not exact and not unresolved:counts["probable"]+=1
            categories[item["category"] or "unassigned"]=categories.get(item["category"] or "unassigned",0)+1
            if not row.get("decided"):row["include"]=not (exact or possible or unresolved)
            if exact or unresolved:row["include"]=False
            if row["include"]:counts["selected"]+=1
            # Excluded rows must not reserve identities or aliases for later
            # rows. Existing SQLite identities above remain authoritative.
            if row["include"]:
                seen.add(row["origin"])
                if all(source):sources.add(source)
                sources.update(additional)
                for name in names:aliases.setdefault((item["category"],name),[]).append(item["release_year"])
        session["counts"],session["categories"]=counts,categories

    def review(self,token,page=0,changes=None):
        with self._lock:
            session=self._session(token)
            if session.get("mapping_stage"):raise ValidationError("Map the CSV columns before reviewing works.")
            if changes is not None:
                if not isinstance(changes,list) or len(changes)>MAX_ITEMS:raise ValidationError("Invalid import changes.")
                validated=[]
                for change in changes:
                    if not isinstance(change,dict) or set(change)-{"index","category","status","include","link_id"} or type(change.get("index")) is not int or not 0<=change["index"]<len(session["rows"]):raise ValidationError("Invalid import row.")
                    row=session["rows"][change["index"]]
                    fields=clean_fields({key:change[key] for key in ("category","status") if key in change},partial=True)
                    combined={**row["fields"],**fields}
                    if combined["status"]=="played" and combined["category"]!="game":raise ValidationError("Played is available only for games. Choose another status first.")
                    if fields.get("category",row["fields"]["category"])!="game" and row.get("game_sources"):raise ValidationError("A linked game must stay in Games when restoring a backup.")
                    if "include" in change and type(change["include"]) is not bool:raise ValidationError("Invalid import row selection.")
                    if "link_id" in change:
                        link=change["link_id"]
                        if not session.get("collection_mode") or link is not None and (type(link) is not int or link not in {m["id"] for m in row.get("matches",[])}):raise ValidationError("Choose an existing match from the preview.")
                    if row.get("collection"):
                        collection_data.clean(row["collection"],combined["category"])
                    validated.append((change,fields))
                for change,fields in validated:
                    row=session["rows"][change["index"]]
                    if row["fields"]["category"] is None and fields.get("category") in CATEGORIES and not row.get("decided"):row["include"]=True
                    row["fields"].update(fields)
                    if "link_id" in change:row.update(link_id=change["link_id"],decision=True,include=True,decided=True)
                    if "include" in change:row.update(include=change["include"],decided=True)
                if any("status" in fields for change,fields in validated):session["common_status"]="mixed"
                session["revision"]+=1
            if type(page) is not int or page<0:raise ValidationError("Invalid preview page.")
            with self.store._connection() as connection:
                existing=[serialize(row) for row in connection.execute("SELECT * FROM library_items ORDER BY id")]
                origins=self._origins(connection)
                collections=collection_data.read(connection)
                identities=collection_data.index(connection,collections)
            if session.get("collection_mode"):collection_review.classify(session,existing,origins,identities,collections)
            else:self._classify(session,existing,origins,identities)
            session["fingerprint"]=self._fingerprint(existing,identities,collections)
            page=min(page,max(0,(len(session["rows"])-1)//50))
            return {"token":token,"revision":session["revision"],"filename":session["filename"],"format":session["kind"],"info":session["info"],"common_status":session["common_status"],"total":len(session["rows"]),"counts":session["counts"],"categories":session["categories"],"page":page,"pages":max(1,(len(session["rows"])+49)//50),"collection_mode":session.get("collection_mode",False),"can_map":"data" in session,"rows":[{"index":index,**row["fields"],"state":row["state"],"include":row["include"],**{key:row[key] for key in ("collection","link_id","link_status","decision","batch_link","matches","match_count","warning") if key in row}} for index,row in enumerate(session["rows"][page*50:page*50+50],page*50)]}

    def commit(self,token,revision,confirmed=False):
        if confirmed is not True:raise ValidationError("Confirm the number of works to add.")
        with self._lock:
            session=self._session(token)
            if type(revision) is not int or revision!=session["revision"]:raise ValidationError("The preview has changed. Review it and confirm again.")
            chosen=[row for row in session["rows"] if row["include"] and row["state"] not in ("duplicate","unresolved")]
            if not chosen:raise ValidationError("No new works are selected.")
            covers={}
            for row in chosen:
                refs=[(kind,record["file"]) for kind,record in (row.get("posters") or {}).items()]
                if row.get("posters") is None:refs=[("custom" if row["fields"]["cover_mode"]=="user" else "official",row["cover_file"])]
                for kind,name in refs:
                    key=(name,kind,row["fields"]["category"])
                    if name in session["images"] and key not in covers:covers[key]=self.covers.store_variant(session["images"][name],Path(name).suffix,kind,row["fields"]["category"])
            with self.store._connection(write=True) as connection:
                existing=[serialize(row) for row in connection.execute("SELECT * FROM library_items ORDER BY id")]
                collections=collection_data.read(connection)
                identities=collection_data.index(connection,collections)
                if self._fingerprint(existing,identities,collections)!=session["fingerprint"]:raise ValidationError("The library has changed. Refresh the preview before importing.")
                connection.execute("CREATE TABLE IF NOT EXISTS transfer_origins (origin TEXT PRIMARY KEY, item_id INTEGER NOT NULL REFERENCES library_items(id) ON DELETE CASCADE)")
                without_images=0;item_ids=[];added=0;linked=0;created={}
                for row_index,row in enumerate(session["rows"]):
                    if not row["include"] or row["state"] in ("duplicate","unresolved"):continue
                    target=row.get("link_id")
                    if row.get("batch_link") is not None:
                        target=created.get(row["batch_link"])
                        if target is None:raise ValidationError("A grouped work is no longer selected. Refresh the preview.")
                    if target is not None:
                        collection_data.attach(connection,target,row.get("collection"),identities)
                        connection.execute("INSERT OR IGNORE INTO transfer_origins VALUES (?,?)",(row["origin"],target))
                        item_ids.append(target);created[row_index]=target;linked+=1
                        continue
                    fields=clean_fields(row["fields"])
                    legacy_kind="custom" if fields["cover_mode"]=="user" else "official"
                    fields["cover_path"]=covers.get((row["cover_file"],legacy_kind,fields["category"]))
                    if row["cover_asset"] and fields["cover_mode"]!="none":
                        asset=(self.root/"web/assets"/row["cover_asset"]).resolve()
                        if asset.parent==(self.root/"web/assets").resolve() and asset.is_file():fields["cover_path"]=asset.relative_to(self.root).as_posix()
                    values=[json.dumps(value,ensure_ascii=False) if key=="genres" else value for key,value in fields.items()]
                    cursor=connection.execute("INSERT INTO library_items ("+",".join(fields)+",created_at,updated_at) VALUES ("+",".join("?" for _ in range(len(fields)+2))+")",[*values,row["created_at"],row["updated_at"]])
                    item_ids.append(cursor.lastrowid);created[row_index]=cursor.lastrowid;added+=1
                    if row.get("posters") is not None:
                        for kind,record in row["posters"].items():
                            value=covers.get((record["file"],kind,fields["category"]))
                            if not value and record["path"]:
                                path=(self.covers.directory.parent/record["path"]).resolve()
                                if not path.is_relative_to(self.covers.directory.parent.resolve()):raise ValidationError("Unsafe poster restore path.")
                                value=path.relative_to(self.root).as_posix()
                            if not value and record["asset"]:
                                asset=(self.root/"web/assets"/record["asset"]).resolve()
                                if asset.parent==(self.root/"web/assets").resolve() and asset.is_file():value=asset.relative_to(self.root).as_posix()
                            if value:connection.execute('INSERT INTO item_posters VALUES (?,?,?)',(cursor.lastrowid,kind,value))
                        connection.execute('INSERT INTO poster_choices VALUES (?,?,?)',(cursor.lastrowid,row["active_cover_type"],int(row["cover_choice_explicit"])))
                        cover=posters.project(connection,cursor.lastrowid,row["active_cover_type"] if row["active_cover_type"] in ('official','generated') else 'official')
                    else:cover=posters.record(connection,{**fields,"id":cursor.lastrowid},{"cover_path":fields["cover_path"],"cover_mode":fields["cover_mode"]})
                    connection.execute('UPDATE library_items SET cover_path=?,cover_mode=? WHERE id=?',(cover['cover_path'],cover['cover_mode'],cursor.lastrowid))
                    if cover['cover_mode']!='none' and not any(self.covers.available(value) for value in posters.state(connection,cursor.lastrowid)['paths'].values()):without_images+=1
                    connection.execute("INSERT INTO transfer_origins VALUES (?,?)",(row["origin"],cursor.lastrowid))
                    connection.executemany("INSERT INTO manual_edits VALUES (?,?)",[(cursor.lastrowid,field) for field in set(row["manual_edits"])])
                    for original in row.get("source_history",[]):history.record(connection,cursor.lastrowid,original)
                    if session["kind"] in ("csv","mapped_csv"):history.record(connection,cursor.lastrowid,fields)
                    for source in row.get("game_sources",[]):game_sources.attach(connection,cursor.lastrowid,source["provider"],source["source_id"])
                    collection_data.attach(connection,cursor.lastrowid,row.get("collection"),identities)
            result={"added":added,"linked":linked,"skipped":len(session["rows"])-len(chosen),"without_images":without_images,"item_ids":list(dict.fromkeys(item_ids))}
            del self._sessions[token]
            return result

    def bulk(self,token,field,value,selected_only=False,page=0):
        if field=="link_titles":
            with self._lock:
                session=self._session(token)
                if not session.get("collection_mode"):raise ValidationError("This import does not support linking.")
                self.review(token,page)
                changes=[{"index":i,"link_id":r["matches"][0]["id"]} for i,r in enumerate(session["rows"]) if r["state"]=="review" and r.get("match_count")==1]
                return self.review(token,page,changes)
        if field not in ("category","status") or type(selected_only) is not bool:raise ValidationError("Invalid bulk change.")
        restore=field=="status" and value=="keep"
        if not restore:clean_fields({field:value},partial=True)
        with self._lock:
            session=self._session(token)
            if restore and session["kind"]=="csv":raise ValidationError("CSV files do not contain original statuses.")
            changes=[{"index":index,field:row["file_status"] if restore else value} for index,row in enumerate(session["rows"]) if row["state"]!="duplicate" and (not selected_only or row["include"])]
            result=self.review(token,page,changes)
            if field=="status":
                session["common_status"]=value
                result["common_status"]=value
            return result

    def discard(self,token):
        with self._lock:self._sessions.pop(token,None)
        return True
