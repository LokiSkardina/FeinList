"""One-time official Steam library import. No login, scraping or account tracking."""

import json
import re
import threading
import time
from urllib.parse import unquote, urlsplit
from uuid import uuid4

from . import game_sources, history
from .catalog_http import CatalogError
from .catalogs import source_url
from .storage import STATUSES, ValidationError, clean_fields, now, record_id, serialize
from .transfer import fingerprint, MAX_ITEMS


def steam_id(value):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{17}", value):
        raise ValidationError("Enter an individual SteamID64 or a Steam community profile link.")
    number = int(value)
    # Public universe, individual account, desktop instance; no clan/friend IDs.
    if number >> 56 != 1 or (number >> 52) & 15 != 1 or (number >> 32) & 0xfffff != 1 or number & 0xffffffff == 0:
        raise ValidationError("This is not an individual SteamID64.")
    return value


def parse_profile(value):
    if not isinstance(value, str) or len(value) > 512 or any(ord(c) < 32 for c in value):
        raise ValidationError("Enter a Steam community profile link or SteamID64.")
    value = value.strip()
    if value.isdecimal():return "steamid", steam_id(value)
    if "://" not in value:value = "https://"+value
    try:
        url = urlsplit(value)
        if url.scheme not in ("http", "https") or url.hostname not in ("steamcommunity.com", "www.steamcommunity.com") or url.port not in (None, 80, 443) or url.username or url.password or url.query or url.fragment:
            raise ValueError()
        parts = unquote(url.path).strip("/").split("/")
        if len(parts) != 2:raise ValueError()
        kind, name = parts
        if kind == "profiles":return "steamid", steam_id(name)
        if kind == "id" and re.fullmatch(r"[A-Za-z0-9_-]{1,64}", name):return "vanity", name
    except ValueError:pass
    raise ValidationError("Use steamcommunity.com/id/name, steamcommunity.com/profiles/SteamID64 or SteamID64.")


class Steam:
    def __init__(self, http, keys):
        self.http, self.key = http, keys.get("steam_api_key", "").strip()
        if not self.key:raise CatalogError("not_configured", "Save your Steam Web API key in the Import from Steam window before fetching games.")

    def get(self, method, **params):
        try:
            result = self.http.request("steam", "https://api.steampowered.com/"+method+"/v1/", params={"key":self.key, "format":"json", **params})
        except CatalogError as error:
            if error.code in ("http_401", "http_403"):
                raise CatalogError(error.code, "Steam rejected the request. Check your Steam Web API key and access restrictions.") from None
            raise
        except Exception:
            # A transport exception must not expose a key-bearing request URL.
            raise CatalogError("connection", "Could not connect to Steam. Try again later.") from None
        response = result.get("response") if isinstance(result, dict) else None
        if not isinstance(response, dict):raise CatalogError("invalid_response", "Steam returned an invalid response.")
        return response

    def games(self, profile):
        kind, value = parse_profile(profile)
        if kind == "vanity":
            response = self.get("ISteamUser/ResolveVanityURL", vanityurl=value, url_type=1)
            if response.get("success") != 1:
                raise CatalogError("profile_not_found", "Steam could not resolve this profile name. Check the link or use SteamID64.")
            try:value = steam_id(response.get("steamid"))
            except ValidationError:raise CatalogError("invalid_response", "Steam returned an invalid profile ID.") from None
        response = self.get("IPlayerService/GetOwnedGames", input_json=json.dumps({"steamid":value,"include_appinfo":True,"include_played_free_games":True}, separators=(",", ":")))
        # {} does not distinguish private game details from unavailable data.
        count = response.get("game_count")
        if count is None:
            raise CatalogError("profile_unavailable", "Steam did not expose a game list. The profile or Game details may be private, or the profile may be unavailable. You can still add games manually.")
        if type(count) is not int or count < 0:
            raise CatalogError("invalid_response", "Steam returned an invalid game count.")
        raw = response.get("games", [] if count == 0 else None)
        if not isinstance(raw, list) or len(raw) != count or count > MAX_ITEMS:
            raise CatalogError("invalid_response", "Steam returned an incomplete or oversized game list (maximum 20,000 games).")
        rows, seen, unavailable = [], set(), 0
        for game in raw:
            if not isinstance(game, dict) or type(game.get("appid")) is not int or not 0 < game["appid"] <= 4294967295:
                raise CatalogError("invalid_response", "Steam returned an invalid AppID.")
            appid = str(game["appid"])
            if appid in seen:continue
            seen.add(appid)
            title = game.get("name")
            if not isinstance(title, str) or not title.strip() or len(title) > 500:
                unavailable += 1;continue
            played = game.get("playtime_forever")
            status = "played" if type(played) is int and played > 0 else None
            fields = clean_fields(dict(category="game", title=title, status=status, source_provider="steam", source_id=appid, source_url=source_url("steam", appid)))
            rows.append({"fields":fields,"include":True,"link_id":None,"decision":False,"selection":False})
        # Discard the profile ID and raw playtime: no persistent account information.
        return rows, unavailable


