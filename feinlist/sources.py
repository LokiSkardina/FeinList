"""Small, code-owned source registry. No user-defined URLs or arbitrary API recipes."""
from dataclasses import dataclass
from importlib import import_module
import hashlib
import json


@dataclass(frozen=True)
class Credential:
    field: str
    label: str
    kind: str = "password"


@dataclass(frozen=True)
class Source:
    id: str
    name: str
    description: str
    categories: tuple
    capabilities: tuple
    homepage: str
    attribution: str
    provider: str | None = None
    adapter: tuple | None = None
    credentials: tuple = ()
    auth: str = "none"
    keys_url: str | None = None
    license_name: str = "Provider terms"
    license_url: str | None = None
    api_hosts: tuple = ()
    image_hosts: tuple = ()
    interval: float = .15
    priority: int = 50
    probe_hint: str = "Sends a small request to see whether the source responds. Availability can vary by title."
    check_supported: bool = True
    enabled: bool = True
    logo: str | None = None
    credit_group: str | None = None
    search_types: tuple = ()
    fields: tuple = ("title","description","release_year","genres","original_title","cover","source")
    page_template: str | None = None
    id_pattern: str = r"[1-9][0-9]{0,11}"

    def configured(self, keys):
        return self.enabled and all(isinstance(keys.get(c.field),str) and keys[c.field].strip() for c in self.credentials)

    def signature(self, keys):
        if not self.credentials or not self.configured(keys):return None
        return hashlib.sha256(json.dumps([keys[c.field].strip() for c in self.credentials]).encode()).hexdigest()

    def public(self):
        return dict(id=self.id,name=self.name,description=self.description,categories=self.categories,
            capabilities=self.capabilities,provider=self.provider,builtin=not self.credentials,auth=self.auth,
            credentials=[dict(field=c.field,label=c.label,kind=c.kind) for c in self.credentials],
            homepage=self.homepage,keys_url=self.keys_url,license=self.license_name,license_url=self.license_url,
            attribution=self.attribution,probe_hint=self.probe_hint,check_supported=self.check_supported,
            enabled=self.enabled,logo=self.logo,credit_group=self.credit_group or self.id,fields=self.fields)


