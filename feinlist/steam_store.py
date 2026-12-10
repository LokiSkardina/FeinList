"""Optional public Steam Store JSON adapter; exact AppID only, no HTML scraping.

GetItems is publicly accessible but has no guaranteed documented schema.
Do not fall back to name search or another edition when a response is missing.
"""
import json
from datetime import datetime, timezone

from .catalog_http import CatalogError
from .catalogs import plain, source_url
from .game_sources import identity


class SteamStore:
    def __init__(self, http, keys):self.http = http

    def check(self):
        self.details({"category":"game","source_id":"620"})

    def search(self, category, query):
        raise CatalogError("unsupported_search", "Steam Store requires a saved Steam AppID. Use RAWG for title search.")

    def details(self, item):
        appid = identity("steam", item["source_id"])[1]
        if item["category"] != "game":
            raise CatalogError("invalid_response", "Steam Store only provides game metadata.")
        params = dict(ids=[dict(appid=int(appid))], context=dict(language="english", country_code="US"),
                      data_request=dict(include_basic_info=True, include_assets=True, include_release=True))
        result = self.http.request("steam", "https://api.steampowered.com/IStoreBrowseService/GetItems/v1/",
                                   params={"input_json":json.dumps(params,separators=(",",":"))})
        rows = result.get("response",{}).get("store_items") if isinstance(result,dict) and isinstance(result.get("response"),dict) else None
        if not isinstance(rows,list):
            raise CatalogError("invalid_response", "Steam Store's public JSON format is unavailable or changed. Try RAWG or edit manually.")
        matches = [row for row in rows if isinstance(row,dict) and type(row.get("id")) is int and str(row["id"]) == appid]
        if len(matches) != 1:
            raise CatalogError("invalid_response", "Steam Store did not return the requested AppID. No other edition was selected.")
        data = matches[0]
        if data.get("success") != 1 or data.get("visible") is False:
            raise CatalogError("http_404", "This AppID is unavailable in Steam Store. The saved game was preserved.")
        if type(data.get("appid")) is not int or str(data["appid"]) != appid or data.get("item_type") != 0:
            raise CatalogError("invalid_response", "Steam Store returned a different application. The saved game was preserved.")
        title = data.get("name")
        if not isinstance(title,str) or not title.strip():
            raise CatalogError("invalid_response", "Steam Store did not provide a title.")
        basic, released = data.get("basic_info",{}), data.get("release",{})
        if basic is None:basic={}
        if released is None:released={}
        if not isinstance(basic,dict) or not isinstance(released,dict):
            raise CatalogError("invalid_response", "Steam Store returned incomplete metadata.")
        # Steam's release year is the release of this AppID on Steam, not the
        # first release of a similarly named game on another platform.
        stamp = released.get("steam_release_date")
        release_year = None
        if type(stamp) is int and 0 < stamp <= 4133980799 and not released.get("is_coming_soon"):
            release_year = datetime.fromtimestamp(stamp,timezone.utc).year
        description = basic.get("short_description")
        description = plain(description) if isinstance(description,str) else ""
        # Numeric store categories/tags are not named genres. Never guess them.
        from .steam_artwork import capsule_urls
        covers = capsule_urls(appid,data.get("assets"))
        return dict(category="game",title=" ".join(title.split())[:500],original_title="",release_year=release_year,
                    description=description,genres=[],source_provider="steam",source_id=appid,
                    source_url=source_url("steam",appid),type_label="Steam · application / edition",
                    _kind="game",_image=covers[0] if covers else None,_thumbnail=covers[0] if covers else None,
                    _image_candidates=covers,_detailed=True,_title_confirmed=False,_description_confirmed=False,
                    warning="Public Steam Store data may change. Verify English text and edition; year is this AppID's Steam release. Named genres are unavailable.")
