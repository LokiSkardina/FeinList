"""The authoritative local library. Each operation owns its SQLite connection."""

import json
import sqlite3
import unicodedata
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from pathlib import Path
from functools import lru_cache
from uuid import uuid4

from . import posters

SCHEMA_VERSION = 5
CATEGORIES = ("movie", "series", "anime", "cartoon", "game")
STATUSES = ("played", "in_progress", "completed", "paused", "dropped")
EDITABLE_FIELDS = {
    "category", "title", "original_title", "release_year", "genres", "description",
    "status", "source_provider", "source_id", "source_url", "cover_path", "cover_mode",
}
LEGACY_COLUMNS = {"id", "title", "category", "year", "status", "description", "cover_path", "created_at"}
SCHEMA = """
    CREATE TABLE library_items (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        category TEXT NOT NULL CHECK(category IN ('movie','series','anime','cartoon','game')),
        title TEXT NOT NULL,
        original_title TEXT NOT NULL DEFAULT '',
        release_year INTEGER,
        genres TEXT NOT NULL DEFAULT '[]',
        description TEXT NOT NULL DEFAULT '',
        status TEXT CHECK(status IS NULL OR status IN ('completed','in_progress','paused','dropped') OR (status = 'played' AND category = 'game')),
        source_provider TEXT,
        source_id TEXT,
        source_url TEXT,
        cover_path TEXT,
        cover_mode TEXT NOT NULL DEFAULT 'auto' CHECK(cover_mode IN ('auto','user','none')),
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )
"""


class LibraryError(Exception):
    pass


class ValidationError(LibraryError):
    pass


class RecordNotFound(LibraryError):
    pass


class DuplicateWarning(LibraryError):
    def __init__(self, items):
        super().__init__("A similar work is already in your collection. Check its title, year and category.")
        self.items = items


class ImportConflict(DuplicateWarning):
    def __init__(self, items, *, exact=False):
        super().__init__(items)
        self.exact = exact
        self.args = ("This work is already in your library." if exact else "A similar record was found. You can link it while preserving your changes.",)


def _create_manual_edits(connection, *, legacy=False):
    connection.execute("CREATE TABLE manual_edits (item_id INTEGER NOT NULL REFERENCES library_items(id) ON DELETE CASCADE, field TEXT NOT NULL, PRIMARY KEY(item_id, field))")
    if legacy:
        # Old versions did not track an intentional clearing of descriptions.
        # Conservatively preserve blank descriptions of pre-existing records.
        connection.execute("INSERT INTO manual_edits SELECT id, 'description' FROM library_items WHERE description = ''")


