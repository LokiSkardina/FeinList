"""Opt-in cover flow for one fixed public Steam AppID. No keys or user data."""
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


class BoundedHTTP(HTTPSClient):
    def __init__(self):super().__init__();self.count=0
    def request(self,*args,**kwargs):
        self.count+=1
        if self.count>8:raise CatalogError('test_limit','The public sample reached its request budget.')
        return super().request(*args,**kwargs)


def run():
    import webview
    before=protected_files();folder=ROOT/'.cache/iteration10_2'/('public-'+uuid4().hex[:10]);folder.mkdir(parents=True)
    report={'ok':False,'error':'UI check did not finish'}
    api=LibraryAPI(folder/'library.sqlite3',ROOT);api._catalog.http=BoundedHTTP()
    # Empty, isolated configuration. Steam metadata uses only the public AppID.
    webview.settings['OPEN_EXTERNAL_LINKS_IN_BROWSER']=False
    webview.settings['ALLOW_DOWNLOADS']=False
    window=webview.create_window('FeinList — isolated public cover check',url=api._assets,js_api=api,width=1360,height=940,min_size=(980,720),background_color='#101113',text_select=False)
    api._bind_window(window)
    def check():
        try:
            for _ in range(250):
                if window.evaluate_js('Boolean(window.feinlistReady)'):break
                time.sleep(.1)
            else:raise TimeoutError('Readiness')
            finished=threading.Event()
            def receive(value):report.clear();report.update(value);finished.set()
            window.evaluate_js((ROOT/'tests/integration_live.js').read_text(encoding='utf-8'),callback=receive)
            if not finished.wait(120):raise TimeoutError('Public cover check deadline')
        except Exception as error:report.update(ok=False,error=type(error).__name__)
        finally:
            report.update(database=str(api._store.path.relative_to(ROOT)),requests=api._catalog.http.count,working_files_unchanged=before==protected_files(),key_file_created=api._catalog.key_file.exists())
            report['ok']=bool(report.get('ok') and report['working_files_unchanged'] and not report['key_file_created'])
            (ROOT/'.cache/iteration10_2/public-cover-result.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
            window.destroy()
    webview.start(check,gui='edgechromium',private_mode=True,storage_path=str(folder/'webview'))
    print(json.dumps(report,ensure_ascii=True));return 0 if report['ok'] else 1


if __name__=='__main__':raise SystemExit(run())
