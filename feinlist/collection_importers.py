"""Offline, user-mapped CSV/TSV and title lists. No network or executable exports."""

import csv
import hashlib
import io
import re

from . import collection_data
from .storage import CATEGORIES, STATUSES, ValidationError, clean_fields, now

FIELDS=("title","original_title","release_year","category","locations","source_id","status")
ENCODINGS=("auto","utf-8-sig","utf-16","utf-16-le","utf-16-be","cp1251","cp1252")
CATEGORY_NAMES={"film":"movie","movies":"movie","фильм":"movie","tv":"series","tv series":"series","сериал":"series","аниме":"anime","animation":"cartoon","animated":"cartoon","мультфильм":"cartoon","мультсериал":"cartoon","games":"game","игра":"game",**{k:k for k in CATEGORIES}}
CATEGORY_NAMES.update(tvseries="series",tvminiseries="series",tvmovie="movie")


def table(data, max_items, options=None):
    options=options or {}
    encoding=options.get("encoding","auto");delimiter=options.get("delimiter","auto")
    if encoding not in ENCODINGS or delimiter not in ("auto",",",";","\t","|"):raise ValidationError("Unsupported encoding or separator.")
    if encoding=="auto":
        encoding="utf-16" if data.startswith((b"\xff\xfe",b"\xfe\xff")) else "utf-16-le" if b"\0" in data[:512] else "utf-8-sig"
    try:content=data.decode(encoding)
    except UnicodeError:raise ValidationError("Could not read the file. Choose its encoding (UTF-8, UTF-16, Windows-1251 or Windows-1252).") from None
    if "\0" in content:raise ValidationError("The selected encoding left invalid characters. Choose another encoding.")
    if delimiter=="auto":
        try:delimiter=csv.Sniffer().sniff(content[:65536],delimiters=",;\t|").delimiter
        except csv.Error:delimiter=","  # A one-column title list is valid CSV.
    try:
        reader=csv.reader(io.StringIO(content),delimiter=delimiter,strict=True)
        headers=next(reader,[])
        if not headers or len(headers)>128 or any(len(h)>500 for h in headers):raise ValidationError("Use a CSV with a header and at most 128 columns (up to 500 characters each).")
        rows=[]
        for raw in reader:
            if not raw or not any(cell.strip() for cell in raw):continue
            if len(raw)!=len(headers):raise ValidationError(f"Row {reader.line_num} has a different number of columns. Check the separator and quotes.")
            if len(rows)>=max_items:raise ValidationError("A transfer file supports up to 20,000 works.")
            rows.append(raw)
    except csv.Error:raise ValidationError("The CSV is malformed or has an oversized field. Check its quotes and separators.") from None
    return headers,rows,{"encoding":encoding,"delimiter":delimiter,"columns":len(headers)}


def inspect(data,max_items,scope,options=None):
    headers,rows,info=table(data,max_items,options)
    folded=[value.strip().casefold().replace(" ","").replace("_","") for value in headers]
    def column(*names):return next((i for i,value in enumerate(folded) if value in names),None)
    mapping={"title":column("title","name","название"),"original_title":column("originaltitle","оригинальноеназвание"),"release_year":column("year","releaseyear","releasedate","originalreleasedate","год"),"category":column("category","type","категория","тип"),"locations":column("platformlist","source","store","platform","platforms","источник","магазин"),"source_id":None,"status":None}
    profile="Generic CSV / TSV"
    if scope=="screen" and "const" in folded and "title" in folded and "titletype" in folded:
        profile="IMDb";mapping.update(category=column("titletype"),source_id=column("const"))
    elif scope=="game" and "title" in folded and "platformlist" in folded:profile="GOG Galaxy"
    elif scope=="game" and "name" in folded and "source" in folded and any(value in folded for value in ("releasedate","completionstatus","platforms")):profile="Playnite"
    info.update(profile=profile,total=len(rows),scope=scope,recognized=profile!="Generic CSV / TSV" and len(set(folded))==len(folded))
    config={"mapping":mapping,"encoding":info["encoding"],"delimiter":info["delimiter"],"category":"game" if scope=="game" else "movie","id_type":"omdb" if profile=="IMDb" else "","location_separator":";","status_map":{}}
    return {"stage":"mapping","columns":headers,"sample":[[v[:500] for v in row] for row in rows[:5]],"info":info,"mapping":mapping,"status_values":[],"options":{"encoding":info["encoding"],"delimiter":info["delimiter"]},"config":config}