@lru_cache(maxsize=32768)
def _normalize_title(value: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", value).casefold().replace("ё", "е").split())


def normalize_title(value: str) -> str:
    # Bound retained text as well as entry count; arbitrary search input is not cached.
    return _normalize_title(value) if len(value) <= 1000 else _normalize_title.__wrapped__(value)


def compare_titles(a, b):
    left, right = normalize_title(a), normalize_title(b)
    return (left > right) - (left < right)


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def connect(path: Path) -> sqlite3.Connection:
    connection = sqlite3.connect(path, timeout=3)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    connection.create_function("normalize_title", 1, normalize_title, deterministic=True)
    connection.create_collation("TITLE_RU", compare_titles)
    return connection


def initialize_library(path: Path) -> None:
    """Create once, or migrate the original schema atomically after a backup.

    No demo records are inserted. Unknown/future schemas are left intact.
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(connect(path)) as connection:
        version = connection.execute("PRAGMA user_version").fetchone()[0]
        if version > SCHEMA_VERSION:
            raise LibraryError("This library was created by a newer FeinList version. Open it with that version.")
        columns = {row["name"] for row in connection.execute("PRAGMA table_info(library_items)")}
        if version == SCHEMA_VERSION:
            if columns != EDITABLE_FIELDS | {"id", "created_at", "updated_at"}:
                raise LibraryError("The library structure is damaged or changed. The database was left unchanged.")
            if {row["name"] for row in connection.execute("PRAGMA table_info(manual_edits)")} != {"item_id","field"}:
                raise LibraryError("Manual edit markers are unavailable. The database was left unchanged.")
            return
        if version in (2, 3, 4):
            expected = (EDITABLE_FIELDS - ({"cover_mode"} if version == 2 else set())) | {"id", "created_at", "updated_at"}
            if columns != expected:
                raise LibraryError("Unknown library structure. Migration was canceled without changing records.")
            if version == 4 and {row["name"] for row in connection.execute("PRAGMA table_info(manual_edits)")} != {"item_id", "field"}:
                raise LibraryError("Manual edit markers are unavailable. The database was left unchanged.")
            _backup_schema(connection, path, version)
            # Rebuild only the parent table with foreign keys temporarily disabled.
            # Child tables, IDs, manual markers and import/matching history survive.
            connection.execute("PRAGMA foreign_keys = OFF")
            try:
                with connection:
                    connection.execute("BEGIN IMMEDIATE")
                    sequence = connection.execute("SELECT seq FROM sqlite_sequence WHERE name='library_items'").fetchone()
                    if version == 2:
                        connection.execute("ALTER TABLE library_items ADD COLUMN cover_mode TEXT NOT NULL DEFAULT 'auto'")
                        connection.execute("UPDATE library_items SET cover_mode = 'user' WHERE replace(cover_path, ?, '/') LIKE '.data/covers/%'", ("\\",))
                    names = sorted(EDITABLE_FIELDS | {"id", "created_at", "updated_at"})
                    connection.execute(SCHEMA.replace("CREATE TABLE library_items", "CREATE TABLE library_items_v5", 1))
                    connection.execute("INSERT INTO library_items_v5 ("+",".join(names)+") SELECT "+",".join(names)+" FROM library_items")
                    connection.execute("DROP TABLE library_items")
                    connection.execute("ALTER TABLE library_items_v5 RENAME TO library_items")
                    if sequence:
                        connection.execute("UPDATE sqlite_sequence SET seq=max(seq,?) WHERE name='library_items'", (sequence[0],))
                    connection.execute("CREATE INDEX library_category_status ON library_items(category, status)")
                    connection.execute("CREATE INDEX library_source ON library_items(source_provider, source_id, category)")
                    if version < 4:_create_manual_edits(connection, legacy=True)
                    if connection.execute("PRAGMA foreign_key_check").fetchone():
                        raise LibraryError("Could not verify library relationships. Migration was canceled.")
                    connection.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
            finally:
                connection.execute("PRAGMA foreign_keys = ON")
            return
        if columns and columns != LEGACY_COLUMNS:
            raise LibraryError("Unknown library structure. Automatic changes were canceled; data was preserved.")

        if columns:
            _backup_schema(connection, path, 1)

        with connection:
            connection.execute("BEGIN IMMEDIATE")
            if columns:
                connection.execute(SCHEMA.replace("CREATE TABLE library_items", "CREATE TABLE library_items_v2", 1))
                category_map = {"films": "movie", "series": "series", "anime": "anime", "animation": "cartoon", "games": "game"}
                status_map = {None: None, "completed": "completed", "progress": "in_progress", "later": "paused", "dropped": "dropped"}
                for row in connection.execute("SELECT * FROM library_items").fetchall():
                    if row["category"] not in category_map or row["status"] not in status_map:
                        raise LibraryError("The old library contains an unknown category or status. Migration was canceled without losing records.")
                    created = row["created_at"] or now()
                    connection.execute("""
                        INSERT INTO library_items_v2
                        (id, category, title, release_year, status, description, cover_path, created_at, updated_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """, (row["id"], category_map[row["category"]], row["title"], row["year"], status_map[row["status"]], row["description"] or "", row["cover_path"], created, created))
                old_count = connection.execute("SELECT count(*) FROM library_items").fetchone()[0]
                new_count = connection.execute("SELECT count(*) FROM library_items_v2").fetchone()[0]
                if old_count != new_count:
                    raise LibraryError("Could not verify the transferred records. Migration was canceled.")
                connection.execute("DROP TABLE library_items")
                connection.execute("ALTER TABLE library_items_v2 RENAME TO library_items")
            else:
                connection.execute(SCHEMA)
            connection.execute("CREATE INDEX library_category_status ON library_items(category, status)")
            connection.execute("CREATE INDEX library_source ON library_items(source_provider, source_id, category)")
            _create_manual_edits(connection, legacy=bool(columns))
            connection.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")


def _backup_schema(connection, path, version):
    backup_dir = path.parent / "migrations"
    backup_dir.mkdir(parents=True, exist_ok=True)
    backup = backup_dir / f"library-v{version}-{datetime.now(timezone.utc):%Y%m%dT%H%M%S}-{uuid4().hex[:8]}.sqlite3"
    with closing(sqlite3.connect(backup)) as target:
        connection.backup(target)


def serialize(row) -> dict:
    item = dict(row)
    try:
        item["genres"] = json.loads(item["genres"])
    except (TypeError, ValueError):
        item["genres"] = []
    return item


def record_id(value) -> int:
    if isinstance(value, bool) or not str(value).isdecimal() or int(value) <= 0:
        raise ValidationError("Invalid record ID.")
    return int(value)


def clean_fields(data: dict, *, partial=False) -> dict:
    if not isinstance(data, dict) or set(data) - EDITABLE_FIELDS:
        raise ValidationError("The form contains unknown fields.")
    result = dict(data)
    if not partial:
        result = {"original_title": "", "release_year": None, "genres": [], "description": "", "status": None,
                  "source_provider": None, "source_id": None, "source_url": None, "cover_path": None, "cover_mode": "auto", **result}
    if "cover_mode" in result and result["cover_mode"] not in ("auto", "user", "none"):
        raise ValidationError("Invalid cover mode.")
    if result.get("cover_mode") == "none":
        result["cover_path"] = None
    if not partial or "title" in result:
        title = result.get("title")
        if not isinstance(title, str) or not title.strip() or len(title) > 500:
            raise ValidationError("Enter a title between 1 and 500 characters.")
        result["title"] = " ".join(title.split())
    if (not partial or "category" in result) and result.get("category") not in CATEGORIES:
        raise ValidationError("Choose a work category.")
    if "status" in result:
        result["status"] = result["status"] or None
        if result["status"] is not None and result["status"] not in STATUSES:
            raise ValidationError("Choose one of the available statuses.")
    if result.get("status") == "played" and "category" in result and result["category"] != "game":
        raise ValidationError("Played is available only for games. Choose another status before changing category.")
    if "release_year" in result:
        year = result["release_year"]
        if year in (None, ""):
            result["release_year"] = None
        elif isinstance(year, bool) or not str(year).isdecimal() or not 1800 <= int(year) <= 2100:
            raise ValidationError("Enter a year from 1800 to 2100 or leave it blank.")
        else:
            result["release_year"] = int(year)
    for field in ("original_title", "description", "source_provider", "source_id", "source_url", "cover_path"):
        if field not in result:
            continue
        value = result[field]
        if field == "source_id" and isinstance(value, int) and not isinstance(value, bool):
            value = str(value)
        if value is not None and (not isinstance(value, str) or len(value) > 30000):
            raise ValidationError("Invalid text field.")
        result[field] = (value or "") if field in ("original_title", "description") else (value.strip() or None) if value else None
    if "genres" in result:
        genres = result["genres"] or []
        if not isinstance(genres, list) or any(not isinstance(genre, str) or len(genre) > 200 for genre in genres):
            raise ValidationError("Genres must be a list of names.")
        result["genres"] = [genre.strip() for genre in genres if genre.strip()]
    return result


class LibraryStore:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.cover_preference = lambda: "official"

    @contextmanager
    def _connection(self, *, write=False):
        with closing(connect(self.path)) as connection, connection:
            connection.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield connection

    def initialize(self):
        previous_version=None
        if self.path.exists():
            with closing(connect(self.path)) as connection:previous_version=connection.execute('PRAGMA user_version').fetchone()[0]
        initialize_library(self.path)
        with closing(connect(self.path)) as connection:
            posters.initialize(connection,(lambda:_backup_schema(connection,self.path,"5-posters")) if previous_version==SCHEMA_VERSION else None)

    @staticmethod
    def _get(connection, item_id):
        row = connection.execute("SELECT * FROM library_items WHERE id = ?", (record_id(item_id),)).fetchone()
        if row is None:
            raise RecordNotFound("This record is no longer available. Refresh the library.")
        return serialize(row)

    @staticmethod
    def _duplicates(connection, item, exclude_id=None):
        clauses = ["(normalize_title(title) = ? AND (release_year IS ? OR release_year IS NULL OR ? IS NULL) AND category = ?)"]
        params = [normalize_title(item["title"]), item.get("release_year"), item.get("release_year"), item["category"]]
        if item.get("source_provider") and item.get("source_id"):
            clauses.append("(source_provider = ? AND source_id = ? AND category = ?)")
            params.extend((item["source_provider"], item["source_id"], item["category"]))
        sql = "SELECT * FROM library_items WHERE (" + " OR ".join(clauses) + ")"
        if exclude_id is not None:
            sql += " AND id <> ?"
            params.append(exclude_id)
        result = [serialize(row) for row in connection.execute(sql, params)]
        if item["category"] == "game" and item.get("source_provider") and item.get("source_id"):
            from . import game_sources
            known = game_sources.owners(connection, item["source_provider"], item["source_id"]) - {exclude_id}
            result.extend(LibraryStore._get(connection, item_id) for item_id in known - {row["id"] for row in result})
        return result

    def get_library(self, filters=None):
        filters = filters or {}
        if not isinstance(filters, dict):
            raise ValidationError("Invalid search parameters.")
        selected = filters.get("category")
        clauses, params = [], []
        if selected == "screen":
            clauses.append("category <> ?")
            params.append("game")
        elif selected is not None:
            if selected not in CATEGORIES:
                raise ValidationError("Unknown category.")
            clauses.append("category = ?")
            params.append(selected)
        scope_where = " WHERE " + " AND ".join(clauses) if clauses else ""
        scope_params = list(params)
        status = filters.get("status", "all")
        if status != "all":
            if status not in (*STATUSES, None, ""):
                raise ValidationError("Unknown status.")
            clauses.append("status IS ?")
            params.append(status or None)
        query = filters.get("query", "")
        if not isinstance(query, str):
            raise ValidationError("The search query must be text.")
        if normalize_title(query):
            clauses.append("instr(normalize_title(title || ' ' || original_title), ?) > 0")
            params.append(normalize_title(query))
        where = " WHERE " + " AND ".join(clauses) if clauses else ""
        orders = {
            "added": "created_at DESC, id DESC",
            "title": "title COLLATE TITLE_RU ASC, id DESC",
            "newest": "release_year IS NULL, release_year DESC, id DESC",
            "oldest": "release_year IS NULL, release_year ASC, id DESC",
        }
        order = orders.get(filters.get("sort", "added"))
        if order is None:
            raise ValidationError("Unknown sort order.")
        summary = filters.get("summary") is True
        fields = "id,title,category,release_year,status,source_provider,source_id,source_url,cover_path,cover_mode,updated_at" if summary else "*"
        sql = "SELECT " + fields + " FROM library_items" + where + " ORDER BY " + order
        limit = filters.get("limit")
        item_params = list(params)
        if limit is not None:
            if not isinstance(limit, int) or isinstance(limit, bool) or not 1 <= limit <= 500:
                raise ValidationError("Invalid record limit.")
            sql += " LIMIT ?"
            item_params.append(limit)
        with self._connection() as connection:
            # A catalog title can replace an imported title only after review.
            # Retain local search by the original source titles as well.
            if normalize_title(query) and connection.execute("SELECT 1 FROM sqlite_master WHERE name='metadata_aliases' AND type='table'").fetchone():
                original="instr(normalize_title(title || ' ' || original_title), ?) > 0"
                extended="("+original+" OR id IN (SELECT item_id FROM metadata_aliases WHERE instr(normalize_title(title), ?) > 0))"
                sql=sql.replace(original,extended);where=where.replace(original,extended)
                item_params.insert(len(params),normalize_title(query));params.append(normalize_title(query))
            items = [dict(row) if summary else serialize(row) for row in connection.execute(sql, item_params)]
            total = connection.execute("SELECT count(*) FROM library_items" + where, params).fetchone()[0]
            scope_total = total if where == scope_where else connection.execute("SELECT count(*) FROM library_items" + scope_where, scope_params).fetchone()[0]
            library_total = scope_total if not scope_where else connection.execute("SELECT count(*) FROM library_items").fetchone()[0]
            result = {"items": items, "total": total, "scope_total": scope_total, "library_total": library_total}
            if filters.get("section_totals") is True:
                games_total = connection.execute("SELECT count(*) FROM library_items WHERE category = 'game'").fetchone()[0]
                result["section_totals"] = {"screen": library_total - games_total, "games": games_total}
            return result

    def get_item(self, item_id):
        with self._connection() as connection:
            return self._get(connection, item_id)

    def add_item(self, data, allow_duplicate=False):
        item = clean_fields(data)
        with self._connection(write=True) as connection:
            duplicates = self._duplicates(connection, item)
            if duplicates and allow_duplicate is not True:
                raise DuplicateWarning(duplicates)
            stamp = now()
            fields = list(item)
            values = [json.dumps(item[field], ensure_ascii=False) if field == "genres" else item[field] for field in fields]
            sql = "INSERT INTO library_items (" + ", ".join(fields) + ", created_at, updated_at) VALUES (" + ", ".join("?" for _ in range(len(fields) + 2)) + ")"
            cursor = connection.execute(sql, [*values, stamp, stamp])
            for field in {"title","original_title","description","genres","release_year"} & data.keys():
                connection.execute("INSERT INTO manual_edits VALUES (?,?)", (cursor.lastrowid,field))
            saved=self._get(connection,cursor.lastrowid)
            if saved["cover_path"] or saved["cover_mode"]=="none":
                cover=posters.record(connection,saved,{"cover_path":saved["cover_path"],"cover_mode":saved["cover_mode"]},self.cover_preference())
                connection.execute("UPDATE library_items SET cover_path=?,cover_mode=? WHERE id=?",(cover["cover_path"],cover["cover_mode"],saved["id"]))
            return self._get(connection, cursor.lastrowid)

    def update_item(self, item_id, changes, allow_duplicate=False):
        item_id = record_id(item_id)
        patch = clean_fields(changes, partial=True)
        with self._connection(write=True) as connection:
            existing = self._get(connection, item_id)
            category = patch.get("category", existing["category"])
            if (category == "game") != (existing["category"] == "game"):
                from . import collection_data, game_sources

                links = collection_data.read(connection, item_id).get(item_id)
                try:
                    collection_data.clean(links, category)
                except ValidationError:
                    raise ValidationError("This work has collection links that belong to its current category. Keep it in that category to preserve them.") from None
                if category != "game" and game_sources.read(connection, item_id):
                    raise ValidationError("This work is linked to a game catalog and must stay in Games to preserve that link.")
            # Future catalog metadata cannot replace a manual cover or undo an
            # explicit removal. Only an explicit cover-mode operation may do so.
            if "cover_path" in patch and "cover_mode" not in patch and existing["cover_mode"] in ("user", "none"):
                patch.pop("cover_path")
            patch=posters.record(connection,existing,patch,self.cover_preference())
            item = {**existing, **patch}
            if item["status"] == "played" and item["category"] != "game":
                raise ValidationError("Played is available only for games. Choose another status before changing category.")
            # A status-only change must never introduce a duplicate warning.
            if {"title", "release_year", "category", "source_provider", "source_id"} & patch.keys():
                duplicates = self._duplicates(connection, item, item_id)
                if duplicates and allow_duplicate is not True:
                    raise DuplicateWarning(duplicates)
            if not patch:
                return existing
            fields = list(patch)
            values = [json.dumps(patch[field], ensure_ascii=False) if field == "genres" else patch[field] for field in fields]
            sql = "UPDATE library_items SET " + ", ".join(field + " = ?" for field in fields) + ", updated_at = ? WHERE id = ?"
            connection.execute(sql, [*values, now(), item_id])
            for field in {"title","original_title","description","genres","release_year"} & patch.keys():
                if patch[field] != existing[field] or not patch[field]:
                    connection.execute("INSERT OR IGNORE INTO manual_edits VALUES (?,?)",(item_id,field))
            if {"source_provider","source_id","source_url"}&patch.keys():
                connection.execute("INSERT OR IGNORE INTO manual_edits VALUES (?,'source')",(item_id,))
            return self._get(connection, item_id)

    def _import_target(self, connection, item, link_id=None):
        exact = [serialize(row) for row in connection.execute("SELECT * FROM library_items WHERE source_provider=? AND source_id=?",(item["source_provider"],item["source_id"]))]
        if item["category"] == "game":
            from . import game_sources
            known = game_sources.owners(connection, item["source_provider"], item["source_id"])
            exact = [self._get(connection, item_id) for item_id in sorted(known)]
        if exact:
            raise ImportConflict(exact,exact=True)
        aliases = {normalize_title(item["title"]),normalize_title(item["original_title"])} - {""}
        candidates = []
        for row in connection.execute("SELECT * FROM library_items WHERE category=? AND (release_year IS ? OR release_year IS NULL OR ? IS NULL)",(item["category"],item["release_year"],item["release_year"])):
            candidate = serialize(row)
            if aliases & {normalize_title(candidate["title"]),normalize_title(candidate["original_title"])}:
                candidates.append(candidate)
        if link_id is None:
            if candidates: raise ImportConflict(candidates)
            return None
        link_id = record_id(link_id)
        target = next((row for row in candidates if row["id"] == link_id),None)
        if target is None or (item["category"] != "game" and (target["source_provider"] or target["source_id"])):
            raise ValidationError("Choose a matching manual work or game to link. Refresh the results.")
        return target

    def check_import(self, data, link_id=None):
        item = clean_fields(data)
        if not item["source_provider"] or not item["source_id"]:
            raise ValidationError("The source identifier is missing.")
        with self._connection() as connection:
            target = self._import_target(connection,item,link_id)
            return target is None or (target["cover_mode"] == "auto" and not target["cover_path"])

    def import_item(self, data, link_id=None):
        item = clean_fields(data)
        if not item["source_provider"] or not item["source_id"]:
            raise ValidationError("The source identifier is missing.")
        with self._connection(write=True) as connection:
            target = self._import_target(connection,item,link_id)
            if target:
                locked = {row[0] for row in connection.execute("SELECT field FROM manual_edits WHERE item_id=?",(target["id"],))}
                patch = {key:item[key] for key in ("original_title","release_year","description","genres") if not target[key] and key not in locked and item[key]}
                if item["category"] == "game":
                    from . import game_sources
                    game_sources.attach(connection, target["id"], item["source_provider"], item["source_id"])
                if item["category"] != "game" or (not target["source_provider"] and not target["source_id"]):
                    patch.update({key:item[key] for key in ("source_provider","source_id","source_url")})
                if target["cover_mode"] == "auto" and not target["cover_path"] and item["cover_path"]:
                    patch["cover_path"] = item["cover_path"]
                patch=posters.record(connection,target,patch,self.cover_preference())
                values = [json.dumps(value,ensure_ascii=False) if key == "genres" else value for key,value in patch.items()]
                if patch:connection.execute("UPDATE library_items SET " + ",".join(key+"=?" for key in patch) + ",updated_at=? WHERE id=?",[*values,now(),target["id"]])
                return self._get(connection,target["id"])
            stamp = now()
            values = [json.dumps(value,ensure_ascii=False) if key == "genres" else value for key,value in item.items()]
            cursor = connection.execute("INSERT INTO library_items ("+",".join(item)+",created_at,updated_at) VALUES ("+",".join("?" for _ in range(len(item)+2))+")",[*values,stamp,stamp])
            saved=self._get(connection,cursor.lastrowid)
            if saved["cover_path"]:
                patch=posters.record(connection,saved,{"cover_path":saved["cover_path"]},self.cover_preference())
                connection.execute("UPDATE library_items SET cover_path=?,cover_mode=? WHERE id=?",(patch["cover_path"],patch["cover_mode"],saved["id"]))
            return self._get(connection,cursor.lastrowid)

    def attach_catalog_cover(self,item_id,cover_path,*,expected_path=None):
        with self._connection(write=True) as connection:
            current = self._get(connection,item_id)
            if current["cover_mode"] == "auto" and current["cover_path"] == expected_path:
                patch=posters.record(connection,current,{"cover_path":cover_path,"cover_mode":"auto"},self.cover_preference())
                connection.execute("UPDATE library_items SET cover_path=?,cover_mode=?,updated_at=? WHERE id=?",(patch["cover_path"],patch["cover_mode"],now(),current["id"]))
            return self._get(connection,item_id)

    def delete_item(self, item_id):
        with self._connection(write=True) as connection:
            item = self._get(connection, item_id)
            connection.execute("DELETE FROM library_items WHERE id = ?", (item["id"],))
            # Cover files are retained, including when shared by other records.
            return {"id": item["id"]}
