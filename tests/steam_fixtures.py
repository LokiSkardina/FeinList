"""Offline Steam API fixtures; never load a real profile or credential."""
import copy
from pathlib import Path
from feinlist.catalog_http import CatalogError
from .catalog_fixtures import FakeCatalogHTTP

STEAM_ID = "76561198000000001"


def game(appid=10, name="Synthetic Steam game", played=0, image=False):
    return {"appid":appid,"name":name,"playtime_forever":played,"img_icon_url":"a"*40 if image else ""}


class SteamHTTP(FakeCatalogHTTP):
    def __init__(self, games=None):
        super().__init__()
        self.games = [game()] if games is None else games
        self.response = None
        self.steam_failure = None
        self.vanity_success = True
        self.image_failure = False

    def request(self, provider, url, **kwargs):
        if provider != "steam":return super().request(provider,url,**kwargs)
        # Retain only routing information, never request keys or profile parameters.
        self.calls.append((provider, url.split("/v1/")[0], bool(kwargs.get("image"))))
        if self.steam_failure:raise self.steam_failure
        if kwargs.get("image"):
            if self.image_failure:raise CatalogError("http_404", "Synthetic unavailable icon")
            return (Path(__file__).parent/"fixtures/sample.jpg").read_bytes(), "image/jpeg"
        if "ResolveVanityURL" in url:
            return {"response":{"success":1,"steamid":STEAM_ID} if self.vanity_success else {"success":42}}
        if "GetOwnedGames" not in url:raise AssertionError("Unexpected Steam API endpoint")
        return copy.deepcopy({"response":self.response if self.response is not None else {"game_count":len(self.games),"games":self.games}})
