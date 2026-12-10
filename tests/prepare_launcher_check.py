r"""Build an isolated copy for checking the unchanged, ordinary start.bat.

Run from the project root: .venv\Scripts\python.exe -m tests.prepare_launcher_check
The original library and configuration are never opened or copied.
"""

import hashlib
import json
import shutil
import sqlite3
from contextlib import closing
from pathlib import Path
from uuid import uuid4

from feinlist.storage import SCHEMA

ROOT = Path(__file__).resolve().parents[1]


def prepare():
    directory = ROOT / ".cache/launcher-checks" / ("run-" + uuid4().hex[:12])
    assert directory.resolve().is_relative_to(ROOT)
    directory.mkdir(parents=True)
    for name in ("main.py", "start.bat"):
        shutil.copy2(ROOT/name, directory/name)
    for name in ("feinlist", "web"):
        shutil.copytree(ROOT/name,directory/name,ignore=shutil.ignore_patterns("__pycache__"))
    data = directory / ".data"
    data.mkdir()
    with closing(sqlite3.connect(data/"library.sqlite3")) as con,con:
        con.execute(SCHEMA)
        con.execute("INSERT INTO library_items(category,title,created_at,updated_at) VALUES ('anime','Проверка start.bat','2026-10-21','2026-10-21')")
        con.execute("PRAGMA user_version=3")
    # No api_keys.json: production code must handle the genuinely absent file.
    sources = {str(file.relative_to(directory)):hashlib.sha256(file.read_bytes()).hexdigest()
               for file in directory.rglob("*") if file.is_file() and not file.is_relative_to(data)}
    assert all(hashlib.sha256((ROOT/name).read_bytes()).hexdigest()==digest for name,digest in sources.items())
    result = {"root":str(directory),"schema_before":3,"record_count_before":1,"api_key_file_exists":False,"sources":sources}
    (ROOT/".cache/launcher-check.json").write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps({"root":str(directory),"production_files_verified":len(sources)},ensure_ascii=True))


if __name__ == "__main__":
    prepare()
