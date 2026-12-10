"""Synthetic OMDb responses for interaction and error-classification checks."""
from .catalog_fixtures import FakeCatalogHTTP
from .test_enrichment import ENGLISH

ANIMATION_WORKS=[("История игрушек","Toy Story",1995),("Шрек","Shrek",2001),("Рататуй","Ratatouille",2007),("ВАЛЛ-И","WALL-E",2008),("Вверх","Up",2009),
                 ("Как приручить дракона","How to Train Your Dragon",2010),("Холодное сердце","Frozen",2013),("Головоломка","Inside Out",2015),("Зверополис","Zootopia",2016),("Тайна Коко","Coco",2017)]


class OMDbReviewHTTP(FakeCatalogHTTP):
    def __init__(self,mode="translated_broad"):
        super().__init__();self.mode=mode
        self.rows={str(9900000+i):dict(Title=original,Year=str(year),Type="movie",imdbID="tt"+str(9900000+i),Genre="Animation, Adventure",Plot=ENGLISH,Poster="N/A",Language="English") for i,(_,original,year) in enumerate(ANIMATION_WORKS)}

    def request(self,provider,url,**kwargs):
        if provider!="omdb" or kwargs.get("image"):return super().request(provider,url,**kwargs)
        self.calls.append((provider,url,kwargs))
        if self.failure:raise self.failure
        params=kwargs.get("params",{})
        if "i" in params:
            row=self.rows.get(params["i"][2:]);return {"Response":"True",**row} if row else {"Response":"False","Error":"Movie not found!"}
        query=params.get("s","")
        if self.mode=="all_broad" or self.mode=="translated_broad" and any("А"<=c<="я" or c=="ё" for c in query):return {"Response":"False","Error":"Too many results."}
        if params.get("type")=="series":return {"Response":"False","Error":"Series not found!"}
        rows=[row for row in self.rows.values() if row["Title"].casefold()==query.casefold() and (not params.get("y") or str(params["y"])==row["Year"])]
        return {"Response":"True","Search":rows,"totalResults":str(len(rows))} if rows else {"Response":"False","Error":"Movie not found!"}
