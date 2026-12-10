"""TVmaze public API adapter. Television only; all fuzzy matches need review."""
import re

from .catalog_http import CatalogError
from .catalogs import identifier, imdb_identifier, image_url, plain, source_url, year


class TVmaze:
    def __init__(self,http,keys):self.http,self.keys=http,keys

    def get(self,path,**params):
        return self.http.request("tvmaze","https://api.tvmaze.com/"+path,params=params or None)

    @staticmethod
    def normalize(data,category):
        if category not in ("series","anime","cartoon"):
            raise CatalogError("invalid_response","TVmaze only supplies television series and television animation.")
        if not isinstance(data,dict):raise CatalogError("invalid_response","TVmaze returned an invalid show.")
        number=identifier(data.get("id"));title=data.get("name")
        if not isinstance(title,str) or not title.strip():raise CatalogError("invalid_response","TVmaze did not provide a title.")
        genres=data.get("genres") or []
        if not isinstance(genres,list):raise CatalogError("invalid_response","TVmaze returned invalid genres.")
        images=data.get("image") or {}
        original=image_url(images.get("original"),"static.tvmaze.com","/uploads/images/")
        medium=image_url(images.get("medium"),"static.tvmaze.com","/uploads/images/")
        animation=data.get("type")=="Animation"
        candidate=dict(category=category,title=" ".join(title.split())[:500],original_title="",release_year=year(data.get("premiered")),
            description=plain(data.get("summary")),genres=[g[:200] for g in genres[:30] if isinstance(g,str) and g],
            source_provider="tvmaze",source_id=number,source_url=source_url("tvmaze",number),
            type_label="TV animation" if animation else "Series",_kind="tv",_animation=animation,
            _japanese=data.get("language")=="Japanese",_original_language=data.get("language"),
            _title_confirmed=False,_description_confirmed=False,_aliases=[],
            _thumbnail=medium or original,_image=original or medium)
        imdb=(data.get("externals") or {}).get("imdb")
        if isinstance(imdb,str) and re.fullmatch(r"tt[0-9]{7,12}",imdb):candidate["_imdb_id"]=imdb
        # The supplied URL can contain a mutable title slug. Store a stable ID URL.
        return candidate

    def find_imdb(self,imdb,category):
        try:data=self.get("lookup/shows",imdb=imdb_identifier(imdb))
        except CatalogError as error:
            if error.code=="http_404":return []
            raise
        result=self.normalize(data,category)
        if result.get("_imdb_id")!=imdb:raise CatalogError("invalid_response","TVmaze returned a different IMDb reference. Review the work manually.")
        return [result]

    def search(self,category,query,release_year=None,media_type=None):
        if category not in ("series","anime","cartoon"):
            raise CatalogError("invalid_response","TVmaze only supplies television series and television animation.")
        if media_type not in (None,"tv","series"):
            raise CatalogError("invalid_response","TVmaze does not supply feature films.")
        if re.fullmatch(r"tt[0-9]{7,12}",query):return self.find_imdb(query,category),None
        response=self.get("search/shows",q=query)
        if not isinstance(response,list):raise CatalogError("invalid_response","TVmaze returned an invalid search response.")
        found=[]
        for entry in response[:12]:
            try:
                item=self.normalize(entry.get("show"),category)
                # TVmaze search is fuzzy and has no completeness guarantee.
                item["_search_complete"]=False
                found.append(item)
            except (CatalogError,AttributeError,TypeError,ValueError):continue
        if category in ("anime","cartoon"):
            found.sort(key=lambda item:(not item["_animation"],category=="anime" and not item["_japanese"]))
        return found[:8],None

    def details(self,item):
        number=identifier(item["source_id"])
        result=self.normalize(self.get("shows/"+number),item["category"])
        if result["source_id"]!=number:raise CatalogError("invalid_response","TVmaze returned a different show ID. No changes were made.")
        aliases=self.get("shows/"+number+"/akas")
        if isinstance(aliases,list):
            result["_aliases"]=[row["name"][:500] for row in aliases[:40] if isinstance(row,dict) and isinstance(row.get("name"),str) and row["name"].strip()]
        result["_detailed"]=True
        return result

    def check(self):
        self.normalize(self.get("shows/1"),"series")
