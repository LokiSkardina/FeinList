"""Atomic collection actions on explicitly selected, versioned library records."""
import json
from collections import Counter, defaultdict

from .storage import ValidationError, clean_fields, normalize_title, now

SCREEN = {"movie", "series", "anime", "cartoon"}
EXPECTED = {"id", "updated_at", "cover_path", "cover_mode"}
FIELDS = "id,updated_at,cover_path,cover_mode,category,status,title,release_year,source_provider,source_id"
SELECTED = "SELECT value FROM json_each(?)"


class CollectionActions:
    def __init__(self, store):self.store = store

    @staticmethod
    def _selection(selection):
        if not isinstance(selection,list) or not 1 <= len(selection) <= 20000:
            raise ValidationError("Select between 1 and 20,000 items.")
        ids=[]
        for item in selection:
            if not isinstance(item,dict) or set(item)!=EXPECTED:
                raise ValidationError("The selection is incomplete. Refresh the library and select the items again.")
            if type(item["id"]) is not int or not 0 < item["id"] <= 9223372036854775807:
                raise ValidationError("Invalid selected record ID.")
            if not isinstance(item["updated_at"],str) or not 1 <= len(item["updated_at"]) <= 100:
                raise ValidationError("The selection has no saved revision. Refresh the library.")
            ids.append(item["id"])
        if len(set(ids))!=len(ids):raise ValidationError("The selection contains repeated record IDs.")
        return json.dumps(ids,separators=(",",":"))

    @staticmethod
    def _current(connection, selection, encoded):
        rows=[dict(row) for row in connection.execute(f"SELECT {FIELDS} FROM library_items WHERE id IN ({SELECTED})",(encoded,))]
        expected={row["id"]:row for row in selection}
        if len(rows)!=len(selection) or any(any(row[field]!=expected[row["id"]][field] for field in EXPECTED) for row in rows):
            raise ValidationError("Some selected items changed or were removed. Nothing was changed. Refresh the library and select them again.")
        return rows

    @staticmethod
    def _category_conflict(connection, rows, encoded, target):
        # One read, then linear grouping; no duplicate query for each selected row.
        future=connection.execute(f"SELECT id,title,release_year,source_provider,source_id FROM library_items WHERE category=? OR id IN ({SELECTED})",(target,encoded))
        titles=defaultdict(Counter);sources=Counter()
        for row in future:
            titles[normalize_title(row["title"])][row["release_year"]]+=1
            if row["source_provider"] and row["source_id"]:sources[(row["source_provider"],row["source_id"])]+=1
        for row in rows:
            if row["category"]==target:continue
            years=titles[normalize_title(row["title"])];year=row["release_year"]
            same_name=sum(years.values())>1 if year is None else years[None]+years[year]>1
            same_source=bool(row["source_provider"] and row["source_id"] and sources[(row["source_provider"],row["source_id"])]>1)
            if same_name or same_source:
                raise ValidationError("Moving these items could create a duplicate in the destination category. Nothing was changed. Review the conflicting items individually.")

    def change(self, selection, changes):
        encoded=self._selection(selection)
        if not isinstance(changes,dict) or set(changes) not in ({"status"},{"category"}):
            raise ValidationError("Choose either one status or one Screen category.")
        patch=clean_fields(changes,partial=True);field=next(iter(patch));value=patch[field]
        with self.store._connection(write=True) as connection:
            rows=self._current(connection,selection,encoded)
            if field=="status":
                if value=="played" and any(row["category"]!="game" for row in rows):
                    raise ValidationError("Played is available only when every selected item is a game. Nothing was changed.")
            else:
                if value not in SCREEN or any(row["category"] not in SCREEN for row in rows):
                    raise ValidationError("Only Screen items can move between Movies, Series, Anime and Animation. Games cannot move to or from Screen.")
                if any(row["source_provider"] in ("steam","rawg") for row in rows):
                    raise ValidationError("A selected Screen item has a game source. Review its source individually before moving it.")
                self._category_conflict(connection,rows,encoded,value)
            changed=[row["id"] for row in rows if row[field]!=value]
            stamp=now() if changed else None
            if changed:
                connection.execute(f"UPDATE library_items SET {field}=?,updated_at=? WHERE id IN ({SELECTED}) AND {field} IS NOT ?",(value,stamp,encoded,value))
        return dict(selected=len(rows),changed=len(changed),ids=changed,field=field,value=value,updated_at=stamp)

    def delete(self, selection, confirmed=False):
        if confirmed is not True:raise ValidationError("Confirm the number of selected items to delete.")
        encoded=self._selection(selection)
        with self.store._connection(write=True) as connection:
            rows=self._current(connection,selection,encoded)
            connection.execute(f"DELETE FROM library_items WHERE id IN ({SELECTED})",(encoded,))
            # Existing foreign keys cascade. Local covers are intentionally kept,
            # including files shared by other records and user backups.
        return dict(deleted=len(rows),ids=[row["id"] for row in rows])
