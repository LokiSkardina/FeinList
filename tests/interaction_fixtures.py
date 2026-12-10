"""Small virtualized collection for interaction checks, inside .cache only."""
from pathlib import Path

from feinlist.api import LibraryAPI

ROOT=Path(__file__).resolve().parents[1]


def prepare(name,count=2105):
    if name not in ("interaction-before","interaction-final"):raise ValueError("Unknown interaction fixture")
    folder=ROOT/".cache/user-journey-20261023"/name;folder.mkdir(exist_ok=True)
    api=LibraryAPI(folder/"library.sqlite3",ROOT)
    result=api.get_library()
    if not result["ok"] or result["data"]["total"]:raise ValueError("Interaction fixture must start empty")
    with api._store._connection(write=True) as c:
        c.executemany("INSERT INTO library_items(title,category,description,created_at,updated_at) VALUES (?,'game','','fixture','fixture')",[(f"Interaction game {index:04d}",) for index in range(1,count+1)])
        c.execute("UPDATE library_items SET source_provider='steam',source_id='620',source_url='https://store.steampowered.com/app/620/',description='A test description that can be copied normally.' WHERE id=1")
    api.add_item(dict(title="Interaction title for copying",original_title="An original title",category="movie",description="An explorer follows a fading signal through the mountains with her friends. Their discoveries reveal a forgotten world and bring them closer together.\n\n"*5,source_provider="tmdb",source_id="movie:51",source_url="https://www.themoviedb.org/movie/51"))
    api.add_item(dict(title="Retained screen item",category="movie",description="Personal notes must survive the game selection."))
    return dict(records=count+2,games=count,database=str(folder.relative_to(ROOT)))