SCREEN=("movie","series","anime","cartoon")
METADATA=("search","details","cover","fill")
STEAM_CREDIT="Game names, AppIDs, optional Store metadata and Library Capsule artwork are provided by Steam as available. FeinList is not affiliated with or endorsed by Valve."
SOURCES={s.id:s for s in (
    Source("steam_store","Steam Store","Game details by saved Steam AppID. No title search or named genres.",
        ("game",),("details","cover","fill"),"https://store.steampowered.com/",STEAM_CREDIT,
        provider="steam",adapter=("steam_store","SteamStore"),api_hosts=("api.steampowered.com",),
        image_hosts=("cdn.cloudflare.steamstatic.com","shared.fastly.steamstatic.com","shared.akamai.steamstatic.com"),
        license_url="https://steamcommunity.com/dev/apiterms",priority=0,credit_group="steam",
        probe_hint="Uses Portal 2 as a sample to check whether Steam Store returns game details. Other games may have incomplete details.",
        fields=("title","description","release_year","cover","source")),
    Source("steam_posters","Steam Artwork","Vertical Steam covers by saved AppID.",("game",),("artwork",),
        "https://store.steampowered.com/",STEAM_CREDIT,license_url="https://steamcommunity.com/dev/apiterms",credit_group="steam",
        probe_hint="Checks the response headers for a sample cover (Portal 2). FeinList checks the image and its dimensions when downloading a cover."),
    Source("tvmaze","TVmaze","TV series and television animation. Search titles or IMDb IDs; no key needed.",
        ("series","anime","cartoon"),METADATA,"https://www.tvmaze.com/",
        "TV metadata from TVmaze · CC BY-SA 4.0. Summaries are converted to plain text; saved metadata may include user edits. TVmaze-derived metadata and adaptations remain available under the same license; other data and image rights may differ.",
        provider="tvmaze",adapter=("tvmaze","TVmaze"),api_hosts=("api.tvmaze.com",),image_hosts=("static.tvmaze.com",),
        license_name="CC BY-SA 4.0",license_url="https://creativecommons.org/licenses/by-sa/4.0/",interval=.55,priority=30,
        probe_hint="Uses Under the Dome as a sample to check that TVmaze returns series details. Coverage is limited to television.",search_types=("tv",),
        fields=("title","description","release_year","genres","cover","source"),page_template="https://www.tvmaze.com/shows/{id}"),
    Source("omdb","OMDb","Movies and series, including animation. Search titles or IMDb IDs.",SCREEN,METADATA,
        "https://www.omdbapi.com/","API by Brian Fritz · CC BY-NC 4.0. Data comes from OMDb; work links point to IMDb. OMDb is not affiliated with IMDb. The separate paid Poster API is not used.",
        provider="omdb",adapter=("catalogs","OMDb"),credentials=(Credential("omdb_api_key","API key"),),auth="api_key",
        keys_url="https://www.omdbapi.com/apikey.aspx",license_name="CC BY-NC 4.0",license_url="https://www.omdbapi.com/legal.htm",
        api_hosts=("www.omdbapi.com",),image_hosts=("m.media-amazon.com","ia.media-imdb.com","images-na.ssl-images-amazon.com"),priority=10,
        probe_hint="Uses a sample title to check that OMDb accepts your key. Title and poster availability can vary.",
        search_types=("movie","series"),fields=("title","description","release_year","genres","cover","source")),
    Source("tmdb","TMDB","Movies, series and animation. Titles, descriptions, genres and posters.",SCREEN,METADATA,
        "https://www.themoviedb.org","This product uses the TMDB API but is not endorsed or certified by TMDB.",
        provider="tmdb",adapter=("catalogs","TMDB"),credentials=(Credential("tmdb_access_token","API Read Access Token (Bearer)"),),auth="bearer",
        keys_url="https://www.themoviedb.org/settings/api",license_url="https://developer.themoviedb.org/docs/faq",
        api_hosts=("api.themoviedb.org",),image_hosts=("image.tmdb.org",),logo="credits/tmdb.svg",priority=20,
        probe_hint="Checks that TMDB accepts your token and returns its image configuration. Title and poster availability can vary.",search_types=("movie","tv")),
    Source("rawg","RAWG","Game search, descriptions, genres and images.",("game",),METADATA,
        "https://rawg.io","Game data and images are provided by RAWG. Each work using its data links back to the source.",
        provider="rawg",adapter=("catalogs","RAWG"),credentials=(Credential("rawg_api_key","API key"),),auth="api_key",
        keys_url="https://rawg.io/apidocs",license_url="https://rawg.io/apidocs",api_hosts=("api.rawg.io",),image_hosts=("media.rawg.io",),
        probe_hint="Checks that RAWG accepts your key and returns a game list. Details and images vary by game."),
    Source("steam","Steam Library","Import a game list from an accessible Steam profile.",("game",),("library_import",),
        "https://store.steampowered.com/",STEAM_CREDIT,credentials=(Credential("steam_api_key","API key"),),auth="api_key",
        keys_url="https://steamcommunity.com/dev/apikey",license_url="https://steamcommunity.com/dev/apiterms",credit_group="steam",
        check_supported=False,probe_hint="The key is checked when you fetch games in Library. It is not needed for Steam Store or Artwork."),
    Source("anilist","AniList","Disabled pending permission.",("anime",),METADATA,"https://anilist.co",
        "The adapter is prepared but remains disabled pending permission from AniList to use it in FeinList.",
        provider="anilist",enabled=False,api_hosts=("graphql.anilist.co",),image_hosts=("s4.anilist.co",),interval=2.1)
)}
CATALOGS={s.provider:s for s in SOURCES.values() if s.adapter}
NAMES={s.provider:s.name for s in SOURCES.values() if s.provider}
KEY_FIELDS={s.id:s.credentials[0].field for s in SOURCES.values() if s.enabled and len(s.credentials)==1}
DEFAULT_CATALOGS={"movie":"tmdb","series":"tmdb","anime":"tmdb","cartoon":"tmdb","game":"rawg"}


def catalog_sources(category=None,capability=None):
    return sorted((s for s in CATALOGS.values() if s.enabled and
        (category is None or category in s.categories) and (capability is None or capability in s.capabilities)),key=lambda s:s.priority)


def create_adapter(provider,http,keys):
    source=CATALOGS[provider]
    module,name=source.adapter
    return getattr(import_module("."+module,__package__),name)(http,keys)
