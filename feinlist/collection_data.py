"""Portable ownership and explicit external IDs, separate from work metadata."""

import ast
import re

from . import game_sources
from .storage import ValidationError


def identity(provider, value, category):
    if not isinstance(provider,str) or not isinstance(value, str):raise ValidationError("Invalid external ID.")
    value=value.strip()
    if provider in ("steam", "rawg") and category=="game":return game_sources.identity(provider,value)
    patterns={"omdb":r"tt[0-9]{7,10}","tmdb":r"(?:movie|tv):[1-9][0-9]{0,11}","tvmaze":r"[1-9][0-9]{0,11}"}
    if category=="game" or provider not in patterns or not re.fullmatch(patterns[provider],value):
        raise ValidationError("The external ID does not match its selected type and category.")
    return provider,value


def locations(value, separator=";"):
    if not value:return []
    if isinstance(value,str):
        if len(value)>8000:raise ValidationError("The store/platform list is too long.")
        if value.strip().startswith("["):
            try:value=ast.literal_eval(value)
            except (ValueError,SyntaxError,RecursionError):raise ValidationError("Invalid store/platform list.") from None
        else:value=value.split(separator)
    if not isinstance(value,list) or len(value)>32:raise ValidationError("Use up to 32 stores/platforms per game.")
    aliases={"steam":"Steam","gog":"GOG","gog.com":"GOG","epic":"Epic Games","epic games":"Epic Games","epic games store":"Epic Games","xbox":"Xbox","playstation":"PlayStation","origin":"EA","ea app":"EA"}
    result={}
    for label in value:
        if not isinstance(label,str) or len(label)>200 or any(ord(c)<32 for c in label):raise ValidationError("Invalid store/platform name.")
        label=" ".join(label.split())
        if label:result.setdefault(label.casefold(),aliases.get(label.casefold(),label))
    return list(result.values())


def clean(value, category, *, legacy_transfer=False):
    """Validate links; backups may contain valid links left by older category edits."""
    if value is None:return {"locations":[],"identifiers":[]}
    if not isinstance(value,dict) or set(value)-{"locations","identifiers"}:raise ValidationError("Invalid collection links.")
    labels=locations(value.get("locations",[]))
    ids=value.get("identifiers",[])
    if not isinstance(ids,list) or len(ids)>32 or (labels and category!="game" and not legacy_transfer):raise ValidationError("Invalid collection links.")
    result=[]
    for entry in ids:
        if not isinstance(entry,dict) or set(entry)!={"provider","source_id"}:raise ValidationError("Invalid external ID.")
        link_category = category
        if legacy_transfer:
            link_category = "game" if entry["provider"] in ("steam", "rawg") else "movie"
        provider,key=identity(entry["provider"],entry["source_id"],link_category)
        if (link_category == "game") != (category == "game"):
            continue
        if {"provider":provider,"source_id":key} not in result:result.append({"provider":provider,"source_id":key})
    return {"locations":labels if category=="game" else [],"identifiers":result}


def read(connection,item_id=None):
    if not connection.execute("SELECT 1 FROM sqlite_master WHERE name='collection_data' AND type='table'").fetchone():return {}
    result={}
    query="SELECT item_id,kind,provider,value FROM collection_data"
    if item_id is not None:query+=" WHERE item_id=?"
    for row in connection.execute(query+" ORDER BY item_id,kind,provider,value",() if item_id is None else (item_id,)):
        data=result.setdefault(row["item_id"],{"locations":[],"identifiers":[]})
        if row["kind"]=="location":data["locations"].append(row["value"])
        else:data["identifiers"].append({"provider":row["provider"],"source_id":row["value"]})
    return result


def index(connection, records=None):
    result={}
    for row in connection.execute("SELECT id,source_provider,source_id FROM library_items WHERE source_id IS NOT NULL"):
        result.setdefault((row["source_provider"],row["source_id"]),set()).add(row["id"])
    for key,ids in game_sources.index(connection).items():result.setdefault(key,set()).update(ids)
    for item_id,data in (read(connection) if records is None else records).items():
        for source in data["identifiers"]:result.setdefault((source["provider"],source["source_id"]),set()).add(item_id)
    return result


def attach(connection,item_id,value,owners=None):
    category=connection.execute("SELECT category FROM library_items WHERE id=?",(item_id,)).fetchone()[0]
    data=clean(value,category)
    if not any(data.values()):return
    owners=(index(connection) if data["identifiers"] else {}) if owners is None else owners
    for source in data["identifiers"]:
        if owners.get((source["provider"],source["source_id"]),set())-{item_id}:raise ValidationError("This external ID belongs to another work. Refresh the preview.")
    connection.execute("CREATE TABLE IF NOT EXISTS collection_data (item_id INTEGER NOT NULL REFERENCES library_items(id) ON DELETE CASCADE,kind TEXT NOT NULL,provider TEXT NOT NULL,value TEXT NOT NULL,PRIMARY KEY(item_id,kind,provider,value))")
    for label in data["locations"]:connection.execute("INSERT OR IGNORE INTO collection_data VALUES (?,'location','',?)",(item_id,label))
    for source in data["identifiers"]:
        connection.execute("INSERT OR IGNORE INTO collection_data VALUES (?,'id',?,?)",(item_id,source["provider"],source["source_id"]))
        owners.setdefault((source["provider"],source["source_id"]),set()).add(item_id)
        if source["provider"] in ("steam","rawg"):game_sources.attach(connection,item_id,source["provider"],source["source_id"])
