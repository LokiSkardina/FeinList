"""Fill-only mode of the existing matching queue (no independent worker)."""
from . import posters
import hashlib
import json
import re
import unicodedata
import time
from uuid import uuid4

from . import game_sources, history, collection_data
from .catalog_http import CatalogError, IMAGE_HOSTS, safe_url, pauses_search
from .catalog_service import suffix_for
from .covers import MAX_BYTES, image_info
from .catalogs import source_url
from .storage import ValidationError, RecordNotFound, clean_fields, normalize_title, now, record_id, serialize
from .transfer import fingerprint
from .sources import CATALOGS, DEFAULT_CATALOGS, catalog_sources
from .metadata_identity import compatible
from .metadata_diagnostics import unexpected_failure

RETRY_STATES=("error","unavailable","not_configured","rate_limited","download_error")
FIELD_LABELS={"title":"English title","release_year":"year","description":"description","genres":"genres","original_title":"original title","cover":"poster","source":"source link"}


def english_description(value):
    """Conservative gate, not a translator or a general language detector.

    Uncertain short/foreign text stays for review. Requesting an English context
    alone does not establish the language of Steam/OMDb text.
    """
    if not isinstance(value,str) or len(value.strip())<30:return False
    if any(c.isalpha() and "LATIN" not in unicodedata.name(c,"") for c in value):return False
    words=set(re.findall(r"[a-z]+",value.lower()))
    return len(words&{"the","and","with","from","who","when","where","their","they","into","while","through","must","his","her","this","that","your","you","its","after"})>=3


