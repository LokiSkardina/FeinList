"""Conservative collection matching used by the existing transfer preview."""

from .storage import CATEGORIES, normalize_title


def keys(row):
    result={(s["provider"],s["source_id"]) for s in row.get("collection",{}).get("identifiers",[])}
    fields=row.get("fields",row)
    if fields.get("source_provider") in ("steam","rawg","omdb","tmdb","tvmaze") and fields.get("source_id"):
        result.add((fields["source_provider"],fields["source_id"]))
    return result


def compatible(first,second):
    for provider in {p for p,k in first}&{p for p,k in second}:
        if {k for p,k in first if p==provider}!={k for p,k in second if p==provider}:return False
    return True


def classify(session,existing,origins,identities,collections):
    records={r["id"]:r for r in existing};aliases={};known={}
    for item in existing:
        known[item["id"]]=keys({**item,"collection":collections.get(item["id"],{})})
        for name in {normalize_title(item["title"]),normalize_title(item["original_title"])}-{ "" }:
            aliases.setdefault((item["category"],name),set()).add(item["id"])
    for key,item_ids in identities.items():
        for item_id in item_ids:
            if item_id in known:known[item_id].add(key)
    counts=dict(new=0,duplicates=0,probable=0,review=0,selected=0,links=0)
    categories={c:0 for c in CATEGORIES};seen=set(origins);batch={};batch_ids={};batch_keys={}
    for index,row in enumerate(session["rows"]):
        item=row["fields"];ids=keys(row);category=item["category"]
        names={normalize_title(item["title"]),normalize_title(item["original_title"])}-{ "" }
        exact=set().union(*(identities.get(k,set()) for k in ids)) if ids else set()
        possible=set().union(*(aliases.get((category,name),set()) for name in names)) if names else set()
        possible={i for i in possible if records[i]["release_year"] is None or item["release_year"] is None or records[i]["release_year"]==item["release_year"]}
        candidates=(exact|possible)
        candidates={i for i in candidates if records[i]["category"]==category and compatible(ids,known[i])}
        row["matches"]=[{"id":i,"title":records[i]["title"],"release_year":records[i]["release_year"]} for i in sorted(candidates)[:50]]
        row["match_count"]=len(candidates);row["batch_link"]=None;row["warning"]=""
        link=row.get("link_id")
        # Exact IDs may link automatically, but conflicting IDs never do.
        if not row.get("decision") and len(exact)==1 and exact<=candidates:link=next(iter(exact))
        if link is not None and link not in candidates:
            link=None;row.pop("decision",None);row.pop("decided",None)
        row["link_id"]=link
        row["link_status"]=records[link]["status"] if link is not None else None
        duplicate=row["origin"] in seen
        unresolved=category not in CATEGORIES
        if link is not None:
            old=collections.get(link,{"locations":[],"identifiers":[]})
            missing=bool(set(row["collection"]["locations"])-set(old["locations"]) or ids-known[link])
            duplicate=duplicate or not missing
        if not duplicate and not unresolved and link is None and not candidates and not row.get("decision"):
            # Consolidate same-title entries across stores only with compatible
            # explicit IDs and equal years. Editions are never stripped from names.
            matches={batch_keys[key] for key in ids if key in batch_keys}
            if not matches:matches={batch[(category,name,item["release_year"])] for name in names if (category,name,item["release_year"]) in batch}
            if len(matches)==1:
                previous=next(iter(matches))
                if compatible(ids,batch_ids[previous]):
                    if item["status"]==session["rows"][previous]["fields"]["status"]:row["batch_link"]=previous
                    else:row["warning"]="The same title has different statuses. Choose a common status to combine stores, or select this row to add separately."
        row["state"]="duplicate" if duplicate else "unresolved" if unresolved else "link" if link is not None or row["batch_link"] is not None else "review" if (candidates or exact or row["warning"]) and not row.get("decision") else "new"
        if row["state"]!="link":counts["duplicates" if duplicate else "review" if row["state"] in ("review","unresolved") else "new"]+=1
        if row["state"]=="review":counts["probable"]+=1
        categories[category or "unassigned"]=categories.get(category or "unassigned",0)+1
        if not row.get("decided"):row["include"]=row["state"] in ("new","link")
        if duplicate or unresolved:row["include"]=False
        if row["include"]:
            counts["selected"]+=1
            if row["state"]=="link":counts["links"]+=1
            seen.add(row["origin"])
            if link is None and row["batch_link"] is None:
                batch_ids[index]=set(ids)
                for name in names:batch[(category,name,item["release_year"])]=index
                for key in ids:batch_keys[key]=index
            elif row["batch_link"] is not None:
                batch_ids[row["batch_link"]].update(ids)
                for key in ids:batch_keys[key]=row["batch_link"]
    session["counts"],session["categories"]=counts,categories
