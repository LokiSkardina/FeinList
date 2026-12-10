"""Synthetic API responses, never downloaded catalog metadata or artwork."""

from pathlib import Path
from urllib.parse import urlsplit

from feinlist.catalog_http import CatalogError

ROOT = Path(__file__).resolve().parents[1]


class FakeCatalogHTTP:
    def __init__(self):
        self.calls = []
        self.image_error = False
        self.failure = None

    def request(self,provider,url,**kwargs):
        self.calls.append((provider,url,kwargs))
        if self.failure: raise self.failure
        if kwargs.get("image"):
            if self.image_error: raise CatalogError("connection","Simulated image failure")
            return (ROOT / "tests/fixtures/sample.png").read_bytes(),"image/png"
        path = urlsplit(url).path
        params = kwargs.get("params") or {}
        if provider == "tvmaze":
            if path == "/search/shows":return []
            if path.endswith("/akas"):return []
            return dict(id=1,name="TVmaze fixture show",type="Scripted",language="English",premiered="2000-01-01",genres=["Drama"],summary="A fixture show about the family and their friends.",image=None,externals={"imdb":"tt1234567"})
        if provider == "omdb":
            kind = params.get("type") or ("series" if params.get("i")=="tt9000002" else "movie")
            item = dict(Title="OMDb: тестовый сериал" if kind=="series" else "OMDb: тестовый фильм",Year="2020–2024" if kind=="series" else "2021",imdbID="tt9000002" if kind=="series" else "tt9000001",Type=kind,Poster="https://m.media-amazon.com/images/M/synthetic.jpg")
            if params.get("s") == "Пусто": return {"Response":"False","Error":"Movie not found!"}
            if "s" in params: return {"Response":"True","Search":[item],"totalResults":"1"}
            return {"Response":"True",**item,"Genre":"Drama, Adventure","Plot":"<p>Синтетическое описание OMDb<br>Новая строка</p><script>steal()</script>","imdbRating":"9.9","Ratings":[{"Value":"99/100"}]}
        if provider == "tmdb":
            if path == "/3/configuration": return {"images":{"secure_base_url":"https://image.tmdb.org/t/p/"}}
            cartoon = params.get("query") == "Анимация" or path.endswith("/303")
            anime = params.get("query") == "Аниме" or path.endswith("/404")
            kind = "movie" if "/movie" in path else "tv"
            number = 404 if anime else 303 if cartoon else 101 if kind == "movie" else 202
            title = ("Тестовое аниме: фильм" if kind == "movie" else "Тестовое аниме: сериал") if anime else ("Мультфильм" if kind == "movie" else "Мультсериал") if cartoon else ("Каталожный фильм" if kind == "movie" else "Каталожный сериал")
            item = dict(id=number,poster_path="/synthetic.jpg",original_language="ja" if anime else "en",genre_ids=[16] if cartoon or anime else [18],genres=[{"name":"Анимация" if cartoon or anime else "Драма"}],overview="<p>Описание из каталога<br>Новая строка</p><script>steal()</script>",vote_average=9.8)
            item.update({"title" if kind=="movie" else "name":title,"original_title" if kind=="movie" else "original_name":"テスト" if anime else "Catalog Movie" if kind=="movie" else "Catalog Series","release_date" if kind=="movie" else "first_air_date":"2021-04-09"})
            if params.get("query") == "Пусто": return {"results":[]}
            if params.get("query") == "Два названия":
                return {"results":[{**item,"id":811,"title":"Одинаково","release_date":"1984-01-01"},{**item,"id":812,"title":"Одинаково","release_date":"2024-01-01"}]}
            return {"results":[item]} if "/search/" in path else item
        if provider == "rawg":
            item = dict(id=505,slug="catalog-game",name="Catalog Game",released="2020-11-10",genres=[{"name":"RPG"}],description="<p>История игры</p>",background_image="https://media.rawg.io/media/games/synthetic.jpg",metacritic=99,playtime=80,ratings=[{"count":900}],platforms=["PC","PS5"])
            return {"results":[item]} if path == "/api/games" else item
        if provider == "anilist":
            item = dict(id=404,type="ANIME",title={"romaji":"Tesuto","english":"Test Anime","native":"テスト"},seasonYear=2023,format="OVA",genres=["Fantasy"],description="<b>Anime description</b>",coverImage={"medium":"https://s4.anilist.co/file/anilistcdn/media/anime/cover/small/synthetic.jpg","large":"https://s4.anilist.co/file/anilistcdn/media/anime/cover/large/synthetic.jpg"})
            payload = kwargs["payload"]
            return {"data":{"Page":{"media":[item]}}} if "search" in payload["variables"] else {"data":{"Media":item}}
        raise AssertionError("Unexpected synthetic request")

    def graphql_error(self,errors):
        raise CatalogError("graphql","Synthetic GraphQL error")

    def cooldown(self,provider,seconds=60):
        self.last_cooldown = (provider,seconds)