class EnrichmentMixin:
    # Methods run on MatchingService and reuse its lock, tables, revisions,
    # adapters, manual preview, local images and provenance.
    def _missing(self,item,locks):
        fields=[name for name in ("release_year","description","genres") if not item[name] and name not in locks]
        if item["category"]!="game" and not item["original_title"] and "original_title" not in locks:fields.append("original_title")
        if item["cover_mode"]=="auto" and "cover" not in locks and not self.covers.available(item["cover_path"]):fields.append("cover")
        if not item["source_url"] and "source" not in locks:fields.append("source")
        return fields

    @staticmethod
    def _revision(item,locks,identities):
        return fingerprint({"item":item,"locks":sorted(locks),"identities":sorted(set(identities))})

    @staticmethod
    def _snapshot(item):
        # The revision covers the entire record. The queue needs only these
        # display/search fields, not thousands of full descriptions in memory.
        return {name:item[name] for name in ("id","title","original_title","release_year","category")}

    def _saved_enrichment_snapshot(self,snapshot,item,revision):
        snapshot={**snapshot,**self._snapshot(item),"_revision":revision}
        if snapshot.get('_automatic'):
            covered=self.covers.available(item['cover_path'])
            snapshot['_completion']='complete' if item['release_year'] and covered else 'partial' if item['release_year'] or covered else 'empty'
        return snapshot

    def _enrichment_plan(self,item,keys,identities):
        ids={}
        if item["source_provider"] and item["source_id"]:ids.setdefault(item["source_provider"],set()).add(item["source_id"])
        for provider,identifier in identities:ids.setdefault(provider,set()).add(identifier)
        if item["category"]=="game":
            if len(ids.get("steam",set()))>1:return [],"Several Steam AppIDs are linked. Review the edition manually."
            if ids.get("steam"):
                plan=["steam"]
                if keys.get("rawg_api_key","").strip() and len(ids.get("rawg",set()))==1:plan.append("rawg")
                return plan,"Steam first; RAWG only for a linked ID verified against the same AppID. Steam release year can differ from the original release."
            return (["rawg"],"Exact title, year and edition must be verified; uncertain RAWG matches need review.") if keys.get("rawg_api_key","").strip() else ([],"No available source: no Steam AppID and no RAWG key. Offline editing remains available.")
        plan=[source.provider for source in catalog_sources(item["category"],"fill") if source.configured(keys)]
        default=DEFAULT_CATALOGS[item["category"]]
        if default in plan:plan.remove(default);plan.insert(0,default)
        if item["source_provider"] in plan:
            plan.remove(item["source_provider"]);plan.insert(0,item["source_provider"])
        linked={p for p,identifier in identities if identifier}
        plan.sort(key=lambda provider:provider not in linked and provider!=item['source_provider'])
        return plan,"English text only; translated titles need a verified alias, year and work type." if plan else "Sources are not configured for this category. Add one in Settings → Sources. Offline editing remains available."

    def _requested_missing(self,item,locks,snapshot):
        missing=self._missing(item,locks)
        requested=snapshot.get("_fields")
        if requested is None:return missing
        primary=[field for field in missing if field in requested]
        if snapshot.get('_automatic') and 'title' not in locks:primary.append('title')
        return primary+(["source"] if primary and "source" in missing else [])

    @staticmethod
    def _check_requested_fields(fields,snapshot):
        requested=snapshot.get("_fields")
        # Earlier jobs without a field profile retain their fill-only semantics.
        if requested is not None and set(fields)-set(requested)-{"source"}:
            raise ValidationError("These fields were not requested for this search. Reopen the result and choose only the requested information.")

    @staticmethod
    def _supports_fill(category,provider):
        source=CATALOGS.get(provider)
        return provider=="auto" or bool(source and category in source.categories)

    def create_enrichment(self,ids,confirmed=False,review_first=False,options=None,*,automatic=False):
        if type(review_first) is not bool:raise ValidationError("Choose whether to review information before saving.")
        if options is not None:
            if not isinstance(options,dict) or set(options)-{"fields","provider"}:raise ValidationError("Invalid autofill options.")
            fields=options.get("fields",["release_year","cover"])
            if not isinstance(fields,list) or not fields or any(name not in ("release_year","cover","description","genres","original_title") for name in fields):raise ValidationError("Choose valid information to fill.")
            provider=options.get("provider","auto")
            if not isinstance(provider,str) or provider!="auto" and provider not in CATALOGS:raise ValidationError("Choose a supported source.")
        if confirmed is not True or not isinstance(ids,list) or not 1<=len(ids)<=20000:raise ValidationError("Confirm a selection of 1–20,000 works to check locally.")
        ids=list(dict.fromkeys(record_id(value) for value in ids));job=uuid4().hex;keys=self.catalog._keys()
        with self.store._connection(write=True) as c:
            self._schema(c)
            if automatic:
                queued={r[0] for r in c.execute("SELECT w.item_id FROM matching_work w JOIN matching_requests r ON r.job_id=w.job_id AND r.ordinal=-1 AND r.request_key='automatic-completion'")}
                ids=[value for value in ids if value not in queued]
                if not ids:return None
            locks={}
            for row in c.execute("SELECT item_id,field FROM manual_edits"):locks.setdefault(row[0],set()).add(row[1])
            identities={}
            for row in game_sources.read(c):identities.setdefault(row["item_id"],[]).append((row["provider"],row["source_id"]))
            for item_id,data in collection_data.read(c).items():
                for source in data["identifiers"]:
                    key=(source["provider"],source["source_id"])
                    if key not in identities.setdefault(item_id,[]):identities[item_id].append(key)
            aliases={}
            if history.exists(c):
                for row in c.execute("SELECT item_id,title FROM metadata_aliases"):aliases.setdefault(row[0],[]).append(row[1])
            self._schema(c)
            c.execute("INSERT INTO matching_jobs VALUES (?,'enrich','paused',0,?)",(job,now()))
            rows=[]
            summary=dict(missing_fields={},sources={},requestable=0)
            selected=c.execute("SELECT library_items.* FROM library_items JOIN json_each(?) selection ON library_items.id=selection.value ORDER BY CAST(selection.key AS INTEGER)",(json.dumps(ids),))
            for ordinal,row in enumerate(selected):
                item=serialize(row);item_id=item["id"];manual=locks.get(item_id,set());links=identities.get(item_id,[])
                if options is not None and not self._supports_fill(item["category"],provider):
                    raise ValidationError("This source does not support all selected work categories. Choose a compatible source or Auto.")
                preferences={} if options is None else {"_fields":list(dict.fromkeys(fields)),"_strict":True,"_provider":provider}
                if automatic:preferences.update(_automatic=True,_fields=[*preferences['_fields'],'title'])
                missing=self._requested_missing(item,manual,preferences);sources,note=self._enrichment_plan(item,keys,links)
                if options is not None and provider!="auto":
                    sources=[p for p in sources if p==provider]
                    if not sources:note="The selected source cannot fill these works with its current connection or saved identifiers. Choose an available source in Configure search."
                steam_ids={i for p,i in links if p=="steam"}|({item["source_id"]} if item["source_provider"]=="steam" and item["source_id"] else set())
                state="filled" if not missing else "pending" if sources else "review" if item["category"]=="game" and len(steam_ids)>1 else "not_configured"
                # Steam has no named genres. Do not fetch its metadata just to
                # discover the same known unsupported field again.
                if missing and sources and not any(set(missing)&set(CATALOGS[p].fields) for p in sources):
                    state="not_supplied";note="The available sources do not supply the missing fields. Other saved fields are already filled."
                    if missing==["original_title"]:note="The available sources do not supply a separate original title. Other saved fields are already filled."
                snapshot={**self._snapshot(item),"_revision":self._revision(item,manual,links),"_missing":missing,"_sources":sources,"_aliases":aliases.get(item_id,[])[:20],"_review_first":review_first,**preferences}
                if automatic:snapshot['_completion']='complete' if item['release_year'] and self.covers.available(item['cover_path']) else 'partial' if item['release_year'] or self.covers.available(item['cover_path']) else 'empty'
                rows.append((job,ordinal,item_id,state,json.dumps(snapshot,ensure_ascii=False),"No fillable fields; existing values and intentional clearing are protected." if state=="filled" else note))
                if state=="pending":summary["requestable"]+=1
                for name in missing:summary["missing_fields"][name]=summary["missing_fields"].get(name,0)+1
                for name in sources:summary["sources"][name]=summary["sources"].get(name,0)+1
            if len(rows)!=len(ids):raise ValidationError("Some selected works no longer exist. Refresh your selection.")
            c.executemany("INSERT INTO matching_work(job_id,ordinal,item_id,state,snapshot,message) VALUES (?,?,?,?,?,?)",rows)
            c.execute("INSERT INTO matching_requests VALUES (?,-1,'enrichment-summary',?)",(job,json.dumps(summary)))
            if automatic:c.execute("INSERT INTO matching_requests VALUES (?,-1,'automatic-completion','\"queued\"')",(job,))
        return self.get(job)

    def _enrichment_summary(self,c,job):
        row=c.execute("SELECT payload FROM matching_requests WHERE job_id=? AND ordinal=-1 AND request_key='enrichment-summary'",(job,)).fetchone()
        return json.loads(row[0]) if row else dict(missing_fields={},sources={},requestable=0)

    def _rebuild_enrichment_summary(self,c,job):
        summary=dict(missing_fields={},sources={},requestable=0)
        for row in c.execute("SELECT snapshot,state FROM matching_work WHERE job_id=?",(job,)):
            snapshot=json.loads(row[0])
            if row[1]=="pending" and snapshot.get("_sources"):summary["requestable"]+=1
            for name in snapshot.get("_missing",[]):summary["missing_fields"][name]=summary["missing_fields"].get(name,0)+1
            for name in snapshot.get("_sources",[]):summary["sources"][name]=summary["sources"].get(name,0)+1
        c.execute("INSERT OR REPLACE INTO matching_requests VALUES (?,-1,'enrichment-summary',?)",(job,json.dumps(summary)))

    def _checkpoint(self,job,ordinal,**fields):
        with self.store._connection(write=True) as c:
            c.execute("UPDATE matching_work SET "+",".join(name+"=?" for name in fields)+" WHERE job_id=? AND ordinal=?",[*fields.values(),job,ordinal])

    def _cache(self,job,ordinal,key,operation):
        with self.store._connection() as c:row=c.execute("SELECT payload FROM matching_requests WHERE job_id=? AND ordinal=? AND request_key=?",(job,ordinal,key)).fetchone()
        if row:return json.loads(row[0])
        for attempt in range(3):
            try:value=operation();break
            except CatalogError as error:
                if error.code not in ("connection","timeout","http_500","http_502","http_503","http_504") or attempt==2:raise
                # Bounded, cancellable backoff. Never retry credentials/quotas.
                deadline=time.monotonic()+.3*(2**attempt)
                while time.monotonic()<deadline:
                    if not self._enrichment_active(job):raise CatalogError("cancelled","Stopped. Resume when ready.")
                    time.sleep(min(.05,max(0,deadline-time.monotonic())))
        with self.store._connection(write=True) as c:
            c.execute("INSERT OR REPLACE INTO matching_requests VALUES (?,?,?,?)",(job,ordinal,key,json.dumps(value,ensure_ascii=False)))
        return value

    def _enrichment_active(self,job):
        with self.store._connection() as c:return self._job(c,job)["state"]=="active"

    def _enrichment_details(self,job,ordinal,candidate):
        if candidate.get("_detailed"):return candidate
        key="details:"+candidate["source_provider"]+":"+candidate["source_id"]
        return self._cache(job,ordinal,key,lambda:{**candidate,**self.catalog._request(self.catalog._adapter_provider(candidate["source_provider"]).details,candidate),"_detailed":True})

    def _screen_match(self,job,entry,item,provider,seed):
        adapter=self.catalog._adapter_provider(provider)
        known=self._identifiers(item,provider)
        if len(known)>1:return None,[],False
        if known:
            candidate=self._enrichment_details(job,entry["ordinal"],{**item,"source_provider":provider,"source_id":next(iter(known))})
            return self._checked_identity(entry,item,candidate,"Saved identifier, exact title and work type")
        if provider=="omdb" and seed and seed.get("_imdb_id"):
            identity={**item,"source_provider":"omdb","source_id":seed["_imdb_id"]}
            return self._checked_identity(entry,item,self._enrichment_details(job,entry["ordinal"],identity),"Linked IMDb identifier, exact title and work type")
        imdb=seed.get("_imdb_id") if seed else None
        if not imdb:
            known_imdb=self._identifiers(item,"omdb")
            if len(known_imdb)==1:imdb=next(iter(known_imdb))
        if imdb and hasattr(adapter,"find_imdb"):
            found=self._cache(job,entry["ordinal"],"imdb-find:"+provider+":"+imdb,lambda:adapter.find_imdb(imdb,item["category"]))
            if len(found)==1:return self._checked_identity(entry,item,self._enrichment_details(job,entry["ordinal"],found[0]),"Linked IMDb identifier, exact title and work type")
            return None,found,False
        aliases=list(dict.fromkeys([item["original_title"],item["title"],*entry["snapshot"].get("_aliases",[])]))
        aliases=[title for title in aliases if isinstance(title,str) and title.strip()][:4]
        candidates={};complete=True;notices=[]
        kinds=CATALOGS[provider].search_types if item["category"] in ("anime","cartoon") and CATALOGS[provider].search_types else (None,)
        for title in aliases:
            if not self._enrichment_active(job):raise CatalogError("cancelled","Stopped. Continue the saved batch when ready.")
            for kind in kinds:
                key="enrich-search:"+json.dumps([provider,title,item["release_year"],kind],ensure_ascii=False)
                def search():
                    try:return adapter.search(item["category"],title,release_year=item["release_year"],media_type=kind)
                    except CatalogError as error:
                        if error.code=="query":return [],str(error)
                        raise
                rows,notice=self._cache(job,entry["ordinal"],key,search)
                if notice:complete=False;notices.append(notice)
                for candidate in rows:
                    complete=complete and candidate.get("_search_complete",False)
                    candidates[(provider,candidate["source_id"])]=candidate
            # A verified primary/original-name query already establishes the
            # match. Do not turn it into review by issuing a broad translated
            # fallback query. The same completeness, identity and size gates
            # still apply; ambiguous/truncated primary searches keep searching.
            if title==aliases[0] and complete and 0<len(candidates)<=3:
                result=self._screen_choices(job,entry,item,provider,candidates,complete,notices,aliases)
                if result[2]:return result
        return self._screen_choices(job,entry,item,provider,candidates,complete,notices,aliases)

    def _screen_choices(self,job,entry,item,provider,candidates,complete,notices,aliases):
        detailed=[];trusted=[];verified=[];names={normalize_title(title) for title in aliases}
        # A broad/truncated response never becomes an automatic match. Only a
        # small complete candidate set is worth spending detail requests on.
        for candidate in list(candidates.values())[:3]:
            candidate=self._enrichment_details(job,entry["ordinal"],candidate)
            score,warning=self._score(item,candidate)
            candidate.update(score=score,warning=" ".join(dict.fromkeys([warning,*notices])).strip(),evidence="Title, year and type require review")
            detailed.append(candidate)
            possible={normalize_title(title) for title in [candidate["title"],candidate.get("original_title",""),*candidate.get("_aliases",[])] if isinstance(title,str) and title}
            kind=candidate.get("_kind")
            type_ok=(item["category"]=="movie" and kind=="movie") or (item["category"]=="series" and kind in ("tv","series"))
            if item["category"] in ("anime","cartoon"):
                type_ok=bool(candidate.get("_animation")) and (item["category"]!="anime" or candidate.get("_japanese") is True)
            unrelated_saved_id=item["source_provider"] in CATALOGS and bool(item["source_id"]) and item["source_provider"]!=provider
            strict=entry["snapshot"].get("_strict")
            valid=not compatible(item,candidate,entry["snapshot"].get("_aliases",[])) if strict else item["release_year"] is not None and candidate.get("release_year")==item["release_year"] and names&possible and type_ok
            if valid and not unrelated_saved_id and item['release_year'] is not None and candidate.get('release_year')==item['release_year']:verified.append(candidate)
            exact_tv=entry['snapshot'].get('_automatic') and provider=='tvmaze' and item['release_year'] is not None and candidate.get('release_year')==item['release_year']
            if not unrelated_saved_id and (complete or exact_tv) and len(candidates)<=3 and valid:
                trusted.append(candidate)
        if len(trusted)==1:
            trusted[0].update(score=100,evidence="Unique exact title, compatible year and work type in a complete search")
            return trusted[0],detailed,True
        if verified and (len(candidates)>3 or not complete):
            for candidate in verified:candidate['_review_reason']='The search returned a broad or incomplete set of results. Confirm the exact work before applying metadata.'
        if not candidates and notices:raise CatalogError("query","The search is too broad. Use an original or more specific title and check the year. "+" ".join(dict.fromkeys(notices)))
        return None,detailed or list(candidates.values())[:12],False

    def _checked_identity(self,entry,item,candidate,evidence):
        reason=compatible(item,candidate,entry["snapshot"].get("_aliases",[]))
        candidate.update(score=0 if reason else 100,evidence=reason or evidence,warning=reason)
        return (None,[candidate],False) if reason else (candidate,[],True)

    def _enrichment_candidate(self,job,entry,item,provider,seed):
        if item["category"]!="game":return self._screen_match(job,entry,item,provider,seed)
        identifiers=self._identifiers(item,provider)
        if len(identifiers)!=1:
            if provider=="rawg" and not self._identifiers(item,"steam"):
                choices=self._search(item,provider,entry['query'],job,entry['ordinal'])
                if entry['snapshot'].get('_automatic') and len(choices)<=3 and choices and all(c.get('_search_complete') for c in choices):
                    choices=[self._enrichment_details(job,entry['ordinal'],c) for c in choices]
                    trusted=[c for c in choices if not compatible(item,c,entry['snapshot'].get('_aliases',[]))]
                    if len(trusted)==1:
                        trusted[0].update(score=100,evidence='Unique exact title, compatible year and edition in a complete search')
                        return trusted[0],choices,True
                return None,choices,False
            return None,[],False
        candidate=self._enrichment_details(job,entry["ordinal"],{**item,"source_provider":provider,"source_id":next(iter(identifiers))})
        if provider=="rawg" and self._identifiers(item,"steam"):
            adapter=self.catalog._adapter_provider(provider)
            linked=self._cache(job,entry["ordinal"],"rawg-steam:"+candidate["source_id"],lambda:adapter.steam_ids(candidate))
            if set(linked)!=self._identifiers(item,"steam"):
                candidate.update(score=0,evidence="RAWG edition has no verified link to the saved Steam AppID",warning="Choose the exact edition manually.")
                return None,[candidate],False
        return self._checked_identity(entry,item,candidate,"Saved identifier, exact title and work type")

    def _enrichment_cover(self,job,entry,candidate):
        urls=candidate.get("_image_candidates") or [candidate.get("_image")]
        failure=None
        for url in list(dict.fromkeys(urls))[:3]:
            if not url:continue
            def download():
                safe_url(url,IMAGE_HOSTS)
                data,mime=self.catalog.http.request(candidate["source_provider"],url,image=True,timeout=4,cancel=lambda:not self._enrichment_active(job))
                if candidate["source_provider"]=="steam":
                    from .steam_artwork import portrait_info
                    portrait_info(data,mime)
                path=self.covers.store_catalog(data,suffix_for(data),entry["snapshot"]["category"])
                return path
            try:
                path=self._cache(job,entry["ordinal"],"cover:"+url,download)
                if not self.covers.available(path):
                    # A cached path is not the image itself. Keep successful
                    # metadata, but let an explicit retry fetch the file again.
                    with self.store._connection(write=True) as c:
                        c.execute("DELETE FROM matching_requests WHERE job_id=? AND ordinal=? AND request_key=?",(job,entry['ordinal'],'cover:'+url))
                    raise CatalogError('image_missing','The cached poster is missing. Retry failed work to download it again.')
                file=(self.covers.root/path).resolve()
                if not self.covers.catalog_owned(path) or file.stat().st_size>MAX_BYTES:raise ValidationError("Invalid cached poster.")
                data=file.read_bytes()
                if not file.name.startswith("cat-"+hashlib.sha256(data).hexdigest()[:32]+"."):raise ValidationError("The cached poster changed. It was not applied.")
                if candidate["source_provider"]=="steam":
                    from .steam_artwork import portrait_info
                    portrait_info(data,image_info(data,file.suffix)["mime"])
                return path,None
            except CatalogError as error:
                if error.code in ("cancelled","rate_limited"):raise
                failure=error
                if pauses_search(error) and error.code!='response_size':break
            except ValidationError:failure=CatalogError("image_format","No valid vertical poster was returned. Saved metadata was preserved.")
            except OSError:
                failure=CatalogError('image_write','Could not save the cover locally. Check folder access and free space.');break
        return None,failure

    def _enrichment_apply(self,job,entry,item,revision,patch,origins,outcome,confirmed=False):
        fields={"cover" if name in ("cover_path","cover_mode") else "source" if name.startswith("source_") else name for name in patch}
        self._check_requested_fields(fields,entry["snapshot"])
        for origin in origins:
            reason=compatible(item,origin["candidate"],entry["snapshot"].get("_aliases",[]))
            if reason:raise ValidationError("The saved match needs review. "+reason)
        patch=clean_fields(patch,partial=True)
        with self.store._connection(write=True) as c:
            if self._job(c,job)["state"]!="active" and not confirmed:raise CatalogError("cancelled","Stopped. Continue the saved batch when ready.")
            current,locks,current_revision=self._current(c,item["id"])
            if revision!=current_revision:raise ValidationError("The work changed after the check. User data was preserved; check it again.")
            if patch.get("source_id"):
                owners=c.execute("SELECT id FROM library_items WHERE source_provider=? AND source_id=? AND id<>?",(patch["source_provider"],patch["source_id"],item["id"])).fetchone()
                if owners:raise ValidationError("This source is linked to another work. Review the duplicate; no records were merged.")
            if ('release_year' in patch or 'title' in patch) and self._name_conflicts(c,{**current,**patch}):raise ValidationError("A work with this title and year is already present. No records were merged.")
            patch=posters.record(c,current,patch,self.store.cover_preference())
            if patch:
                for origin in origins:
                    candidate=origin["candidate"]
                    history.record(c,item["id"],current,{**{k:v for k,v in candidate.items() if not k.startswith("_")},"applied_fields":origin["fields"],"evidence":candidate.get("evidence","Verified identity")})
                    if current["category"]=="game":game_sources.attach(c,item["id"],candidate["source_provider"],candidate["source_id"])
                c.execute("UPDATE library_items SET "+",".join(key+"=?" for key in patch)+",updated_at=? WHERE id=?",[*(json.dumps(value,ensure_ascii=False) if key=="genres" else value for key,value in patch.items()),now(),item["id"]])
            saved,locks,saved_revision=self._current(c,item["id"])
            snapshot=self._saved_enrichment_snapshot(entry['snapshot'],saved,saved_revision)
            # Applied data and the queue checkpoint commit in the same transaction.
            state,message,candidates=outcome
            c.execute("UPDATE matching_work SET snapshot=?,state=?,message=?,candidates=? WHERE job_id=? AND ordinal=?",(json.dumps(snapshot,ensure_ascii=False),state,message,json.dumps(candidates,ensure_ascii=False),job,entry["ordinal"]))
            if confirmed:c.execute("DELETE FROM matching_requests WHERE job_id=? AND ordinal=? AND request_key='enrichment-proposal'",(job,entry["ordinal"]))
        entry["snapshot"]=snapshot
        return saved

    def _enrichment_process(self,job,entry):
        item=self.store.get_item(entry["item_id"])
        if not self._supports_fill(item["category"],entry["snapshot"].get("_provider","auto")):
            return "not_supplied","This source does not support this work's category. Choose a compatible source or Auto.",[]
        with self.store._connection() as c:_,locks,revision=self._current(c,item["id"])
        if entry["snapshot"].get("_revision")!=revision:raise ValidationError("The work changed after the check. User data was preserved; check it again.")
        missing=set(self._requested_missing(item,locks,entry["snapshot"]))
        if not missing:return "filled","No fillable fields; existing values and intentional clearing are protected.",[]
        sources,note=self._enrichment_plan(item,self.catalog._keys(),[(p,i) for p in CATALOGS for i in self._identifiers(item,p)])
        sources=[provider for provider in sources if provider in entry["snapshot"].get("_sources",[])]
        if not sources:
            state="review" if item["category"]=="game" and len(self._identifiers(item,"steam"))>1 else "not_configured"
            if state=="not_configured":entry["_pause_reason"]=note
            return state,note,[]
        patch={};origins=[];reviews=[];problems=[];seed=None;uncertain=False;found=False
        stop_reason=None
        for provider in sources:
            if not missing:break
            if not missing&set(CATALOGS[provider].fields):continue
            if not self._enrichment_active(job):raise CatalogError("cancelled","Stopped. Continue the saved batch when ready.")
            entry["_failure_source"]=CATALOGS[provider].name
            try:
                candidate,choices,trusted=self._enrichment_candidate(job,entry,item,provider,seed)
                if not trusted:
                    reviews.extend(choices);continue
                found=True
                seed=candidate
                applied=[]
                if 'title' in missing and candidate.get('_title_confirmed') is True and candidate['title']!=item['title']:
                    patch['title']=candidate['title'];applied.append('title')
                if 'title' in missing:missing.remove('title')
                for field in missing&{"description","release_year","genres","original_title"}:
                    value=candidate.get(field)
                    if value and (field!="description" or english_description(value)):
                        patch[field]=value;applied.append(field)
                    elif field=="description" and value:
                        if not entry['snapshot'].get('_automatic'):uncertain=True;reviews.append(candidate)
                if "source" in missing:
                    # Keep an existing primary identity; fill only its empty link.
                    if item["source_provider"] in CATALOGS and item["source_id"]:
                        patch["source_url"]=source_url(item["source_provider"],item["source_id"])
                    else:patch.update({key:candidate[key] for key in ("source_provider","source_id","source_url")})
                    applied.append("source")
                if "cover" in missing:
                    try:
                        path,error=self._enrichment_cover(job,entry,candidate)
                        if path:patch.update(cover_path=path,cover_mode="auto");applied.append("cover")
                        if error:
                            note=CATALOGS[provider].name+": "+str(error)
                            problems.append(("download_error",note))
                            if pauses_search(error):stop_reason=note
                    except CatalogError as error:
                        if error.code=="cancelled":raise
                        note=CATALOGS[provider].name+": "+str(error)
                        problems.append(("rate_limited" if error.code=="rate_limited" else "download_error",note))
                        if pauses_search(error):stop_reason=note
                if applied:origins.append(dict(candidate=candidate,fields=applied))
                missing.difference_update(applied)
                if stop_reason and entry['snapshot'].get('_automatic'):break
            except CatalogError as error:
                if error.code=="cancelled":raise
                state="rate_limited" if error.code=="rate_limited" else "review" if error.code=="query" else "not_configured" if error.code=="not_configured" else "missing" if error.code in ("http_404","http_410") else "unavailable"
                note=CATALOGS[provider].name+": "+str(error)
                problems.append((state,note))
                if pauses_search(error):
                    stop_reason=note
                    if entry['snapshot'].get('_automatic') or error.code=='rate_limited':break
        # Keep candidates for a bounded existing per-work preview when needed.
        unique={(c["source_provider"],c["source_id"]):c for c in reviews}
        choices=list(unique.values())[:12]
        names=sorted({name for origin in origins for name in origin["fields"]})
        message=("Saved: "+", ".join(FIELD_LABELS[name] for name in names)+". " if names else "")
        if missing:message+="Still missing: "+", ".join(FIELD_LABELS[name] for name in sorted(missing))+". "
        if patch and not missing and entry["snapshot"].get("_strict"):
            # An earlier failed/ambiguous source is irrelevant once a verified
            # source supplied every requested field. Keep successful work out
            # of the review/error queues; the provenance records its supplier.
            outcome="enriched",message+"Missing metadata saved.",[]
        elif problems:
            state=next((s for s in ("rate_limited","download_error","unavailable","not_configured","review","missing") if any(p[0]==s for p in problems)),"unavailable")
            message+=" ".join(dict.fromkeys(p[1] for p in problems))
            outcome=state,message,choices
        elif choices:
            warnings=" ".join(dict.fromkeys(c.get('_review_reason') for c in choices if c.get('_review_reason')))
            if not warnings:warnings=" ".join(dict.fromkeys(c.get("warning","") for c in choices if c.get("warning")))
            outcome="review",message+("Confirm the description language." if uncertain else "Review a possible match before saving. "+(warnings or 'Several works match, or the source cannot verify an exact title, year and type.')),choices
        elif patch:outcome="enriched",message+("Some fields are not supplied by this source." if missing else "Missing metadata saved."),[]
        elif found:outcome="not_supplied",message+"This work was found, but the source does not supply the missing information. Try another catalog or edit it manually.",[]
        else:outcome="missing",message+"The work was not found. Try an original title, a known catalog ID or another configured source.",[]
        if entry['snapshot'].get('_automatic') and found and choices and not problems:
            outcome=('enriched' if patch else 'not_supplied'),message+'Verified fields kept; optional information is not supplied.',[]
        if stop_reason and outcome[0]!="enriched":entry["_pause_reason"]=stop_reason
        if patch and entry["snapshot"].get("_review_first"):
            proposal=dict(revision=revision,patch=patch,origins=origins,outcome=outcome,fields=names)
            with self.store._connection(write=True) as c:
                if self._job(c,job)["state"]!="active":raise CatalogError("cancelled","Stopped. Continue the saved search when ready.")
                c.execute("INSERT OR REPLACE INTO matching_requests VALUES (?,?,'enrichment-proposal',?)",(job,entry["ordinal"],json.dumps(proposal,ensure_ascii=False)))
            return ("ready" if outcome[0]=="enriched" else outcome[0]),outcome[1].replace("Saved:","Found:").replace("Missing metadata saved.","Ready to apply."),outcome[2]
        if patch:self._enrichment_apply(job,entry,item,revision,patch,origins,outcome)
        return outcome

    def apply_enrichment(self,job,confirmed=False):
        """Commit the reviewed proposals using the same revision/lock checks.

        No API calls or independent queue: the existing request cache persists
        proposals and the existing per-work transaction commits each checkpoint.
        """
        if confirmed is not True:raise ValidationError("Confirm the found information before applying it.")
        with self._network():
            with self.store._connection() as c:
                if self._job(c,job)["provider"]!="enrich":raise ValidationError("Choose a Complete information search.")
                ordinals=[row[0] for row in c.execute("SELECT ordinal FROM matching_requests WHERE job_id=? AND request_key='enrichment-proposal' ORDER BY ordinal",(job,))]
            applied=0
            for ordinal in ordinals:
                proposal=None
                try:
                    with self.store._connection() as c:
                        entry=self._entry(c,job,ordinal)
                        stored=c.execute("SELECT payload FROM matching_requests WHERE job_id=? AND ordinal=? AND request_key='enrichment-proposal'",(job,ordinal)).fetchone()
                    if not stored or entry["state"]=="skipped":continue
                    proposal=json.loads(stored[0])
                    item=self.store.get_item(entry["item_id"])
                    path=proposal["patch"].get("cover_path")
                    if path and not self.covers.available(path):raise ValidationError("The found cover is no longer available. Check this work again.")
                    if path:
                        file=(self.covers.root/path).resolve()
                        if not self.covers.catalog_owned(path) or file.stat().st_size>MAX_BYTES:raise ValidationError("The found cover is no longer available. Check this work again.")
                        data=file.read_bytes()
                        if not file.name.startswith("cat-"+hashlib.sha256(data).hexdigest()[:32]+"."):raise ValidationError("The found cover changed. Check this work again.")
                    self._enrichment_apply(job,entry,item,proposal["revision"],proposal["patch"],proposal["origins"],proposal["outcome"],confirmed=True)
                    applied+=1
                except (ValidationError,RecordNotFound,OSError) as error:
                    with self.store._connection(write=True) as c:
                        c.execute("DELETE FROM matching_requests WHERE job_id=? AND ordinal=? AND request_key='enrichment-proposal'",(job,ordinal))
                        candidates=[origin["candidate"] for origin in proposal.get("origins",[])][:12] if proposal else []
                        c.execute("UPDATE matching_work SET state='review',message=?,candidates=? WHERE job_id=? AND ordinal=?",(str(error),json.dumps(candidates,ensure_ascii=False),job,ordinal))
            return dict(applied=applied,batch=self.get(job))

    def _enrichment_next(self,job,*,automatic=False):
        with self._network():
            with self.store._connection(write=True) as c:
                batch=self._job(c,job)
                if automatic and not self._automatic_queued(c,job):return dict(processed=False,batch=self.get(job))
                row=c.execute("SELECT ordinal FROM matching_work WHERE job_id=? AND state='pending' ORDER BY ordinal LIMIT 1",(job,)).fetchone() if batch["state"]=="active" and batch["budget"]>0 else None
                if row is None:
                    c.execute("UPDATE matching_jobs SET state='paused',budget=0 WHERE id=?",(job,));entry=None
                else:
                    entry=self._entry(c,job,row[0])
                    c.execute("UPDATE matching_work SET state='running' WHERE job_id=? AND ordinal=?",(job,row[0]))
                    c.execute("UPDATE matching_jobs SET budget=budget-1 WHERE id=?",(job,))
            if entry is None:return dict(processed=False,batch=self.get(job))
            try:state,message,candidates=self._enrichment_process(job,entry)
            except RecordNotFound:state,message,candidates="skipped","The work was deleted. No record was recreated.",[]
            except ValidationError as error:state,message,candidates="review",str(error),[]
            except CatalogError as error:
                state="pending" if error.code=="cancelled" else "rate_limited" if error.code=="rate_limited" else "not_configured" if error.code=="not_configured" else "unavailable"
                message,candidates=str(error),[]
                if pauses_search(error):entry["_pause_reason"]=message
            except Exception as error:
                state,message,candidates="error",unexpected_failure(error),[]
                if entry.get("_failure_source"):message=entry["_failure_source"]+": "+message
                entry["_pause_reason"]=message
            self._checkpoint(job,entry["ordinal"],state=state,message=message,candidates=json.dumps(candidates,ensure_ascii=False))
            if entry.get("_pause_reason") or state=="rate_limited":self.pause(job,entry.get("_pause_reason") or message)
            with self.store._connection(write=True) as c:
                c.execute("UPDATE matching_jobs SET state='paused' WHERE id=? AND (budget<=0 OR NOT EXISTS(SELECT 1 FROM matching_work WHERE job_id=? AND state='pending'))",(job,job))
        return dict(processed=True,ordinal=entry["ordinal"],batch=self.get(job,entry["ordinal"]//50))

    def retry_enrichment(self,job):
        with self._network(),self.store._connection(write=True) as c:
            if self._job(c,job)["provider"]!="enrich":raise ValidationError("Choose a metadata enrichment batch.")
            # Only unsuccessful requests are retried. Successful detail/image
            # payloads stay cached; already filled fields are never downloaded.
            rows=list(c.execute("SELECT ordinal,item_id,snapshot FROM matching_work WHERE job_id=? AND state IN ('error','unavailable','not_configured','rate_limited','download_error')",(job,)))
            keys=self.catalog._keys()
            has_links=bool(c.execute("SELECT 1 FROM sqlite_master WHERE name='game_sources' AND type='table'").fetchone())
            for row in rows:
                c.execute("DELETE FROM matching_requests WHERE job_id=? AND ordinal=? AND request_key='enrichment-proposal'",(job,row["ordinal"]))
                snapshot=json.loads(row["snapshot"])
                try:
                    item,locks,revision=self._current(c,row["item_id"])
                    if revision!=snapshot["_revision"]:
                        c.execute("UPDATE matching_work SET state='review',message='The work changed. Check the current record again before retrying.' WHERE job_id=? AND ordinal=?",(job,row["ordinal"]))
                        continue
                    links=[tuple(r) for r in c.execute("SELECT provider,source_id FROM game_sources WHERE item_id=?",(item["id"],))] if has_links and item["category"]=="game" else []
                    sources,note=self._enrichment_plan(item,keys,links)
                    selected=snapshot.get("_provider","auto")
                    if selected!="auto":sources=[provider for provider in sources if provider==selected]
                    snapshot.update(_sources=sources,_missing=self._requested_missing(item,locks,snapshot))
                    state="pending" if sources else "not_configured"
                    if not self._supports_fill(item["category"],selected):
                        state="not_supplied";note="This source does not support this work's category. Choose a compatible source or Auto."
                    c.execute("UPDATE matching_work SET state=?,snapshot=?,message=? WHERE job_id=? AND ordinal=?",(state,json.dumps(snapshot,ensure_ascii=False),note,job,row["ordinal"]))
                except RecordNotFound:c.execute("UPDATE matching_work SET state='skipped',message='The work was deleted.' WHERE job_id=? AND ordinal=?",(job,row["ordinal"]))
            c.execute("UPDATE matching_jobs SET state='paused',budget=0 WHERE id=?",(job,))
            self._rebuild_enrichment_summary(c,job)
        return self.get(job)

    def _enrichment_retry_row(self,c,job,entry,query):
        if query:raise ValidationError("Use Find metadata for an alternative-title search; enrichment never guesses a replacement identity.")
        c.execute("DELETE FROM matching_requests WHERE job_id=? AND ordinal=? AND request_key='enrichment-proposal'",(job,entry["ordinal"]))
        item,locks,revision=self._current(c,entry["item_id"])
        snapshot={**entry["snapshot"],**self._snapshot(item),"_revision":revision,"_missing":self._requested_missing(item,locks,entry["snapshot"])}
        links=[tuple(row) for row in c.execute("SELECT provider,source_id FROM game_sources WHERE item_id=?",(item["id"],))] if item["category"]=="game" and c.execute("SELECT 1 FROM sqlite_master WHERE name='game_sources'").fetchone() else []
        sources,note=self._enrichment_plan(item,self.catalog._keys(),links)
        selected=snapshot.get("_provider","auto")
        snapshot["_sources"]=sources if selected=="auto" else [provider for provider in sources if provider==selected]
        supported=self._supports_fill(item["category"],selected)
        c.execute("UPDATE matching_work SET state=?,snapshot=?,candidates='[]',message=? WHERE job_id=? AND ordinal=?",("pending" if supported else "not_supplied",json.dumps(snapshot,ensure_ascii=False),"" if supported else "This source does not support this work's category. Choose a compatible source or Auto.",job,entry["ordinal"]))
        self._rebuild_enrichment_summary(c,job)
