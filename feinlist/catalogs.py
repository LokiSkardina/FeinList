"""Independent official catalog adapters with one small, safe metadata model."""

import re
from html.parser import HTMLParser
from urllib.parse import unquote, urlsplit

from .catalog_http import CatalogError, IMAGE_HOSTS, safe_url, omdb_failure
from .sources import CATALOGS



class PlainText(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts, self.hidden = [], 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script","style"):
            self.hidden += 1
        elif tag in ("br","p","div","li") and not self.hidden:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in ("script","style"):
            self.hidden = max(0,self.hidden-1)
        elif tag in ("p","div","li") and not self.hidden:
            self.parts.append("\n")

    def handle_data(self, data):
        if not self.hidden: self.parts.append(data)


def plain(value):
    parser = PlainText()
    parser.feed(str(value or "")[:100000])
    return re.sub(r"\n[ \t]*\n[ \t]*\n+", "\n\n", "".join(parser.parts)).strip()[:30000]


def year(value):
    try:
        number = int(str(value)[:4])
        return number if 1800 <= number <= 2100 else None
    except (ValueError,TypeError): return None


def identifier(value):
    if isinstance(value,bool) or not re.fullmatch(r"[1-9][0-9]{0,11}",str(value)):
        raise CatalogError("invalid_response", "Invalid work ID.")
    return str(value)


def imdb_identifier(value):
    if not isinstance(value,str) or not re.fullmatch(r"tt[0-9]{7,12}",value):
        raise CatalogError("invalid_response","Invalid IMDb ID.")
    return value


def source_url(provider, source_id, slug=None):
    if provider == "steam":
        number = identifier(source_id)
        if int(number) > 4294967295:raise CatalogError("invalid_source", "Invalid Steam AppID.")
        return f"https://store.steampowered.com/app/{number}/"
    if provider == "omdb":
        return f"https://www.imdb.com/title/{imdb_identifier(source_id)}/"
    if provider == "tmdb":
        match = re.fullmatch(r"(movie|tv):([1-9][0-9]{0,11})",str(source_id))
        if not match: raise CatalogError("invalid_source","Unknown TMDB reference.")
        return f"https://www.themoviedb.org/{match[1]}/{match[2]}"
    source=CATALOGS.get(provider)
    if source and source.page_template:
        if not isinstance(source_id,str) or not re.fullmatch(source.id_pattern,source_id):raise CatalogError("invalid_source","Invalid catalog identifier.")
        return safe_url(source.page_template.format(id=source_id),{urlsplit(source.homepage).hostname})
    number = identifier(source_id)
    if provider == "rawg":
        slug = slug if isinstance(slug,str) and re.fullmatch(r"[a-z0-9][a-z0-9-]{0,200}",slug) else number
        return f"https://rawg.io/games/{slug}"
    if provider == "anilist": return f"https://anilist.co/anime/{number}"
    raise CatalogError("invalid_source","Unknown data source.")


def image_url(value, host, prefix):
    if not value: return None
    try:
        safe_url(value, {host})
        parsed = urlsplit(value)
        if parsed.query or not parsed.path.startswith(prefix) or any(part in ("..", ".") for part in unquote(parsed.path).split("/")):
            return None
        return value
    except CatalogError: return None


def model(provider, kind, data, category):
    number = identifier(data.get("id"))
    if provider == "tmdb":
        title = data.get("title") if kind == "movie" else data.get("name")
        original = data.get("original_title") if kind == "movie" else data.get("original_name")
        released = data.get("release_date") if kind == "movie" else data.get("first_air_date")
        poster = data.get("poster_path") or ""
        valid = bool(re.fullmatch(r"/[A-Za-z0-9_-]+\.(jpg|jpeg|png|webp)",poster))
        thumb = f"https://image.tmdb.org/t/p/w92{poster}" if valid else None
        cover = f"https://image.tmdb.org/t/p/w500{poster}" if valid else None
        source_id = f"{kind}:{number}"
        label = ("Anime · " if category == "anime" else "") + ("Movie" if kind == "movie" else "Series")
        description = data.get("overview")
    elif provider == "rawg":
        title = original = data.get("name")
        released, description, source_id = data.get("released"), data.get("description_raw") or data.get("description"), number
        base = image_url(data.get("background_image"),"media.rawg.io","/media/")
        path = urlsplit(base).path[len('/media/'):] if base else None
        thumb = f"https://media.rawg.io/media/resize/120/-/{path}" if path else None
        cover = f"https://media.rawg.io/media/resize/640/-/{path}" if path else None
        label = "Game / edition"
    else:
        if data.get("type") not in (None,"ANIME"):
            raise CatalogError("invalid_response","AniList returned an unsupported work type.")
        titles = data.get("title") or {}
        title = titles.get("english") or titles.get("romaji") or titles.get("native")
        original = titles.get("native") or titles.get("romaji")
        released, description, source_id = data.get("seasonYear") or (data.get("startDate") or {}).get("year"),data.get("description"),number
        images = data.get("coverImage") or {}
        thumb = image_url(images.get("medium"),"s4.anilist.co","/file/anilistcdn/media/anime/cover/")
        cover = image_url(images.get("large"),"s4.anilist.co","/file/anilistcdn/media/anime/cover/")
        label = {"TV":"Anime · TV", "MOVIE":"Anime · Movie", "OVA":"Anime · OVA", "ONA":"Anime · ONA", "SPECIAL":"Anime · Special", "TV_SHORT":"Anime · Short series"}.get(data.get("format"),"Anime")
    if not isinstance(title,str) or not title.strip():
        raise CatalogError("invalid_response","The catalog did not provide a title.")
    genres = data.get("genres") or []
    genres = [g.get("name","") if isinstance(g,dict) else str(g) for g in genres][:30]
    return dict(category=category,title=" ".join(title.split())[:500],original_title=str(original or "")[:500],release_year=year(released),description=plain(description),genres=[g[:200] for g in genres if g],source_provider=provider,source_id=source_id,source_url=source_url(provider,source_id,data.get("slug")),type_label=label,_thumbnail=thumb,_image=cover,_kind=kind)


class TMDB:
    def __init__(self,http,keys): self.http,self.keys=http,keys

    def get(self,path,**params):
        return self.http.request("tmdb","https://api.themoviedb.org/3/"+path,params={"language":"en-US",**params},headers={"Authorization":"Bearer "+self.keys["tmdb_access_token"]})

    def check(self):
        if not isinstance(self.get("configuration").get("images"),dict):raise CatalogError("invalid_response","The source returned an empty response.")

    def search(self,category,query,release_year=None,media_type=None):
        kinds = ("movie","tv") if category in ("cartoon","anime") else ("tv",) if category == "series" else ("movie",)
        if media_type is not None:
            if media_type not in kinds:raise CatalogError("invalid_response","Unsupported work type for this category.")
            kinds=(media_type,)
        if re.fullmatch(r"tt[0-9]{7,12}",query):
            return [item for item in self.find_imdb(query,category) if item["_kind"] in kinds],None
        found, failures = [], []
        for kind in kinds:
            try:
                filters={"year" if kind=="movie" else "first_air_date_year":release_year} if release_year else {}
                response = self.get("search/"+kind,query=query,include_adult="false",page=1,**filters)
                rows = response.get("results",[])
                for row in rows[:12]:
                    if not isinstance(row,dict): continue
                    try:
                        item = model("tmdb",kind,row,category)
                        item["_animation"] = 16 in (row.get("genre_ids") or [])
                        item["_japanese"] = row.get("original_language") == "ja"
                        item["_search_complete"] = type(response.get("total_results")) is int and response["total_results"]<=8
                        found.append(item)
                    except CatalogError: continue
            except CatalogError as error: failures.append(error)
        if not found and failures: raise failures[0]
        if category == "cartoon": found.sort(key=lambda row:not row["_animation"])
        if category == "anime": found.sort(key=lambda row:(not(row["_animation"] and row["_japanese"]),not row["_animation"],not row["_japanese"]))
        return found[:8], (str(failures[0]) if failures else None)

    def details(self,item):
        kind, number = item["source_id"].split(":")
        source_url("tmdb",item["source_id"])
        if item["category"]=="movie" and kind!="movie" or item["category"]=="series" and kind!="tv":
            raise CatalogError("invalid_response","The saved TMDB identifier has a different work type. Review the identity manually.")
        data = self.get(f"{kind}/{identifier(number)}",append_to_response="translations,external_ids")
        result = model("tmdb",kind,data,item["category"])
        if result["source_id"] != item["source_id"]:
            raise CatalogError("invalid_response","TMDB returned a different work ID. No changes were made.")
        result["_original_language"]=data.get("original_language")
        result["_title_confirmed"]=data.get("original_language")=="en"
        result["_description_confirmed"]=True  # en-US request; no foreign fallback.
        result["_animation"]=any(isinstance(g,dict) and g.get("id")==16 for g in (data.get("genres") or []))
        result["_japanese"]=data.get("original_language")=="ja"
        result["_aliases"]=[]
        imdb=(data.get("external_ids") or {}).get("imdb_id") or data.get("imdb_id")
        if isinstance(imdb,str) and re.fullmatch(r"tt[0-9]{7,12}",imdb):result["_imdb_id"]=imdb
        translations=(data.get("translations") or {}).get("translations",[])
        for entry in translations:
            if not isinstance(entry,dict):continue
            translated=entry.get("data") or {}
            alias=translated.get("title" if kind=="movie" else "name")
            if isinstance(alias,str) and alias.strip() and len(result["_aliases"])<40:result["_aliases"].append(alias[:500])
            if entry.get("iso_639_1")!="en":continue
            english=entry.get("data") or {}
            title=english.get("title" if kind=="movie" else "name")
            if isinstance(title,str) and title.strip():
                result["title"]=" ".join(title.split())[:500];result["_title_confirmed"]=True
            if not result["description"]:result["description"]=plain(english.get("overview"))
        # Never fall back to a description in another language.
        if data.get("original_language")=="ru" and not result["_title_confirmed"]:
            result["title"]=result["original_title"] or result["title"]
        return result

    def find_imdb(self,imdb,category):
        data=self.get("find/"+imdb_identifier(imdb),external_source="imdb_id")
        results=[]
        for kind,field in (("movie","movie_results"),("tv","tv_results")):
            if category=="movie" and kind!="movie" or category=="series" and kind!="tv":continue
            for row in (data.get(field) or [])[:8]:
                try:results.append(model("tmdb",kind,row,category))
                except (CatalogError,TypeError,ValueError):continue
        return results


class RAWG:
    def __init__(self,http,keys): self.http,self.keys=http,keys

    def get(self,path,**params):
        return self.http.request("rawg","https://api.rawg.io/api/"+path,params={"key":self.keys["rawg_api_key"],**params})

    def check(self):
        if not isinstance(self.get("games",page_size=1).get("results"),list):raise CatalogError("invalid_response","The source returned an empty response.")

    def search(self,category,query):
        response=self.get("games",search=query,page_size=8)
        rows = response.get("results",[])
        if not isinstance(rows,list):raise CatalogError("invalid_response","RAWG returned an invalid results list.")
        found=[]
        for row in rows[:8]:
            if not isinstance(row,dict):continue
            try:
                item=model("rawg","game",row,category)
                item['_search_complete']=type(response.get('count')) is int and response['count']<=len(rows) and not response.get('next')
                found.append(item)
            except (CatalogError,TypeError,ValueError):continue
        return found, None

    def details(self,item):
        result = model("rawg","game",self.get("games/"+identifier(item["source_id"])),item["category"])
        if result["source_id"] != item["source_id"]:
            raise CatalogError("invalid_response","RAWG returned a different edition ID. No changes were made.")
        return result

    def steam_ids(self,item):
        rows=self.get("games/"+identifier(item["source_id"])+"/stores",page_size=40).get("results",[])
        found=set()
        for row in rows if isinstance(rows,list) else []:
            url=row.get("url","") if isinstance(row,dict) else ""
            match=re.fullmatch(r"https://store\.steampowered\.com/app/([1-9][0-9]{0,9})(?:/[^?#]*)?(?:\?[^#]*)?",url) if isinstance(url,str) else None
            if match:found.add(match[1])
        return sorted(found)


class AniList:
    FIELDS = "id type title { romaji english native } seasonYear startDate { year } format genres description(asHtml:false) coverImage { medium large }"

    def __init__(self,http,keys): self.http,self.keys=http,keys

    def query(self,query,variables):
        data = self.http.request("anilist","https://graphql.anilist.co",payload={"query":query,"variables":variables})
        if data.get("errors"): self.http.graphql_error(data["errors"])
        if not isinstance(data.get("data"),dict): raise CatalogError("invalid_response","AniList returned an empty response.")
        return data["data"]

    def search(self,category,query):
        data = self.query("query($search:String!){Page(page:1,perPage:8){media(search:$search,type:ANIME,isAdult:false){"+self.FIELDS+"}}}", {"search":query})
        rows = (data.get("Page") or {}).get("media",[])
        return [model("anilist","anime",row,category) for row in rows[:8] if isinstance(row,dict)], None

    def details(self,item):
        data = self.query("query($id:Int!){Media(id:$id,type:ANIME){"+self.FIELDS+"}}",{"id":int(identifier(item["source_id"]))})
        if not data.get("Media"): raise CatalogError("http_404","This anime is no longer available in the catalog.")
        return model("anilist","anime",data["Media"],item["category"])


class OMDb:
    """Official HTTPS JSON API; ratings and per-episode data are not imported."""
    def __init__(self,http,keys): self.http,self.keys=http,keys

    def check(self):
        if not self.get(i="tt3896198",plot="short"):raise CatalogError("invalid_response","The source returned an empty response.")

    def get(self,**params):
        result = self.http.request("omdb","https://www.omdbapi.com/",params={"apikey":self.keys["omdb_api_key"],"r":"json",**params})
        if not isinstance(result,dict):
            raise CatalogError("invalid_response","OMDb returned an invalid response.")
        if result.get("Response") in ("False",False):
            error = str(result.get("Error","")).casefold()
            if "not found" in error: return None
            failure=omdb_failure(result)
            if failure.code=="rate_limited":self.http.cooldown("omdb",failure.retry_after)
            raise failure
        if result.get("Response") not in ("True",True):
            raise CatalogError("invalid_response","OMDb returned incomplete data.")
        return result

    @staticmethod
    def normalize(data,category):
        title = data.get("Title")
        if not isinstance(title,str) or not title.strip() or title == "N/A":
            raise CatalogError("invalid_response","OMDb did not provide a title.")
        kind = data.get("Type")
        if kind not in ("movie","series"):
            raise CatalogError("invalid_response","OMDb returned an unsupported work type.")
        poster = data.get("Poster")
        cover = None
        if isinstance(poster,str) and poster != "N/A":
            for host in ("m.media-amazon.com","ia.media-imdb.com","images-na.ssl-images-amazon.com"):
                cover = image_url(poster,host,"/images/")
                if cover: break
        genres = data.get("Genre")
        genres = [part.strip()[:200] for part in genres.split(",") if part.strip()] if isinstance(genres,str) and genres != "N/A" else []
        description = data.get("Plot")
        source_id = imdb_identifier(data.get("imdbID"))
        languages=[part.strip() for part in str(data.get("Language") or "").split(",")]
        japanese='Japanese' in languages and 'Japan' in [part.strip() for part in str(data.get('Country') or '').split(',')]
        # Language describes the work, not the language of its primary title.
        # OMDb provides no dedicated international-English title field.
        return dict(category=category,title=" ".join(title.split())[:500],original_title="",release_year=year(data.get("Year")),description=plain(description) if description != "N/A" else "",genres=genres[:30],source_provider="omdb",source_id=source_id,source_url=source_url("omdb",source_id),type_label=("Anime · " if category=="anime" else "")+("Movie" if kind=="movie" else "Series"),_thumbnail=cover,_image=cover,_kind=kind,_title_confirmed=False,_animation=any(g.casefold()=="animation" for g in genres),_japanese=japanese,_original_language="ru" if languages==["Russian"] else None)

    def search(self,category,query,release_year=None,media_type=None):
        kinds = ("series",) if category == "series" else ("movie",) if category == "movie" else ("movie","series")
        if media_type is not None:
            if media_type not in kinds:raise CatalogError("invalid_response","Unsupported work type for this category.")
            kinds=(media_type,)
        if re.fullmatch(r"tt[0-9]{7,12}",query):
            data = self.get(i=imdb_identifier(query),plot="full")
            if not data or data.get("Type") not in kinds: return [],None
            result = self.normalize(data,category)
            result["_detailed"] = True
            return [result],None
        found,failures,seen = [],[],set()
        for kind in kinds:
            try:
                data = self.get(s=query,type=kind,page=1,**({"y":release_year} if release_year else {}))
                if data is None: continue
                rows = data.get("Search")
                if not isinstance(rows,list): raise CatalogError("invalid_response","OMDb returned an invalid results list.")
                for row in rows[:10]:
                    if not isinstance(row,dict) or row.get("Type") != kind: continue
                    try: item = self.normalize(row,category)
                    except CatalogError: continue
                    item["_search_complete"]=str(data.get("totalResults","")).isdigit() and int(data["totalResults"])<=8
                    if item["source_id"] not in seen:
                        found.append(item); seen.add(item["source_id"])
            except CatalogError as error: failures.append(error)
        if not found and failures: raise failures[0]
        return found[:8],str(failures[0]) if failures else None

    def details(self,item):
        data = self.get(i=imdb_identifier(item["source_id"]),plot="full")
        if not data: raise CatalogError("http_404","This work is no longer available in OMDb.")
        result = self.normalize(data,item["category"])
        if result["source_id"] != item["source_id"] or (item["category"] in ("movie","series") and result["_kind"] != item["category"]):
            raise CatalogError("invalid_response","OMDb returned a different work ID or type. No changes were made.")
        return result
