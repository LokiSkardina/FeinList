"""Original source metadata and searchable title aliases, created on demand."""
import json
from .storage import now

HISTORY_FIELDS=("title","original_title","release_year","category","genres","description","source_provider","source_id","source_url")


def exists(connection):
    return bool(connection.execute("SELECT 1 FROM sqlite_master WHERE name='metadata_provenance' AND type='table'").fetchone())


def ensure(connection):
    connection.execute("CREATE TABLE IF NOT EXISTS metadata_provenance(item_id INTEGER NOT NULL REFERENCES library_items(id) ON DELETE CASCADE,original TEXT NOT NULL,catalog TEXT NOT NULL,created_at TEXT NOT NULL)")
    connection.execute("CREATE TABLE IF NOT EXISTS metadata_aliases(item_id INTEGER NOT NULL REFERENCES library_items(id) ON DELETE CASCADE,title TEXT NOT NULL,PRIMARY KEY(item_id,title))")
    connection.execute("CREATE INDEX IF NOT EXISTS metadata_provenance_item ON metadata_provenance(item_id)")


def record(connection,item_id,original,catalog=None):
    ensure(connection)
    connection.execute("INSERT INTO metadata_provenance VALUES (?,?,?,?)",(item_id,json.dumps(original,ensure_ascii=False),json.dumps(catalog or {},ensure_ascii=False),now()))
    for title in {original.get("title",""),original.get("original_title",""),(catalog or {}).get("title",""),(catalog or {}).get("original_title","")}-{""}:
        connection.execute("INSERT OR IGNORE INTO metadata_aliases VALUES (?,?)",(item_id,title))


def get(connection,item_id):
    if not exists(connection):return []
    result=[];seen=set()
    for row in connection.execute("SELECT original,catalog FROM metadata_provenance WHERE item_id=? ORDER BY rowid",(item_id,)):
        for payload in row:
            value=json.loads(payload)
            if not value.get("title"):continue
            marker=json.dumps({key:value.get(key) for key in HISTORY_FIELDS},sort_keys=True,ensure_ascii=False)
            if marker not in seen:result.append(value);seen.add(marker)
    return result


def portable(connection):
    result={}
    if exists(connection):
        seen={}
        for row in connection.execute("SELECT item_id,original,catalog FROM metadata_provenance ORDER BY rowid"):
            original=json.loads(row["original"])
            catalog=json.loads(row["catalog"])
            # Keep both pre-edit values and the supplying catalog in the existing
            # portable source-history format. No private URLs or queue caches.
            for value in [original,*([catalog] if catalog.get("source_provider") and catalog.get("title") else [])]:
                portable={key:value.get(key) for key in HISTORY_FIELDS}
                marker=json.dumps(portable,sort_keys=True,ensure_ascii=False)
                if marker not in seen.setdefault(row["item_id"],set()):
                    seen[row["item_id"]].add(marker)
                    result.setdefault(row["item_id"],[]).append(portable)
    return result
