"""Controlled, realistic-shaped responses. Never reads real account credentials."""
import json
import time
from urllib.parse import urlsplit

from feinlist.catalog_http import CatalogError
from .catalog_fixtures import FakeCatalogHTTP
from .metadata_fixtures import StoreHTTP
from .steam_fixtures import SteamHTTP, game
from .tvmaze_fixtures import TVmazeHTTP, ENGLISH


class JourneyHTTP(FakeCatalogHTTP):
    def __init__(self):
        super().__init__();self.mode="normal";self.request_count=0
        self.tv=TVmazeHTTP();self.store=StoreHTTP();self.library=SteamHTTP([game(620,"Portal 2",0),game(400,"Portal",45),game(292030,"The Witcher 3: Wild Hunt",0)])
        self.store.rows={"620":{"name":"Portal 2"},"400":{"name":"Portal"},"292030":{"name":"The Witcher 3: Wild Hunt"}}
        self.tv.shows={"44933":dict(id=44933,name="Severance",type="Scripted",language="English",premiered="2022-02-18",genres=["Drama","Science-Fiction"],summary="<p>"+ENGLISH+"</p>",image={"original":"https://static.tvmaze.com/uploads/images/original_untouched/1/1.jpg"},externals={"imdb":"tt11280740"})}

    def request(self,provider,url,**kwargs):
        self.request_count+=1
        if self.mode=="slow":time.sleep(.6)
        if self.mode=="offline":raise CatalogError("connection","Could not connect to the source. Check your internet connection and try again.")
        if self.mode=="limit":raise CatalogError("rate_limited","The source request limit was reached. Try again later.",retry_after=1)
        params=kwargs.get("params") or {};headers=kwargs.get("headers") or {}
        key=params.get("apikey") or params.get("api_key") or params.get("key") or headers.get("Authorization","").removeprefix("Bearer ")
        if provider in ("omdb","tmdb","rawg") and not kwargs.get("image") and not kwargs.get("head") and key!="fixture-valid":raise CatalogError("unauthorized","The source rejected these credentials. Check the key in Settings → Sources.")
        if provider=="steam" and "GetOwnedGames" in url or provider=="steam" and "ResolveVanityURL" in url:return self.library.request(provider,url,**kwargs)
        if provider=="steam":
            if self.mode=="no_poster" and not kwargs.get("image") and not kwargs.get("head"):
                result=self.store.request(provider,url,**kwargs)
                for row in result["response"]["store_items"]:row["assets"]={}
                return result
            return self.store.request(provider,url,**kwargs)
        if provider=="tvmaze":return self.tv.request(provider,url,**kwargs)
        if kwargs.get("image"):return super().request(provider,url,**kwargs)
        if provider=="rawg":
            rows=[dict(id=3328,slug="the-witcher-3-wild-hunt",name="The Witcher 3: Wild Hunt",released="2015-05-19",genres=[{"name":"RPG"}],description_raw=ENGLISH,background_image="https://media.rawg.io/media/games/fixture.jpg"),dict(id=999002,slug="the-witcher-3-complete",name="The Witcher 3: Wild Hunt Complete Edition",released="2016-08-30",genres=[{"name":"RPG"}],description_raw=ENGLISH,background_image=None)]
            return {"results":rows} if urlsplit(url).path=="/api/games" else next((r for r in rows if str(r["id"])==urlsplit(url).path.rsplit("/",1)[-1]),rows[0])
        if provider=="omdb":
            title=params.get("s","");number=params.get("i","")
            if title=="No such work":return {"Response":"False","Error":"Movie not found!"}
            rows=[dict(Title="Toy Story",Year="1995",imdbID="tt0114709",Type="movie",Poster="https://m.media-amazon.com/images/M/fixture.jpg"),dict(Title="Dune: Part Two",Year="2024",imdbID="tt15239678",Type="movie",Poster="N/A")]
            if "s" in params:
                found=rows if title=="Dune" else [row for row in rows if title.casefold() in row["Title"].casefold()]
                return {"Response":"True","Search":found,"totalResults":str(len(found))} if found else {"Response":"False","Error":"Movie not found!"}
            row=next((r for r in rows if r["imdbID"]==number),rows[0])
            return {"Response":"True",**row,"Plot":ENGLISH,"Genre":"Animation, Adventure" if row["imdbID"]=="tt0114709" else "Adventure, Sci-Fi"}
        return super().request(provider,url,**kwargs)
