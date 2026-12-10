"""Offline examples, not downloaded catalog records or inferred translations."""
from .catalog_fixtures import FakeCatalogHTTP

# Translations here are controlled test fixtures, never a production lookup table.
CASES=[
("История игрушек","Toy Story","Toy Story",1995,"cartoon","English"),
("Форрест Гамп","Forrest Gump","Forrest Gump",1994,"movie","English"),
("Унесённые призраками","千と千尋の神隠し","Spirited Away",2001,"anime","Japanese"),
("Твоё имя","君の名は。","Your Name",2016,"anime","Japanese"),
("Принцесса Мононоке","もののけ姫","Princess Mononoke",1997,"anime","Japanese"),
("Мой сосед Тоторо","となりのトトロ","My Neighbor Totoro",1988,"anime","Japanese"),
("Ирония судьбы","Ирония судьбы","Ирония судьбы",1975,"movie","Russian"),
("Бриллиантовая рука","Бриллиантовая рука","Бриллиантовая рука",1969,"movie","Russian"),
("Сталкер","Сталкер","Сталкер",1979,"movie","Russian"),
("Операция Ы","Операция Ы","Операция Ы",1965,"movie","Russian"),
("Офис","The Office","The Office",2001,"series","English"),
("Офис","The Office","The Office",2005,"series","English"),
("Шерлок","Sherlock","Sherlock",2010,"series","English"),
("Во все тяжкие","Breaking Bad","Breaking Bad",2008,"series","English"),
("Нечто","The Thing from Another World","The Thing from Another World",1951,"movie","English"),
("Нечто","The Thing","The Thing",1982,"movie","English"),
("Оно","It","It",1990,"series","English"),
("Оно","It","It",2017,"movie","English"),
("Король Лев","The Lion King","The Lion King",1994,"cartoon","English"),
("Король Лев","The Lion King","The Lion King",2019,"cartoon","English"),
("Дюна","Dune","Dune",1984,"movie","English"),
("Дюна","Dune","Dune",2021,"movie","English"),
("Хэллоуин","Halloween","Halloween",1978,"movie","English"),
("Хэллоуин","Halloween","Halloween",2007,"movie","English"),
("Амели","Amélie","Amelie",2001,"movie","French"),
("Паразиты","기생충","Parasite",2019,"movie","Korean"),
("Матрица","","The Matrix",1999,"movie","English"),
("Неизвестная история","Unlisted work","Unlisted work",2020,"movie","English"),
]


class MatchingHTTP(FakeCatalogHTTP):
    def __init__(self):
        super().__init__()
        self.records=[]
        for i,(title,original,english,year,category,language) in enumerate(CASES):
            self.records.append({"Title":english,"Year":str(year),"Type":"series" if category=="series" else "movie",
                "Language":language,"imdbID":"tt"+str(1000000+i),"Plot":"English description of fixture "+str(i),
                "Genre":"Animation, Adventure" if category in ("cartoon","anime") else "Drama",
                "Poster":"https://m.media-amazon.com/images/M/fixture-"+str(i)+".jpg",
                "_queries":{original,english}-{""} if i<26 else set()})

    def request(self,provider,url,**kwargs):
        if provider!="omdb" or kwargs.get("image"):return super().request(provider,url,**kwargs)
        self.calls.append((provider,url,kwargs))
        if self.failure:raise self.failure
        params=kwargs.get("params") or {}
        if "i" in params:
            record=next((r for r in self.records if r["imdbID"]==params["i"]),None)
            return {"Response":"True",**{k:v for k,v in record.items() if not k.startswith("_")}} if record else {"Response":"False","Error":"Movie not found!"}
        rows=[r for r in self.records if params.get("s") in r["_queries"] and r["Type"]==params.get("type") and (not params.get("y") or str(params["y"])==r["Year"])]
        return {"Response":"True","Search":[{k:r[k] for k in ("Title","Year","Type","imdbID","Poster")} for r in rows]} if rows else {"Response":"False","Error":"Movie not found!"}