def parse(data,max_items,scope,config):
    if not isinstance(config,dict) or set(config)-{"mapping","encoding","delimiter","category","id_type","status_map","location_separator"}:raise ValidationError("Invalid column mapping.")
    headers,raw,info=table(data,max_items,config)
    mapping=config.get("mapping",{})
    if not isinstance(mapping,dict) or set(mapping)-set(FIELDS) or any(v is not None and (type(v) is not int or not 0<=v<len(headers)) for v in mapping.values()):raise ValidationError("Invalid mapped column.")
    if mapping.get("title") is None:raise ValidationError("Choose a title column.")
    default="game" if scope=="game" else config.get("category","movie")
    if default not in CATEGORIES or (scope=="screen" and default=="game"):raise ValidationError("Choose a Screen category.")
    provider=config.get("id_type","")
    status_map=config.get("status_map",{})
    if not isinstance(status_map,dict) or len(status_map)>200 or any(not isinstance(k,str) or len(k)>500 or v is not None and v not in STATUSES for k,v in status_map.items()):raise ValidationError("Invalid status meanings.")
    separator=config.get("location_separator",";")
    if separator not in (";",",","|","\n"):raise ValidationError("Choose a store/platform list separator.")
    stamp=now();result=[];digest=hashlib.sha256(data).hexdigest()
    for index,values in enumerate(raw):
        def get(field):return values[mapping[field]].strip() if mapping.get(field) is not None else ""
        try:
            category="game" if scope=="game" else CATEGORY_NAMES.get(get("category").casefold(),default if not get("category") else None)
            if scope=="screen" and category=="game":category=None
            year=get("release_year")
            years=re.findall(r"(?<![0-9])(?:18|19|20|21)[0-9]{2}(?![0-9])",year)
            if year and not years:raise ValidationError("Cannot read the release year.")
            status=get("status")
            if status and status not in status_map:raise ValidationError("Assign a meaning or No status to every value in the status column.")
            fields=clean_fields({"title":get("title"),"original_title":get("original_title"),"release_year":int(years[0]) if years else None,"status":status_map.get(status),"source_provider":"collection_csv","source_id":f"file:{digest}:row:{index}","description":"","genres":[],"cover_mode":"auto"},partial=True)
            fields=clean_fields({**fields,"category":category or default})
            fields["category"]=category
            if fields["status"]=="played" and category!="game":raise ValidationError("Played is available only for games.")
            links={"locations":collection_data.locations(get("locations"),separator) if scope=="game" else [],"identifiers":[]}
            if get("source_id"):
                if not provider:raise ValidationError("Choose the external ID type or leave that column unmapped.")
                p,key=collection_data.identity(provider,get("source_id"),category)
                links["identifiers"].append({"provider":p,"source_id":key})
        except ValidationError as error:raise ValidationError(f"Row {index+2}: {error}") from None
        original=dict(fields)
        english=next((values[i].strip() for i,h in enumerate(headers) if h.strip().casefold() in ('english title','english_title') and values[i].strip()),'')
        fields['title']=clean_fields({'title':english or fields['original_title'] or fields['title']},partial=True)['title']
        entry=row(fields,hashlib.sha256(f"csv\0{digest}\0{index}".encode()).hexdigest(),stamp,links)
        entry['source_history']=[original]
        result.append(entry)
    return result,info


def status_values(data,max_items,options,column):
    headers,rows,_=table(data,max_items,options)
    if type(column) is not int or not 0<=column<len(headers):raise ValidationError("Choose a status column.")
    values=sorted({r[column].strip() for r in rows}-{ "" })
    if len(values)>200 or any(len(v)>500 for v in values):raise ValidationError("This column has too many different values to be a status column.")
    return values


def row(fields,origin,stamp,links=None):
    return {"fields":fields,"origin":origin,"created_at":stamp,"updated_at":stamp,"manual_edits":[],"cover_file":None,"cover_asset":None,"include":True,"collection":links or {"locations":[],"identifiers":[]}}


def titles(text,max_items):
    if not isinstance(text,str) or len(text.encode("utf-8"))>4*1024*1024:raise ValidationError("The title list is too large.")
    lines=[value.strip() for value in text.splitlines() if value.strip()]
    if not lines:raise ValidationError("Enter at least one game title.")
    if len(lines)>max_items:raise ValidationError("A transfer supports up to 20,000 works.")
    stamp=now();result=[]
    for title in lines:
        fields=clean_fields({"category":"game","title":title,"status":None})
        origin=hashlib.sha256(("game_titles\0"+title.casefold()).encode()).hexdigest()
        result.append(row(fields,origin,stamp))
    return result
