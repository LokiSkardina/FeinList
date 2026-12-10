"""Explicit, resumable catalog matching. No network work on startup."""
from . import posters
import json
import os
import re
import threading
from contextlib import contextmanager
from uuid import uuid4

from .catalog_http import CatalogError, pauses_search
from .catalogs import source_url
from .storage import ValidationError, normalize_title, record_id, serialize, clean_fields, now
from .transfer import fingerprint
from . import history, game_sources, collection_data
from .enrichment import EnrichmentMixin
from .metadata_identity import compatible
from .metadata_diagnostics import unexpected_failure
from .sources import CATALOGS, NAMES, catalog_sources

STATES=("pending","running","ready","review","not_found","error","applied","skipped",
        "enriched","filled","missing","not_supplied","unavailable","not_configured","rate_limited","download_error")
FIELDS={"title","description","genres","release_year","original_title","source","cover"}


class MatchingService(EnrichmentMixin):
    def __init__(self,store,catalog,covers):
        self.store,self.catalog,self.covers=store,catalog,covers
        self._lock=threading.Lock()

    @contextmanager
    def _network(self):
        """One request sequence per database, including multiple app windows."""
        if not self._lock.acquire(blocking=False):raise ValidationError("A metadata request is already running.")
        try:
            with (self.store.path.parent/".matching.lock").open("a+b") as stream:
                stream.seek(0,2)
                if not stream.tell():stream.write(b"0");stream.flush()
                stream.seek(0)
                try:
                    if os.name=="nt":
                        import msvcrt
                        msvcrt.locking(stream.fileno(),msvcrt.LK_NBLCK,1)
                    else:
                        import fcntl
                        fcntl.flock(stream.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
                except OSError:raise ValidationError("Another window is processing metadata. Wait for its request to finish.") from None
                try:yield
                finally:
                    stream.seek(0)
                    if os.name=="nt":msvcrt.locking(stream.fileno(),msvcrt.LK_UNLCK,1)
                    else:fcntl.flock(stream.fileno(),fcntl.LOCK_UN)
        finally:self._lock.release()

    @staticmethod
    def _exists(connection):
        return bool(connection.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='matching_jobs'").fetchone())

    @staticmethod
    def _schema(connection):
        connection.execute("CREATE TABLE IF NOT EXISTS matching_jobs(id TEXT PRIMARY KEY,provider TEXT NOT NULL,state TEXT NOT NULL,budget INTEGER NOT NULL DEFAULT 0,created_at TEXT NOT NULL)")
        connection.execute("""CREATE TABLE IF NOT EXISTS matching_work(
            job_id TEXT NOT NULL REFERENCES matching_jobs(id) ON DELETE CASCADE,
            ordinal INTEGER NOT NULL,item_id INTEGER NOT NULL,state TEXT NOT NULL DEFAULT 'pending',
            snapshot TEXT NOT NULL,candidates TEXT NOT NULL DEFAULT '[]',message TEXT NOT NULL DEFAULT '',
            query TEXT,PRIMARY KEY(job_id,ordinal))""")
        connection.execute("""CREATE TABLE IF NOT EXISTS matching_requests(
            job_id TEXT NOT NULL REFERENCES matching_jobs(id) ON DELETE CASCADE,
            ordinal INTEGER NOT NULL,request_key TEXT NOT NULL,payload TEXT NOT NULL,
            PRIMARY KEY(job_id,ordinal,request_key))""")
        history.ensure(connection)
        connection.execute("CREATE INDEX IF NOT EXISTS matching_queue ON matching_work(job_id,state,ordinal)")

    @staticmethod
    def _id(value):
        if not isinstance(value,str) or not re.fullmatch("[a-f0-9]{32}",value):raise ValidationError("Invalid matching batch.")
        return value

    def _job(self,connection,job):
        self._id(job)
        if not self._exists(connection):raise ValidationError("Matching batch not found.")
        row=connection.execute("SELECT * FROM matching_jobs WHERE id=?",(job,)).fetchone()
        if not row:raise ValidationError("Matching batch not found.")
        return dict(row)

    def _entry(self,connection,job,ordinal):
        self._job(connection,job)
        if type(ordinal) is not int or ordinal<0:raise ValidationError("Invalid matching row.")
        row=connection.execute("SELECT * FROM matching_work WHERE job_id=? AND ordinal=?",(job,ordinal)).fetchone()
        if not row:raise ValidationError("Matching row not found.")
        result=dict(row)
        for key in ("snapshot","candidates"):result[key]=json.loads(result[key])
        return result

    @staticmethod
    def _public(item):
        return {key:value for key,value in item.items() if not key.startswith("_")}

    def create(self,ids,provider="auto",confirmed=False,purpose="metadata"):
        if confirmed is not True:raise ValidationError("Confirm which works to include in the matching batch.")
        if not isinstance(ids,list) or not 1<=len(ids)<=20000:raise ValidationError("Select between 1 and 20,000 works.")
        ids=list(dict.fromkeys(record_id(value) for value in ids))
        if provider!="auto" and provider not in CATALOGS:raise ValidationError("Choose a supported catalog.")
        if purpose not in ("metadata","cover"):raise ValidationError("Choose metadata or cover search.")
        job=uuid4().hex
        with self.store._connection(write=True) as connection:
            items=[self.store._get(connection,item_id) for item_id in ids]
            self._schema(connection)
            connection.execute("INSERT INTO matching_jobs VALUES (?,?,'paused',0,?)",(job,provider,now()))
            connection.executemany("INSERT INTO matching_work(job_id,ordinal,item_id,snapshot) VALUES (?,?,?,?)",
                [(job,i,item["id"],json.dumps({**item,"_purpose":purpose},ensure_ascii=False)) for i,item in enumerate(items)])
        return self.get(job)

    def jobs(self,page=0):
        if type(page) is not int or page<0:raise ValidationError("Invalid batch history page.")
        with self.store._connection() as connection:
            if not self._exists(connection):return {"jobs":[],"jobs_page":0,"jobs_pages":1}
            total=connection.execute("SELECT count(*) FROM matching_jobs").fetchone()[0]
            pages=max(1,(total+19)//20);page=min(page,pages-1)
            rows=[dict(row) for row in connection.execute("SELECT id,provider,state,created_at,(SELECT count(*) FROM matching_work WHERE job_id=matching_jobs.id) AS total,COALESCE((SELECT json_extract(snapshot,'$._purpose') FROM matching_work WHERE job_id=matching_jobs.id ORDER BY ordinal LIMIT 1),'metadata') AS purpose FROM matching_jobs ORDER BY created_at DESC,rowid DESC LIMIT 20 OFFSET ?",(page*20,))]
            for row in rows:
                first=connection.execute("SELECT json_extract(snapshot,'$.title') FROM matching_work WHERE job_id=? ORDER BY ordinal LIMIT 1",(row["id"],)).fetchone()
                row["title"]=first[0] if first else ""
                row["remaining"]=connection.execute("SELECT count(*) FROM matching_work WHERE job_id=? AND state IN ('pending','running')",(row["id"],)).fetchone()[0]
                row["review"]=connection.execute("SELECT count(*) FROM matching_work WHERE job_id=? AND state IN ('review','ready')",(row["id"],)).fetchone()[0]
            return {"jobs":rows,"jobs_page":page,"jobs_pages":pages}

    def get(self,job,page=0,include_ids=False,state=None):
        if type(page) is not int or page<0:raise ValidationError("Invalid matching page.")
        groups={"errors":("error","unavailable","not_configured","rate_limited","download_error"),"review":("review",),"missing":("missing","not_found","not_supplied"),"saved":("enriched","applied"),"pending":("pending","running"),"ready":("ready",)}
        if state is not None and (not isinstance(state,str) or state not in groups):raise ValidationError("Choose a valid result filter.")
        with self.store._connection() as connection:
            result=self._job(connection,job)
            counts={state:0 for state in STATES}
            counts.update({row[0]:row[1] for row in connection.execute("SELECT state,count(*) FROM matching_work WHERE job_id=? GROUP BY state",(job,))})
            total=sum(counts.values());visible_total=sum(counts.get(name,0) for name in groups[state]) if state else total
            pages=max(1,(visible_total+49)//50);page=min(page,pages-1)
            clause=" AND state IN (SELECT value FROM json_each(?))" if state else ""
            params=[job,*([json.dumps(groups[state])] if state else [])]
            selected=list(connection.execute("SELECT * FROM matching_work WHERE job_id=?"+clause+" ORDER BY ordinal LIMIT 50 OFFSET ?",[*params,page*50]))
            rows=[]
            purpose="metadata"
            proposals={row[0]:json.loads(row[1]) for row in connection.execute("SELECT ordinal,payload FROM matching_requests WHERE job_id=? AND request_key='enrichment-proposal' AND ordinal IN (SELECT value FROM json_each(?))",(job,json.dumps([row["ordinal"] for row in selected])))}
            covers={row[0]:row[1] for row in connection.execute("SELECT id,cover_path FROM library_items WHERE id IN (SELECT value FROM json_each(?))",(json.dumps([row["item_id"] for row in selected]),))}
            for row in selected:
                item=dict(row);snapshot=json.loads(item.pop("snapshot"));candidates=json.loads(item.pop("candidates"))
                purpose=snapshot.get("_purpose","metadata")
                item.update(title=snapshot["title"],original_title=snapshot["original_title"],release_year=snapshot["release_year"],category=snapshot["category"],cover_path=covers.get(item["item_id"]),
                            candidates=[{key:candidate.get(key) for key in ("title","release_year","source_provider","source_id","source_url","type_label","score","evidence","warning")} for candidate in candidates])
                if result["provider"]=="enrich":
                    item.update(missing=snapshot.get("_missing",[]),sources=snapshot.get("_sources",[]))
                    proposal=proposals.get(item["ordinal"])
                    item["proposed_fields"]=proposal["fields"] if proposal else []
                    if proposal:item["proposed_values"]={name:proposal["patch"].get("source_url" if name=="source" else name,"Found cover" if name=="cover" else "") for name in proposal["fields"]}
                rows.append(item)
            value={**result,"purpose":purpose,"counts":counts,"total":total,"filtered_total":visible_total,"filter":state,"page":page,"pages":pages,"rows":rows}
            reason=connection.execute("SELECT payload FROM matching_requests WHERE job_id=? AND ordinal=-1 AND request_key='pause-reason'",(job,)).fetchone()
            value["pause_reason"]=json.loads(reason[0]) if reason else None
            automatic=connection.execute("SELECT payload FROM matching_requests WHERE job_id=? AND ordinal=-1 AND request_key='automatic-completion'",(job,)).fetchone()
            value["automatic_state"]=json.loads(automatic[0]) if automatic else None
            if include_ids:value["selection_ids"]=[r[0] for r in connection.execute("SELECT item_id FROM matching_work WHERE job_id=? ORDER BY ordinal",(job,))]
            if result["provider"]=="enrich":
                value.update(self._enrichment_summary(connection,job))
                mode=connection.execute("SELECT snapshot FROM matching_work WHERE job_id=? LIMIT 1",(job,)).fetchone()
                preferences=json.loads(mode[0]) if mode else {}
                ready=connection.execute("SELECT count(*) FROM matching_requests WHERE job_id=? AND request_key='enrichment-proposal'",(job,)).fetchone()[0]
                value.update(review_first=bool(preferences.get("_review_first")),ready_to_apply=ready,autofill=bool(preferences.get("_strict")),fields=preferences.get("_fields"))
            return value

    @staticmethod
    def _automatic_queued(connection,job):
        row=connection.execute("SELECT payload FROM matching_requests WHERE job_id=? AND ordinal=-1 AND request_key='automatic-completion'",(job,)).fetchone()
        return bool(row and json.loads(row[0])=='queued')

    def resume(self,job,limit=25,confirmed=False,*,automatic=False):
        with self._network(),self.store._connection(write=True) as connection:
            batch=self._job(connection,job)
            maximum=20000 if batch["provider"]=="enrich" else 25
            if confirmed is not True or type(limit) is not int or not 1<=limit<=maximum:raise ValidationError(f"Confirm a batch of up to {maximum:,} works.")
            # The OS lock is released on process exit, so interrupted rows can
            # safely resume without stealing a request from another window.
            # Stop can arrive after the worker selected this batch. Check its
            # current ownership in the same transaction as reactivation.
            if not automatic or self._automatic_queued(connection,job):
                connection.execute("UPDATE matching_work SET state='pending' WHERE job_id=? AND state='running'",(job,))
                connection.execute("UPDATE matching_jobs SET state='active',budget=? WHERE id=?",(limit,job))
                connection.execute("DELETE FROM matching_requests WHERE job_id=? AND ordinal=-1 AND request_key='pause-reason'",(job,))
        return self.get(job)

    def pause(self,job,reason=None):
        with self.store._connection(write=True) as connection:
            self._job(connection,job)
            connection.execute("UPDATE matching_jobs SET state='paused',budget=0 WHERE id=?",(job,))
            if reason:connection.execute("INSERT OR REPLACE INTO matching_requests VALUES (?,-1,'pause-reason',?)",(job,json.dumps(reason)))
        return self.get(job)

    def _provider(self,item,selected):
        candidates=catalog_sources(item["category"])
        if selected!="auto":
            if selected not in {source.provider for source in candidates}:raise ValidationError("This catalog does not support the work's category.")
            return selected
        if item["category"]=="game" and self._identifiers(item,"steam"):return "steam"
        keys=self.catalog._keys()
        available=[s.provider for s in candidates if s.configured(keys) and ("search" in s.capabilities or self._identifiers(item,s.provider))]
        if item["source_provider"] in available:return item["source_provider"]
        for provider in available:
            if self._identifiers(item,provider):return provider
        if available:return available[0]
        raise CatalogError("not_configured","No source is configured for this category. Add one in Settings → Sources. Offline editing remains available.")

    def _identifiers(self,item,provider):
        ids={item["source_id"]} if item["source_provider"]==provider and item["source_id"] else set()
        if item["category"]=="game":
            with self.store._connection() as connection:
                if connection.execute("SELECT 1 FROM sqlite_master WHERE name='game_sources' AND type='table'").fetchone():
                    ids.update(row[0] for row in connection.execute("SELECT source_id FROM game_sources WHERE item_id=? AND provider=?",(item["id"],provider)))
        with self.store._connection() as connection:
            ids.update(source["source_id"] for source in collection_data.read(connection,item["id"]).get(item["id"],{}).get("identifiers",[]) if source["provider"]==provider)
        return ids

    @staticmethod
    def _score(item,candidate):
        aliases={normalize_title(item["title"]),normalize_title(item["original_title"])}-{""}
        names={normalize_title(candidate["title"]),normalize_title(candidate.get("original_title",""))}-{""}
        exact=bool(aliases&names)
        same_year=item["release_year"] is not None and item["release_year"]==candidate.get("release_year")
        score=(60 if exact else 0)+(30 if same_year else 0)
        warning="" if same_year else "Year is missing or differs; check this match."
        kind=candidate.get("_kind")
        if item["category"]=="series" and kind not in (None,"series","tv"):
            score-=100;warning="Work type differs; do not select without checking."
        if item["category"]=="movie" and kind not in (None,"movie"):
            score-=100;warning="Work type differs; do not select without checking."
        return score,warning

    def _search(self,item,provider,query=None,job=None,ordinal=None):
        adapter=self.catalog._adapter_provider(provider)
        if provider=="steam" and query:
            raise ValidationError("Steam Store has no title search. Clear the alternative title to retry the saved AppID, or choose RAWG in a new batch.")
        known=self._identifiers(item,provider)
        if len(known)>1 and (not query or provider=="steam"):
            raise ValidationError("Several saved identifiers belong to this source. Review the edition manually; no identifier was guessed.")
        if provider=="steam" and not known:
            raise ValidationError("No Steam AppID is saved for this game. Choose RAWG or link the correct Steam game first.")
        if known and (not query or provider=="steam"):
            source_id=next(iter(known));source_url(provider,source_id)
            choice=self.catalog._request(adapter.details,{**item,"source_provider":provider,"source_id":source_id})
            choice.update(_detailed=True,score=100,evidence="Existing catalog identifier",warning="")
            if provider=="steam":choice["warning"]="Verify English text and edition. Year is this AppID's Steam release; named genres are unavailable. Public JSON may change."
            return [choice]
        queries=[query] if query else [item["original_title"],item["title"]]
        queries=list(dict.fromkeys(" ".join(value.split()) for value in queries if value and value.strip()))[:2]
        choices={};notices=[]
        kinds=CATALOGS[provider].search_types if item["category"] in ("anime","cartoon") and CATALOGS[provider].search_types else (None,)
        requests=[(value,kind) for value in queries for kind in ((None,) if item["category"]!="game" and re.fullmatch(r"tt[0-9]{7,12}",value) else kinds)]
        for value,kind in requests:
            cache_key=[provider,item["category"],value,item["release_year"],kind]
            if provider=="tmdb" and re.fullmatch(r"tt[0-9]{7,12}",value):cache_key.append("find_imdb")
            key=json.dumps(cache_key,ensure_ascii=False)
            with self.store._connection() as connection:
                cached=connection.execute("SELECT payload FROM matching_requests WHERE job_id=? AND ordinal=? AND request_key=?",(job,ordinal,key)).fetchone()
            if cached:rows,notice=json.loads(cached[0])
            else:
                try:
                    if item["category"]!="game":
                        rows,notice=self.catalog._request(lambda:adapter.search(item["category"],value,release_year=item["release_year"],media_type=kind))
                    else:rows,notice=self.catalog._request(adapter.search,item["category"],value)
                except CatalogError as error:
                    if error.code!="query":raise
                    rows,notice=[],str(error)
                with self.store._connection(write=True) as connection:
                    connection.execute("INSERT OR REPLACE INTO matching_requests VALUES (?,?,?,?)",(job,ordinal,key,json.dumps([rows,notice],ensure_ascii=False)))
            if notice:notices.append(notice)
            for candidate in rows:
                score,warning=self._score(item,candidate)
                candidate.update(score=score,warning=warning or notice or "",evidence="Title and year" if score>=90 else "Candidate requires review")
                choices[(candidate["source_provider"],candidate["source_id"])]=candidate
        if not choices and notices:raise CatalogError("query"," ".join(dict.fromkeys(notices)))
        return sorted(choices.values(),key=lambda candidate:-candidate["score"])[:12]

    def next(self,job,*,automatic=False):
        with self.store._connection() as connection:enrich=self._job(connection,job)["provider"]=="enrich"
        if enrich:return self._enrichment_next(job,automatic=automatic)
        with self._network():
            with self.store._connection(write=True) as connection:
                batch=self._job(connection,job)
                row=connection.execute("SELECT ordinal FROM matching_work WHERE job_id=? AND state='pending' ORDER BY ordinal LIMIT 1",(job,)).fetchone()
                if batch["state"]!="active" or batch["budget"]<=0 or row is None:
                    connection.execute("UPDATE matching_jobs SET state='paused',budget=0 WHERE id=?",(job,))
                    ordinal=None
                else:
                    ordinal=row[0]
                    connection.execute("UPDATE matching_work SET state='running' WHERE job_id=? AND ordinal=?",(job,ordinal))
                    connection.execute("UPDATE matching_jobs SET budget=budget-1 WHERE id=?",(job,))
                    entry=self._entry(connection,job,ordinal)
            if ordinal is None:return {"processed":False,"batch":self.get(job)}
            try:
                item=self.store.get_item(entry["item_id"])
                provider=self._provider(item,batch["provider"])
                candidates=self._search(item,provider,entry["query"],job,ordinal)
                state="review" if candidates else "not_found"
                message="Review candidates before applying." if candidates else "No match found. Try another title or catalog; the work was preserved."
                if entry["snapshot"].get("_purpose")=="cover" and len(candidates)==1 and candidates[0].get("_detailed") and not candidates[0].get("_image"):
                    state="not_supplied";message="This work was found, but the source provides no cover. Choose an image from your computer or try another configured catalog."
                pause=False
            except (CatalogError,ValidationError) as error:
                item=entry["snapshot"];candidates=[];state="error";message=str(error)
                if isinstance(error,CatalogError) and error.code=="http_404":state="not_found"
                if isinstance(error,CatalogError) and error.code=="query":state="review"
                if isinstance(error,CatalogError) and error.code=="not_configured":state="not_configured"
                if isinstance(error,CatalogError) and error.code=="rate_limited":state="rate_limited"
                if isinstance(error,CatalogError) and state=="error":state="unavailable"
                pause=isinstance(error,CatalogError) and pauses_search(error)
            except Exception as error:
                # Never store raw transport exceptions (they can include URLs).
                item=entry["snapshot"];candidates=[];state="error";message=unexpected_failure(error);pause=True
            with self.store._connection(write=True) as connection:
                item={**item,"_purpose":entry["snapshot"].get("_purpose","metadata")}
                connection.execute("UPDATE matching_work SET state=?,snapshot=?,candidates=?,message=? WHERE job_id=? AND ordinal=?",
                    (state,json.dumps(item,ensure_ascii=False),json.dumps(candidates,ensure_ascii=False),message,job,ordinal))
                if pause:
                    connection.execute("UPDATE matching_jobs SET state='paused',budget=0 WHERE id=?",(job,))
                    connection.execute("INSERT OR REPLACE INTO matching_requests VALUES (?,-1,'pause-reason',?)",(job,json.dumps(message)))
            return {"processed":True,"ordinal":ordinal,"batch":self.get(job,ordinal//50)}

    def retry(self,job,ordinal,query=None):
        if query is not None and (not isinstance(query,str) or not query.strip() or len(query)>300):raise ValidationError("Enter a search title up to 300 characters.")
        # Recover an interrupted row only while no window is requesting metadata.
        with self._network(),self.store._connection(write=True) as connection:
            entry=self._entry(connection,job,ordinal)
            if entry["state"] in ("applied","enriched","filled"):raise ValidationError("This row cannot be searched again.")
            if self._job(connection,job)["provider"]=="enrich":
                self._enrichment_retry_row(connection,job,entry,query)
            else:connection.execute("UPDATE matching_work SET state='pending',candidates='[]',message='',query=? WHERE job_id=? AND ordinal=?",(query,job,ordinal))
        return self.get(job,ordinal//50)

    def skip(self,job,ordinal):
        with self.store._connection(write=True) as connection:
            entry=self._entry(connection,job,ordinal)
            if entry["state"] in ("running","applied"):raise ValidationError("This row cannot be skipped.")
            connection.execute("UPDATE matching_work SET state='skipped' WHERE job_id=? AND ordinal=?",(job,ordinal))
            connection.execute("DELETE FROM matching_requests WHERE job_id=? AND ordinal=? AND request_key='enrichment-proposal'",(job,ordinal))
        return self.get(job,ordinal//50)

    def retry_errors(self,job):
        with self.store._connection() as connection:enrich=self._job(connection,job)["provider"]=="enrich"
        if enrich:return self.retry_enrichment(job)
        with self.store._connection(write=True) as connection:
            self._job(connection,job)
            connection.execute("UPDATE matching_work SET state='pending',message='' WHERE job_id=? AND state IN ('error','unavailable','not_configured','rate_limited')",(job,))
            connection.execute("UPDATE matching_jobs SET state='paused',budget=0 WHERE id=?",(job,))
        return self.get(job)

    def _current(self,connection,item_id):
        item=self.store._get(connection,item_id)
        locks={row[0] for row in connection.execute("SELECT field FROM manual_edits WHERE item_id=?",(item_id,))}
        identities=[]
        if item["category"]=="game" and connection.execute("SELECT 1 FROM sqlite_master WHERE name='game_sources' AND type='table'").fetchone():
            identities=[tuple(row) for row in connection.execute("SELECT provider,source_id FROM game_sources WHERE item_id=? ORDER BY provider,source_id",(item_id,))]
        for source in collection_data.read(connection,item_id).get(item_id,{}).get("identifiers",[]):identities.append((source["provider"],source["source_id"]))
        return item,locks,fingerprint({"item":item,"locks":sorted(locks),"identities":sorted(set(identities))})

    def _name_conflicts(self,connection,item):
        def ids(record,provider):
            values={record["source_id"]} if record["source_provider"]==provider else set()
            if connection.execute("SELECT 1 FROM sqlite_master WHERE name='game_sources' AND type='table'").fetchone():
                values.update(row[0] for row in connection.execute("SELECT source_id FROM game_sources WHERE item_id=? AND provider=?",(record["id"],provider)))
            return values
        for other in self.store._duplicates(connection,item,item["id"]):
            # Distinct AppIDs identify distinct editions/apps even if named alike.
            own,foreign=(ids(item,"steam"),ids(other,"steam")) if item["category"]=="game" else (set(),set())
            if own and foreign and own.isdisjoint(foreign):continue
            return True
        return False

    def preview(self,job,ordinal,index):
        if type(index) is not int or index<0:raise ValidationError("Choose a candidate.")
        with self._network():
            with self.store._connection() as connection:entry=self._entry(connection,job,ordinal)
            if entry["state"]!="review" or index>=len(entry["candidates"]):raise ValidationError("This candidate is unavailable.")
            candidate=entry["candidates"][index]
            if not candidate.get("_detailed"):
                adapter=self.catalog._adapter_provider(candidate["source_provider"])
                detailed=self.catalog._request(adapter.details,candidate)
                candidate={**candidate,**detailed,"_detailed":True}
                entry["candidates"][index]=candidate
                with self.store._connection(write=True) as connection:
                    connection.execute("UPDATE matching_work SET candidates=? WHERE job_id=? AND ordinal=?",(json.dumps(entry["candidates"],ensure_ascii=False),job,ordinal))
        with self.store._connection() as connection:
            item,locks,revision=self._current(connection,entry["item_id"])
        reason=compatible(item,candidate,entry["snapshot"].get("_aliases",[]))
        if reason:candidate={**candidate,"score":0,"evidence":reason,"warning":reason}
        protected=sorted(locks|({"cover"} if item["cover_mode"] in ("user","none") else set())|{"status","category"})
        return {"current":item,"candidate":self._public(candidate),"revision":revision,"protected":protected,
                "purpose":entry["snapshot"].get("_purpose","metadata"),"cover_available":bool(candidate.get("_image")),
                "title_confirmed":bool(candidate.get("_title_confirmed")),
                "description_confirmed":bool(candidate.get("_description_confirmed")),
                "keep_native_title":candidate.get("_original_language")=="ru",
                "requested_fields":entry["snapshot"].get("_fields"),
                "cover_token":self.catalog._remember(candidate,detailed=True) if candidate.get("_thumbnail") else None,
                "notice":"Catalogs do not always identify title or plot language. Confirm English text explicitly when uncertain. Unverified titles and descriptions are not selected by default. "+
                    ("Unavailable from this source: "+", ".join(name for name,value in (("description",candidate.get("description")),("year",candidate.get("release_year")),("genres",candidate.get("genres")),("poster",candidate.get("_image"))) if not value)+". Empty values will not erase your data.")}

    def apply(self,job,ordinal,index,revision,fields,confirmed=False,replace_title=False,replace_cover=False,origin=None):
        if confirmed is not True:raise ValidationError("Confirm the preview before applying metadata.")
        if not isinstance(fields,list) or any(not isinstance(field,str) or field not in FIELDS for field in fields):raise ValidationError("Choose valid metadata fields.")
        fields=set(fields)
        with self.store._connection() as connection:
            fill_only=self._job(connection,job)["provider"]=="enrich"
            scope=self._entry(connection,job,ordinal)["snapshot"]
            if origin is not None:
                if not isinstance(origin,dict) or set(origin)!={"job","ordinal"}:raise ValidationError("Invalid review origin.")
                parent=self._entry(connection,origin["job"],origin["ordinal"])
                current=self._entry(connection,job,ordinal)
                if self._job(connection,origin["job"])["provider"]!="enrich" or parent["item_id"]!=current["item_id"] or parent["state"] not in ("review","missing","not_supplied"):
                    raise ValidationError("The original review is no longer available. Reopen its current result.")
                fill_only=True
                scope=parent["snapshot"]
            if fill_only:self._check_requested_fields(fields,scope)
        if not fields:raise ValidationError("Select at least one field.")
        preview=self.preview(job,ordinal,index)
        cover_only=preview["purpose"]=="cover"
        if cover_only and fields!={"cover"}:raise ValidationError("Cover search only changes the cover.")
        if replace_cover is True and not cover_only:raise ValidationError("Use Find cover to explicitly replace a protected cover.")
        if preview["revision"]!=revision:raise ValidationError("The work changed. Open its preview again before applying.")
        with self.store._connection() as connection:entry=self._entry(connection,job,ordinal)
        candidate=entry["candidates"][index];item=preview["current"]
        if fill_only:
            # A review confirms the identity, never permission to overwrite.
            fields.intersection_update(self._missing(item,set(preview["protected"])))
            if not fields:raise ValidationError("No unprotected empty fields are available. Your saved information was preserved.")
        patch={}
        for field in fields&{"description","genres","release_year","original_title"}:
            if field not in preview["protected"] and candidate.get(field):
                patch[field]=candidate.get(field,"")
        if "title" in fields:
            if "title" in preview["protected"] and replace_title is not True:raise ValidationError("Explicitly confirm replacement of your saved title.")
            patch["title"]=candidate["title"]
        if "source" in fields:
            patch.update({field:candidate[field] for field in ("source_provider","source_id","source_url")})
        warning=None
        if "cover" in fields and ("cover" not in preview["protected"] or replace_cover is True):
            with self._network():
                path,warning=self.catalog._download(candidate)
            if path:patch.update(cover_path=path,cover_mode="user" if cover_only else "auto")
        patch=clean_fields(patch,partial=True)
        if not patch:raise ValidationError(warning or "The selected fields are protected or unavailable. Nothing was changed.")
        with self.store._connection(write=True) as connection:
            current,locks,current_revision=self._current(connection,item["id"])
            if current_revision!=revision:raise ValidationError("The work changed during the request. Review it again; your changes were preserved.")
            row=self._entry(connection,job,ordinal)
            if row["state"]!="review":raise ValidationError("This match has already been processed.")
            if "source" in fields:
                duplicate=connection.execute("SELECT id FROM library_items WHERE source_provider=? AND source_id=? AND id<>?",(candidate["source_provider"],candidate["source_id"],item["id"])).fetchone()
                if duplicate:raise ValidationError("This catalog work is already linked to another library record. No records were merged.")
                if current["category"]=="game":
                    if current["source_provider"] in ("steam","rawg") and current["source_id"]:
                        game_sources.attach(connection,item["id"],current["source_provider"],current["source_id"])
                    game_sources.attach(connection,item["id"],candidate["source_provider"],candidate["source_id"])
            if any(patch.get(field,current[field])!=current[field] for field in ("title","release_year")) and self._name_conflicts(connection,{**current,**patch}):
                raise ValidationError("A work with this title, year and category already exists. Review the duplicate; no records were merged.")
            patch=posters.record(connection,current,patch,self.store.cover_preference())
            history.record(connection,item["id"],current,{**self._public(candidate),"applied_fields":sorted(fields)})
            if cover_only:connection.execute("INSERT OR IGNORE INTO manual_edits(item_id,field) VALUES (?,'cover')",(item["id"],))
            connection.execute("UPDATE library_items SET "+",".join(field+"=?" for field in patch)+",updated_at=? WHERE id=?",
                [*(json.dumps(value,ensure_ascii=False) if key=="genres" else value for key,value in patch.items()),now(),item["id"]])
            # Keeping the saved title is a completed user decision, including
            # imported (unlocked) titles. A failed cover remains explicitly retryable.
            message="Cover saved. Your other metadata was preserved." if cover_only else "Selected metadata applied. Status, category and protected fields were preserved."
            saved,_,saved_revision=self._current(connection,item['id'])
            snapshot=self._saved_enrichment_snapshot(row['snapshot'],saved,saved_revision)
            connection.execute("UPDATE matching_work SET state=?,message=?,snapshot=? WHERE job_id=? AND ordinal=?",("review" if warning else "applied",warning or message,json.dumps(snapshot,ensure_ascii=False),job,ordinal))
            connection.execute("DELETE FROM matching_requests WHERE job_id=? AND ordinal=? AND request_key='enrichment-proposal'",(job,ordinal))
            if origin is not None:
                # The chosen match, user record and original queue resolve in
                # one transaction, including a partial-cover failure.
                parent=self._entry(connection,origin["job"],origin["ordinal"])
                snapshot=self._saved_enrichment_snapshot(parent['snapshot'],saved,saved_revision)
                connection.execute("UPDATE matching_work SET state=?,message=?,snapshot=?,candidates=? WHERE job_id=? AND ordinal=?",
                    ("download_error" if warning else "applied",warning or "Reviewed missing information saved.",json.dumps(snapshot,ensure_ascii=False),json.dumps([candidate] if warning else [],ensure_ascii=False),origin["job"],origin["ordinal"]))
                connection.execute("DELETE FROM matching_requests WHERE job_id=? AND ordinal=? AND request_key='enrichment-proposal'",(origin["job"],origin["ordinal"]))
        return {"item":saved,"warning":warning,"batch":self.get(job,ordinal//50)}

    def provenance(self,item_id):
        with self.store._connection() as connection:
            return history.get(connection,record_id(item_id))

    def sources(self,item_id):
        with self.store._connection() as connection:
            current=self.store._get(connection,record_id(item_id))
            records=[current,*history.get(connection,current["id"])]
        result={}
        for row in records:
            provider,identifier=row.get("source_provider"),row.get("source_id")
            if provider not in NAMES or not identifier:continue
            try:url=source_url(provider,identifier)
            except (ValidationError,CatalogError,ValueError,TypeError):continue
            result[(provider,identifier)]={"source_provider":provider,"source_id":identifier,"source_url":url}
        return list(result.values())
