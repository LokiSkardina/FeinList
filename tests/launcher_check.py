"""Exercise the unmodified start.bat/main.py in an isolated project copy."""
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import time

from tests.prepare_launcher_check import prepare, ROOT
from tests.performance_run import protected_files

PROBE = r'''
import json
import threading
import time
from pathlib import Path
import webview
original_start=webview.start
root=Path(__file__).resolve().parents[1]
def start(func=None,*args,**kwargs):
    def check():
        result={"ok":False}
        window=webview.windows[0]
        window.maximize()
        try:
            if func:func()
            for _ in range(300):
                if window.evaluate_js("Boolean(window.feinlistReady)"):break
                time.sleep(.1)
            else:raise TimeoutError("Readiness")
            complete=threading.Event()
            def receive(value):result.update(value);complete.set()
            window.evaluate_js("""(async()=>{
              const library=await callApi('get_library');
              const anime=await callApi('catalog_status','anime');
              const game=await callApi('catalog_status','game');
              return {ok:library.total===1&&anime.configured&&anime.provider==='tvmaze'&&!game.configured&&!window.feinlistErrors.length,
                title:document.title,records:library.total,anime_source:anime.provider||anime.name,
                game_source:game.provider||game.name,errors:window.feinlistErrors,
                home_cards:document.querySelectorAll('.media-card').length};
            })()""",callback=receive)
            if not complete.wait(20):raise TimeoutError("UI probe")
        except Exception as error:result.update(ok=False,error=str(error))
        finally:
            (root/'launcher-result.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
            window.destroy()
    return original_start(check,*args,**kwargs)
webview.start=start
'''


def run():
    before=protected_files()
    prepare()
    info=json.loads((ROOT/".cache/launcher-check.json").read_text(encoding="utf-8"))
    folder=Path(info["root"]).resolve()
    assert folder.is_relative_to((ROOT/".cache/launcher-checks").resolve())
    target=(ROOT/".venv").resolve()
    assert target.is_relative_to(ROOT.resolve())
    subprocess.run(["cmd.exe","/d","/c","mklink","/J",str(folder/".venv"),str(target)],check=True,capture_output=True,creationflags=subprocess.CREATE_NO_WINDOW)
    probe=folder/"probe";probe.mkdir()
    (probe/"sitecustomize.py").write_text(PROBE,encoding="utf-8")
    env={**os.environ,"PYTHONPATH":str(probe),"TEMP":str(ROOT/".cache/tmp"),"TMP":str(ROOT/".cache/tmp"),"PYWEBVIEW_LOG":"error"}
    subprocess.run(["cmd.exe","/d","/c","start.bat"],cwd=folder,env=env,check=True,creationflags=subprocess.CREATE_NO_WINDOW)
    report=folder/"launcher-result.json"
    for _ in range(500):
        if report.exists():break
        time.sleep(.1)
    else:raise TimeoutError("start.bat did not report readiness")
    result=json.loads(report.read_text(encoding="utf-8"))
    with sqlite3.connect(f"file:{(folder/'.data/library.sqlite3').as_posix()}?mode=ro",uri=True) as connection:
        result.update(schema=connection.execute("PRAGMA user_version").fetchone()[0],integrity=connection.execute("PRAGMA integrity_check").fetchone()[0],rows=connection.execute("SELECT count(*) FROM library_items").fetchone()[0])
    result["migration_backups"]=len(list((folder/".data/migrations").glob("*.sqlite3")))
    result["protected_files_unchanged"]=before==protected_files()
    result["keys_created"]=(folder/".data/api_keys.json").exists()
    result["isolated_root"]=str(folder.relative_to(ROOT))
    result["ok"]=bool(result["ok"] and result["schema"]==5 and result["integrity"]=="ok" and result["rows"]==1 and result["migration_backups"]==1 and result["protected_files_unchanged"] and not result["keys_created"])
    (ROOT/".cache/launcher-result.json").write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps(result,ensure_ascii=True))
    return 0 if result["ok"] else 1


if __name__=="__main__":raise SystemExit(run())