class SteamImport:
    def __init__(self, store, catalog, covers):
        self.store, self.catalog, self.covers = store, catalog, covers
        self._lock = threading.RLock()
        self._session = None

    def prepare(self, profile):
        parse_profile(profile)
        rows, unavailable = Steam(self.catalog.http, self.catalog._keys()).games(profile)
        with self._lock:
            self._session = {"token":uuid4().hex,"rows":rows,"revision":0,"time":time.monotonic(),"unavailable":unavailable}
            return self.review(self._session["token"])

    def _get(self, token):
        session = self._session
        if not session or token != session["token"] or time.monotonic()-session["time"] > 1800:
            raise ValidationError("The Steam preview expired. Fetch the game list again.")
        return session

    @staticmethod
    def _snapshot(connection):
        items = [serialize(row) for row in connection.execute("SELECT * FROM library_items WHERE category='game' ORDER BY id")]
        identities = game_sources.index(connection)
        aliases = {}
        if connection.execute("SELECT 1 FROM sqlite_master WHERE name='metadata_aliases' AND type='table'").fetchone():
            for row in connection.execute("SELECT item_id,metadata_aliases.title FROM metadata_aliases JOIN library_items ON id=item_id WHERE category='game'"):
                aliases.setdefault(row["item_id"], []).append(row["title"])
        return items, identities, aliases

    @staticmethod
    def _stamp(items, identities, aliases):
        return fingerprint([items, sorted((provider, key, sorted(ids)) for (provider, key), ids in identities.items()), aliases])

    def _classify(self, session, items, identities, aliases):
        by_id = {item["id"]:item for item in items}
        names = {}
        for item in items:
            for name in [item["title"], item["original_title"], *aliases.get(item["id"], [])]:
                key = game_sources.title_key(name)
                if key:names.setdefault(key, set()).add(item["id"])
        counts = dict(new=0, duplicates=0, review=0, selected=0, links=0)
        for row in session["rows"]:
            exact = identities.get(("steam", row["fields"]["source_id"]), set())
            candidates = names.get(game_sources.title_key(row["fields"]["title"]), set())
            row["matches"] = [by_id[item_id] for item_id in sorted(exact or candidates) if item_id in by_id]
            row["state"] = "duplicate" if exact else "review" if candidates else "new"
            if not row["selection"]:row["include"] = not exact and not candidates
            if exact:row["include"] = False
            if row["link_id"] is not None and row["link_id"] not in by_id:
                row["include"] = False;row["link_id"] = None;row["decision"] = False;row["state"] = "review"
            counts[{"new":"new","duplicate":"duplicates","review":"review"}[row["state"]]] += 1
            if row["include"]:
                counts["selected"] += 1
                if row["link_id"] is not None:counts["links"] += 1
        session["counts"] = counts

    def review(self, token, page=0, changes=None, bulk=None):
        with self._lock:
            session = self._get(token)
            if type(page) is not int or page < 0:raise ValidationError("Invalid Steam preview page.")
            with self.store._connection() as connection:items, identities, aliases = self._snapshot(connection)
            if changes is not None:
                if not isinstance(changes, list) or len(changes) > MAX_ITEMS:raise ValidationError("Invalid Steam preview changes.")
                validated = []
                for change in changes:
                    if not isinstance(change, dict) or set(change)-{"index","include","status","link_id","separate"} or type(change.get("index")) is not int or not 0 <= change["index"] < len(session["rows"]):raise ValidationError("Invalid Steam preview row.")
                    if "include" in change and type(change["include"]) is not bool:raise ValidationError("Invalid Steam selection.")
                    if "separate" in change and type(change["separate"]) is not bool:raise ValidationError("Invalid separate-game confirmation.")
                    if "link_id" in change and change["link_id"] is None and change.get("separate") is not True:raise ValidationError("Explicitly confirm that this is a separate game, or choose a record to link.")
                    if "status" in change:clean_fields({"category":"game","status":change["status"]}, partial=True)
                    if change.get("link_id") is not None and not any(item["id"] == record_id(change["link_id"]) for item in items):raise ValidationError("Choose an existing game to link.")
                    validated.append(change)
                for change in validated:
                    row = session["rows"][change["index"]]
                    if "status" in change:row["fields"]["status"] = change["status"] or None
                    if "link_id" in change or change.get("separate"):
                        row.update(link_id=record_id(change["link_id"]) if change.get("link_id") is not None else None, decision=True)
                    if "include" in change:row.update(include=change["include"], selection=True)
                session["revision"] += 1
            if bulk is not None:
                if bulk not in ("new", "none"):raise ValidationError("Invalid Steam bulk selection.")
                for row in session["rows"]:
                    row.update(include=bulk == "new" and row.get("state") == "new", selection=True)
                session["revision"] += 1
            self._classify(session, items, identities, aliases)
            session["fingerprint"] = self._stamp(items, identities, aliases)
            page = min(page, max(0, (len(session["rows"])-1)//50))
            visible = []
            by_id = {item["id"]:item for item in items}
            for index, row in enumerate(session["rows"][page*50:page*50+50], page*50):
                # Candidate lists are bounded; a separate local search can find any game.
                linked = by_id.get(row["link_id"])
                visible.append(dict(index=index, title=row["fields"]["title"], appid=row["fields"]["source_id"], status=row["fields"]["status"], include=row["include"], state=row["state"], link_id=row["link_id"], link_title=linked["title"] if linked else None, link_status=linked["status"] if linked else None, decision=row["decision"], matches=[{key:item[key] for key in ("id","title","release_year","status","source_provider")} for item in row["matches"][:20]], match_count=len(row["matches"])))
            return dict(token=token, revision=session["revision"], total=len(session["rows"]), unavailable=session["unavailable"], counts=session["counts"], rows=visible, page=page, pages=max(1, (len(session["rows"])+49)//50))

    def commit(self, token, revision, confirmed=False, images=False):
        if confirmed is not True or type(images) is not bool:raise ValidationError("Confirm the Steam import before saving games.")
        with self._lock:
            if not isinstance(token,str) or not re.fullmatch(r"[a-f0-9]{32}",token) or type(revision) is not int:raise ValidationError("Invalid Steam import confirmation.")
            with self.store._connection() as connection:
                if connection.execute("SELECT 1 FROM sqlite_master WHERE name='steam_import_receipts' AND type='table'").fetchone():
                    receipt=connection.execute("SELECT revision,result FROM steam_import_receipts WHERE token=?",(token,)).fetchone()
                    if receipt and receipt["revision"]==revision:return json.loads(receipt["result"])
            session = self._get(token)
            if type(revision) is not int or revision != session["revision"]:raise ValidationError("The Steam preview changed. Review it again.")
            chosen = [row for row in session["rows"] if row["include"] and row["state"] != "duplicate"]
            if not chosen:raise ValidationError("No Steam games are selected.")
            if any(row["state"] == "review" and not row["decision"] for row in chosen):raise ValidationError("Resolve the possible matches before importing.")
            with self.store._connection(write=True) as connection:
                if self._stamp(*self._snapshot(connection)) != session["fingerprint"]:raise ValidationError("The game library changed. Refresh the Steam preview and confirm again.")
                added, linked, item_ids, new_ids = 0, 0, [], []
                for row in chosen:
                    fields = clean_fields(row["fields"])
                    target = row["link_id"]
                    if target is None:
                        fields["cover_path"] = None
                        stamp = now()
                        values = [json.dumps(value, ensure_ascii=False) if key == "genres" else value for key,value in fields.items()]
                        cursor = connection.execute("INSERT INTO library_items ("+",".join(fields)+",created_at,updated_at) VALUES ("+",".join("?" for _ in range(len(fields)+2))+")", [*values,stamp,stamp])
                        target = cursor.lastrowid;added += 1;new_ids.append(target)
                    else:linked += 1
                    game_sources.attach(connection, target, "steam", fields["source_id"])
                    from . import collection_data
                    collection_data.attach(connection,target,{"locations":["Steam"]})
                    history.record(connection, target, fields)
                    item_ids.append(target)
                result = dict(added=added, linked=linked, skipped=len(session["rows"])-len(chosen), images=0, image_failures=0, item_ids=item_ids, artwork_ids=new_ids if images else [])
                connection.execute("CREATE TABLE IF NOT EXISTS steam_import_receipts(token TEXT PRIMARY KEY,revision INTEGER NOT NULL,result TEXT NOT NULL,created_at TEXT NOT NULL)")
                connection.execute("INSERT INTO steam_import_receipts VALUES (?,?,?,?)",(token,revision,json.dumps(result),now()))
                connection.execute("DELETE FROM steam_import_receipts WHERE token NOT IN (SELECT token FROM steam_import_receipts ORDER BY created_at DESC LIMIT 32)")
            self._session = None
            return result

    def discard(self, token):
        with self._lock:
            if self._session and self._session["token"] == token:self._session = None
        return True
