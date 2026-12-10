"""Additional game identities: one library work can have several official sources."""

import re
from .storage import ValidationError, normalize_title


def identity(provider, source_id):
    if provider not in ("steam", "rawg") or not isinstance(source_id, str) or not re.fullmatch(r"[1-9][0-9]{0,11}", source_id):
        raise ValidationError("Invalid game source identity.")
    if provider == "steam" and int(source_id) > 4294967295:
        raise ValidationError("Invalid Steam AppID.")
    return provider, source_id


def read(connection, item_id=None):
    if not connection.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='game_sources'").fetchone():return []
    query = "SELECT item_id,provider,game_sources.source_id FROM game_sources JOIN library_items ON id=item_id WHERE category='game'"
    params = ()
    if item_id is not None:
        query += " AND item_id=?"
        params = (item_id,)
    return [dict(row) for row in connection.execute(query + " ORDER BY item_id,provider,game_sources.source_id", params)]


def index(connection):
    result = {}
    for row in connection.execute("SELECT id,source_provider,source_id FROM library_items WHERE category='game' AND source_provider IN ('steam','rawg') AND source_id IS NOT NULL"):
        result.setdefault((row["source_provider"], row["source_id"]), set()).add(row["id"])
    for row in read(connection):
        result.setdefault((row["provider"], row["source_id"]), set()).add(row["item_id"])
    return result


def owners(connection, provider, source_id):
    result = {row[0] for row in connection.execute("SELECT id FROM library_items WHERE category='game' AND source_provider=? AND source_id=?", (provider, source_id))}
    if connection.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='game_sources'").fetchone():
        result.update(row[0] for row in connection.execute("SELECT item_id FROM game_sources JOIN library_items ON id=item_id WHERE category='game' AND provider=? AND game_sources.source_id=?", (provider, source_id)))
    return result


def attach(connection, item_id, provider, source_id):
    key = identity(provider, source_id)
    row = connection.execute("SELECT category FROM library_items WHERE id=?", (item_id,)).fetchone()
    if not row or row["category"] != "game":raise ValidationError("Only games can be linked to a game source.")
    if owners(connection, *key) - {item_id}:raise ValidationError("This source game is already linked to another library work. Refresh the preview.")
    connection.execute("CREATE TABLE IF NOT EXISTS game_sources (provider TEXT NOT NULL, source_id TEXT NOT NULL, item_id INTEGER NOT NULL REFERENCES library_items(id) ON DELETE CASCADE, PRIMARY KEY(provider,source_id))")
    connection.execute("CREATE INDEX IF NOT EXISTS game_sources_item ON game_sources(item_id)")
    connection.execute("INSERT OR IGNORE INTO game_sources VALUES (?,?,?)", (*key, item_id))


def title_key(value):
    # Conservative punctuation normalization, never fuzzy merging or translation.
    return " ".join(re.sub(r"[^\w\s]", " ", normalize_title(value.replace("®", "").replace("™", ""))).split())
