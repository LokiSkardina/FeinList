"""Opt-in OMDb UX check: ten fixed public titles, isolated data, local key read only."""
import json
import os
import threading
import time
from pathlib import Path
from uuid import uuid4

ROOT=Path(__file__).resolve().parents[1]
os.environ['TEMP']=os.environ['TMP']=str(ROOT/'.cache/tmp')
os.environ['PYWEBVIEW_LOG']='error'

from feinlist.api import LibraryAPI
from feinlist.catalog_http import CatalogError, HTTPSClient
from tests.performance_run import protected_files
from tests.ux_fixtures import ANIMATION_WORKS


class BoundedHTTP(HTTPSClient):
    def __init__(self):super().__init__();self.count=0
    def request(self,*args,**kwargs):
        self.count+=1
        if self.count>100:raise CatalogError('test_limit','The isolated check reached its request budget.')
        return super().request(*args,**kwargs)


class LiveAPI(LibraryAPI):
    def test_request_count(self):return self._catalog.http.count
    def test_titles(self):return ANIMATION_WORKS


def run():
    import webview
    before=protected_files();folder=ROOT/'.cache/ux-review'/('omdb-live-'+uuid4().hex[:10]);folder.mkdir(parents=True)
    report={'ok':False,'error':'UI check did not finish'}
    # Never copy credentials into the isolated directory or expose them to JS.
    key=json.loads((ROOT/'.data/api_keys.json').read_text(encoding='utf-8')).get('omdb_api_key','').strip()
    if not key:
        print(json.dumps({'ok':False,'error':'OMDb key is not configured'}));return 1
    api=LiveAPI(folder/'library.sqlite3',ROOT);api._catalog.http=BoundedHTTP()
    api._catalog._keys=lambda:{'omdb_api_key':key}
    webview.settings['OPEN_EXTERNAL_LINKS_IN_BROWSER']=False
    webview.settings['ALLOW_DOWNLOADS']=False
    window=webview.create_window('FeinList — isolated OMDb UX check',url=api._assets,js_api=api,width=1360,height=940,min_size=(980,720),background_color='#101113',text_select=False)
    api._bind_window(window)
    def check():
        try:
            for _ in range(250):
                if window.evaluate_js('Boolean(window.feinlistReady)'):break
                time.sleep(.1)
            else:raise TimeoutError('Readiness')
            finished=threading.Event()
            def receive(value):report.clear();report.update(value);finished.set()
            window.evaluate_js((ROOT/'tests/ux_omdb_live.js').read_text(encoding='utf-8'),callback=receive)
            if not finished.wait(300):raise TimeoutError('OMDb check deadline')
        except Exception as error:report.update(ok=False,error=type(error).__name__)
        finally:
            report.update(database=str(api._store.path.relative_to(ROOT)),requests=api._catalog.http.count,working_files_unchanged=before==protected_files(),key_file_created=api._catalog.key_file.exists())
            report['ok']=bool(report.get('ok') and report['working_files_unchanged'] and not report['key_file_created'])
            (ROOT/'.cache/ux-review/omdb-live-result.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
            window.destroy()
    webview.start(check,gui='edgechromium',private_mode=False,storage_path=str(folder/'webview'))
    print(json.dumps(report,ensure_ascii=True));return 0 if report['ok'] else 1


if __name__=='__main__':raise SystemExit(run())
