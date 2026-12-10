"""Synthetic television records; no account or downloaded catalog data."""
from urllib.parse import urlsplit
from feinlist.catalog_http import CatalogError
from .catalog_fixtures import FakeCatalogHTTP

ENGLISH="A young explorer travels through the mountains with her friends and discovers their forgotten history."


class TVmazeHTTP(FakeCatalogHTTP):
    def __init__(self):
        super().__init__()
        self.shows={str(number):dict(id=number,name="Fixture Show",type="Animation" if number==3 else "Scripted",
            language="Japanese" if number==3 else "English",premiered=str(date)+"-01-01",genres=["Adventure"],
            summary="<p>"+ENGLISH+"</p><script>untrusted()</script>",
            image={"medium":"https://static.tvmaze.com/uploads/images/medium_portrait/1/1.jpg","original":"https://static.tvmaze.com/uploads/images/original_untouched/1/1.jpg"},
            externals={"imdb":"tt123456"+str(number)}) for number,date in ((1,2000),(2,2020),(3,2005))}

    def request(self,provider,url,**kwargs):
        if provider!="tvmaze" or kwargs.get("image"):return super().request(provider,url,**kwargs)
        self.calls.append((provider,url,kwargs))
        if self.failure:raise self.failure
        path=urlsplit(url).path;params=kwargs.get("params") or {}
        if path=="/search/shows":
            return [{"score":1,"show":dict(row)} for row in self.shows.values() if params.get("q","").casefold() in row["name"].casefold()][:2]
        if path=="/lookup/shows":
            for row in self.shows.values():
                if row["externals"]["imdb"]==params.get("imdb"):return dict(row)
            return self.not_found()
        if path.endswith("/akas"):return [{"name":"Fixture alternate name","country":None}]
        number=path.rsplit("/",1)[-1]
        if number in self.shows:return dict(self.shows[number])
        return self.not_found()

    @staticmethod
    def not_found():raise CatalogError("http_404","Fixture show not found.")
