"""Opt-in native UI test: five fixed public AppIDs, isolated DB, no keys."""
import json
import os
import threading
import time
from pathlib import Path
from uuid import uuid4

ROOT=Path(__file__).resolve().parents[1]
os.environ["TEMP"]=os.environ["TMP"]=str(ROOT/".cache/tmp")
os.environ["PYWEBVIEW_LOG"]="error"

from feinlist.api import LibraryAPI
from tests.desktop_support import DesktopTestAPI
from tests.performance_run import protected_files


class LiveAPI(LibraryAPI):
    def test_capture(self,name):return DesktopTestAPI.test_capture(self,name)


def run():
    import webview
    before=protected_files();folder=ROOT/".cache/iteration10_1"/("public-ui-"+uuid4().hex[:10]);folder.mkdir(parents=True)
    api=LiveAPI(folder/"library.sqlite3",ROOT)
    webview.settings["OPEN_EXTERNAL_LINKS_IN_BROWSER"]=False
    webview.settings["ALLOW_DOWNLOADS"]=False
    window=webview.create_window("FeinList — isolated Steam metadata check",url=api._assets,js_api=api,width=1360,height=940,min_size=(980,720),background_color="#101113",text_select=False)
    api._bind_window(window);report={"ok":False,"error":"UI check did not finish"}
    def check():
        try:
            for _ in range(250):
                if window.evaluate_js("Boolean(window.feinlistReady)"):break
                time.sleep(.1)
            else:raise TimeoutError("Readiness")
            complete=threading.Event()
            def receive(value):report.clear();report.update(value);complete.set()
            window.evaluate_js((ROOT/"tests/enrichment_live.js").read_text(encoding="utf-8"),callback=receive)
            if not complete.wait(240):raise TimeoutError("Public Steam UI check timed out")
        except Exception as error:report.update(ok=False,error=type(error).__name__)
        finally:
            report.update(database=str(api._store.path.relative_to(ROOT)),working_files_unchanged=before==protected_files(),key_file_created=api._catalog.key_file.exists())
            report["ok"]=report.get("ok",False) and report["working_files_unchanged"] and not report["key_file_created"]
            (ROOT/".cache/iteration10_1/public-ui-result.json").write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf-8")
            window.destroy()
    webview.start(check,gui="edgechromium",private_mode=False,storage_path=str(folder/"webview"))
    print(json.dumps(report,ensure_ascii=True));return 0 if report["ok"] else 1


if __name__=="__main__":raise SystemExit(run())
