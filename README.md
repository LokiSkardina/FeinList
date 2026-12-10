# FeinList

**Version 0.9.2 · Windows**

FeinList is a local library for movies, TV series, anime, animation, and games. Keep track of what you have watched or played, save titles for later, and customize entries with your own cover art. Your collection is stored in a SQLite database alongside the application. The interface is in English, while titles and descriptions can be entered in any language.

[Getting started](#getting-started) · [First look](#first-look) · [Sources](#settings-and-sources) · [Import](#importing-a-collection) · [Backups](#data-and-backups) · [Licenses](#licenses-and-attribution)

## Getting started

### Portable version

1. Download **FeinList-Portable-0.9.2.zip** from **Releases** once it is available.
2. Extract the entire archive to a folder where you have write access.
3. Run **FeinList.exe**. The `_internal` and `web` folders must remain next to the executable.

Python is included in the portable build. On Windows x64, **Microsoft Edge WebView2 Runtime** must also be installed. [Download WebView2 Runtime](https://developer.microsoft.com/microsoft-edge/webview2/).

### Running from source

You need Windows x64, Python 3.11, and WebView2 Runtime. Run the following commands in PowerShell from the project root:

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip --cache-dir .cache/pip install -r requirements.txt
```

Double-click [`start.bat`](start.bat) or launch the application from the terminal:

```powershell
.\.venv\Scripts\python.exe -B main.py
```

## First look

### Home

On the first launch, **Home** shows two tiles: **Screen** and **Games**. Below them, you can add your first title manually or import an existing list. As you populate your library, recently added entries appear in **In your collection**.

![FeinList on first launch, showing Screen and Games tiles and an empty collection](docs/screenshots/1.png)

### Screen and Games

**Screen** brings together movies, TV series, anime, and animation. Above the cards, you will find library search, a status filter, sorting options, and a category selector. The number to the right of the heading shows how many entries are in that section.

![Empty Screen section with Movies, Series, Anime, and Animation categories](docs/screenshots/2.png)

**Games** offers the same search, status filtering, and sorting controls. All games are kept in one catalog.

![Empty Games section with search, filtering, and sorting controls](docs/screenshots/3.png)

### Adding your first title

On **Home**, the **Add** button opens a category selector. When used from **Screen** or **Games**, it takes the current section into account.

![What shall we add? menu with title categories](docs/screenshots/12.png)

Only a title is required to add an entry manually. You can set its release year and status now or later. To look up games by name in an external catalog, connect RAWG under **Settings → Sources**.

![Add a game form with title, year, and status fields](docs/screenshots/9.png)

## Completing information

**Complete information** is available in the catalog views and under **Settings → Library**. You can select individual cards, the current selection, or an entire section. By default, FeinList searches for missing release years and cover art. Under **Search options**, you can also request genres, original titles, and English descriptions.

An internet connection and a suitable catalog source are required. When FeinList finds a confident match, it fills in missing fields. Ambiguous matches go to **Needs review**, where you can inspect and confirm a suggested result. You can stop the process and resume it from the saved progress.

![Complete information dialog for choosing collections, sources, and fields](docs/screenshots/4.png)

For an individual entry, open its details and select **Edit → Find metadata**. If the editor contains unsaved changes, **Save & find metadata** saves them before searching.

## A library with cover art

On **Home**, recently added movies and games appear together in **In your collection**.

![FeinList Home showing movies and games in In your collection](docs/screenshots/5.jpg)

The **Games** section displays your entire game collection in a dedicated grid.

![Games section displaying twelve games with cover art](docs/screenshots/10.jpg)

Clicking a card opens its details. Both sections support **Completed**, **In progress**, and **Dropped**. For titles set aside temporarily, **Screen** uses **On hold**, while **Games** uses **Paused**. Games also have a **Played** status. You can leave the status unset.

| Action | How to do it |
| --- | --- |
| Search your collection | **Ctrl+F** in **Screen** or **Games** |
| Select multiple cards | **Ctrl** + click, or drag a selection rectangle |
| Select a range | **Shift** + click the last card in the range |
| Open actions for selected cards | Right-click or press **Shift+F10** |
| Open settings | Right-click the logo or press **Ctrl+,** |

### Custom covers

From an entry, select **Manage cover** or **Add cover** to choose an image from your computer, look for official cover art, or switch to an image you have already saved. To leave an entry without artwork, select **Placeholder**.

Under **Settings → Library → Posters → Import poster pack**, you can import a whole folder of JPG, PNG, or WebP images. Each image can be up to 10 MB. FeinList previews which files it can match to existing entries before importing them. Filenames can include the category, title, and year—for example, `movie_Interstellar_2014.png`. The **Generated** label is intended for finished images created outside the application.

## Settings and sources

Under **Interface**, you can choose how statuses appear on cover art. **Sources** contains catalog connections and availability checks. **Add source** opens a list of additional catalogs, and each source's configuration form includes a link for obtaining an API key.

![Adding a RAWG API key in Settings → Sources](docs/screenshots/6.png)

| Source | Used for | Access |
| --- | --- | --- |
| TVmaze | TV series and television animation search, metadata, and cover art | Built in; no key required |
| Steam Store | Game information using a saved Steam AppID | Built in; no key required |
| Steam Artwork | Vertical cover art using a saved Steam AppID | Built in; no key required |
| OMDb | Movie and TV series search by title or IMDb ID | [Get an OMDb key](https://www.omdbapi.com/apikey.aspx) |
| TMDB | Movie, series, and animation search, metadata, and posters | API Read Access Token (Bearer). [TMDB documentation](https://developer.themoviedb.org/docs/faq) |
| RAWG | Game search, metadata, genres, and images | [Get a RAWG key](https://rawg.io/apidocs) |
| Steam Library | Import games from a Steam profile | [Steam Web API key](https://steamcommunity.com/dev/apikey), entered in the import dialog |

**Test availability** checks a built-in source with a sample request. For a catalog with a saved API key, use **Test connection**. Whether metadata or artwork is available depends on the individual title.

![Built-in Steam Store, Steam Artwork, and TVmaze sources in Settings → Sources](docs/screenshots/8.png)

**Library** contains import, information completion, backup, and poster management tools. **Automatically complete missing details** is enabled by default. After you add or import an entry, FeinList can fetch missing information in the background. Disable this option if you prefer to run searches manually.

![Library settings with automatic completion, imports, backups, and posters](docs/screenshots/7.png)

## Importing a collection

Open **Import collection** from an empty collection or via **Settings → Library**.

- Under **Screen**, import a Kinopoisk or IMDb export, or another CSV/TSV file.
- Under **Games**, import a spreadsheet exported from Playnite, GOG Galaxy, or another source; use a plain-text game list; or import your Steam library.

When importing a spreadsheet, review the column mappings, categories, and statuses. Before saving, FeinList previews the entries and flags potential duplicates. Local files can be imported without internet access. Metadata and cover art are retrieved separately through catalog requests.

![Import collection dialog with Screen and Games import options](docs/screenshots/11.png)

### Steam library

Open **Steam library** in the import dialog. Save your Steam Web API key and enter a profile URL or SteamID64. The profile and game details must be accessible through the Steam API. Select **Fetch games**, review the results, choose the games you want, and confirm the import.

The selected games' titles, AppIDs, source links, and chosen statuses are added to your local collection.

![Steam import dialog with API key and profile URL or SteamID64 fields](docs/screenshots/13.png)

## Data and backups

FeinList creates several working folders next to the application.

| Folder | Contents |
| --- | --- |
| `.data/` | SQLite database, settings, source API keys, and locally stored cover art |
| `.cache/` | Cache and temporary files, including the WebView2 profile |
| `logs/` | Application logs |

You can manage your collection manually while offline. For searches and automatic completion, FeinList sends the selected titles or identifiers to the relevant catalog provider. API keys are stored locally and sent only to their respective providers.

To move a portable installation together with its library, close the application and copy the entire FeinList folder. To make a separate backup of your collection, open **Settings → Library → Backup & restore**.

- **Create ZIP backup** saves collection entries and available local cover art.
- **Export JSON** saves collection entries without image files.
- **Restore ZIP** and **Import JSON** add missing titles while preserving existing entries, allowing collections to be merged.
- **Automatic backups** can be enabled for a folder of your choice. Scheduled backups run while FeinList is open; a missed backup is checked on the next launch. FeinList keeps the seven most recent automatic backups it created.

Exporting a collection does not include source API keys, which remain in the local configuration.

## Development and building

FeinList uses Python, pywebview, WebView2, HTML, CSS, JavaScript, and SQLite. The application code is in [`feinlist/`](feinlist/) and [`web/`](web/). Tests are in [`tests/`](tests/), and build scripts are in [`scripts/`](scripts/).

```powershell
.\.venv\Scripts\python.exe -B -m unittest discover -s tests -t .
```

To build the portable application and its archive, run the following command from the project root:

```powershell
.\.venv\Scripts\python.exe -B scripts/build_portable.py --install-dependencies
```

By default, the output is placed in `dist/`. The `--folder-only` flag produces only the application folder. Local libraries, API keys, exports, and build outputs are excluded by [`.gitignore`](.gitignore).

## Licenses and attribution

**FeinList source code.** There is currently no separate `LICENSE` file for the source code. [Learn about licensing a GitHub repository](https://docs.github.com/en/repositories/managing-your-repositorys-settings-and-features/customizing-your-repository/licensing-a-repository).

**Dependencies.** The build process places license notices for Python and bundled libraries in `THIRD_PARTY_NOTICES.txt` next to `FeinList.exe`.

**Catalog providers.** Attribution is also available under **Settings → About → Catalog credits**.

- **TVmaze** provides television metadata under CC BY-SA 4.0. FeinList converts descriptions to plain text. TVmaze data and derivative material remain subject to the license terms. [TVmaze API terms](https://www.tvmaze.com/api#licensing) · [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/).
- **OMDb API** was created by Brian Fritz. Use of information and images is subject to the service's terms, including restrictions applicable to user-contributed content. Links to titles lead to IMDb. [OMDb API](https://www.omdbapi.com/) · [OMDb legal terms](https://www.omdbapi.com/legal.htm).
- **TMDB.** This product uses the TMDB API but is not endorsed or certified by TMDB. [TMDB attribution guidance](https://developer.themoviedb.org/docs/faq) · [Logo information](web/credits/README.md).
- **RAWG** provides game data and images. Links to RAWG are available on entries that use its data. [RAWG API terms](https://rawg.io/apidocs).
- **Steam** provides available game information, AppIDs, and artwork. FeinList uses the Steam Web API to import libraries. [Steam Web API terms](https://steamcommunity.com/dev/apiterms).

Screenshots show the application with a demonstration collection. Covers, images, and trademarks depicted remain the property of their respective owners.
