"""Real WebView2 startup with local CSS/JS/covers and deliberately offline catalogs."""
import json
import os
from pathlib import Path
import sys
import threading
import time
from uuid import uuid4

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
os.environ['TEMP']=os.environ['TMP']=str(ROOT/'.cache/tmp')
os.environ['PYWEBVIEW_LOG']='error'
from feinlist.api import LibraryAPI
from feinlist.catalog_http import CatalogError
from feinlist.local_content import BOOT_HTML,ORIGIN,open_local_content


class OfflineHTTP:
    def __init__(self):self.calls=0
    def request(self,*args,**kwargs):
        self.calls+=1
        raise CatalogError('connection','The catalog is offline. Your local library remains available.')


def main():
    import webview
    folder=ROOT/'.cache/offline-startup'/('ui-'+uuid4().hex[:8]);folder.mkdir(parents=True)
    api=LibraryAPI(folder/'library.sqlite3',ROOT);http=OfflineHTTP();api._catalog.http=http
    report={'ok':False,'checks':[]}
    def ok(value):
        if not value['ok']:raise RuntimeError(value['error']['message'])
        return value['data']
    movie=ok(api.add_item({'category':'movie','title':'Offline movie','description':'Saved locally.','release_year':2024,'status':'completed'}))
    window=webview.create_window('FeinList hidden offline startup check',html=BOOT_HTML,js_api=api,hidden=True,focus=False,width=1360,height=940)
    api._bind_window(window)
    def check(value,label):
        if not value:raise AssertionError(label)
        report['checks'].append(label)
    def ready():
        deadline=time.monotonic()+20
        while time.monotonic()<deadline:
            if window.evaluate_js('Boolean(window.feinlistReady)'):return
            time.sleep(.05)
        raise TimeoutError('Local document readiness')
    def js(script):
        done=threading.Event();value={}
        window.evaluate_js('Promise.resolve().then(()=>eval('+json.dumps(script)+'))',callback=lambda result:(value.update(result=result),done.set()))
        if not done.wait(15):raise TimeoutError('JavaScript check')
        if isinstance(value.get('result'),dict) and value['result'].get('error'):raise RuntimeError(value['result']['error'])
        return value.get('result')
    def work():
        try:
            if not window.events.loaded.wait(20):raise TimeoutError('Bootstrap')
            open_local_content(window,api._assets);ready()
            window.evaluate_js("window.localProblems=[];addEventListener('error',e=>localProblems.push(e.message));addEventListener('securitypolicyviolation',e=>localProblems.push(e.violatedDirective))")
            check(window.evaluate_js('location.origin')==ORIGIN,'App opens at its in-process local origin')
            check(window.evaluate_js("getComputedStyle(document.body).backgroundColor==='rgb(16, 17, 19)'"),'Real external CSS loaded')
            check(window.evaluate_js("!document.querySelector('#open-add').disabled"),'Real external JavaScript initialized the library')
            check('Offline movie' in window.evaluate_js('document.body.innerText'),'Existing library is visible without catalog access')
            check(http.calls==0,'Startup made no catalog requests for the existing library')
            api.start_automatic_completion()
            game=ok(api.add_item({'category':'game','title':'Portal 2','source_provider':'steam','source_id':'620','status':'played'}))
            deadline=time.monotonic()+10
            while time.monotonic()<deadline and api._completion.status().get('state')!='blocked':time.sleep(.05)
            check(api._completion.status().get('state')=='blocked','Offline completion pauses with a reason')
            check(window.evaluate_js('window.feinlistReady===true'),'Catalog failure leaves the interface running')
            added=js("callApi('add_item',{title:'Added while offline',category:'movie',status:'paused',description:'Kept offline.'})")
            check(added['title']=='Added while offline','Manual add works through the real bridge while offline')
            api._file_picker=lambda:ROOT/'tests/fixtures/sample.png'
            cover=ok(api.choose_cover());saved=ok(api.set_cover(movie['id'],cover['token']))
            check(saved['has_cover'],'A custom poster is decoded and saved while offline')
            check(not api._decode_image('data:image/png;base64,YmFkaW1hZ2U=')['ok'],'Corrupt compressed image data is rejected by the real decoder')
            js("(async()=>{history.replaceState(null,'','#screen');await route();return true;})()")
            check('Offline movie' in window.evaluate_js('document.body.innerText'),'Screen opens without a connection')
            check(js("(async()=>{const images=[...document.querySelectorAll('.media-card img')];images.forEach(i=>i.loading='eager');await Promise.all(images.map(i=>i.complete?Promise.resolve():new Promise((r,j)=>{i.onload=r;i.onerror=()=>j(Error('Local image failed'));})));return images.some(i=>i.naturalWidth>0);})()"),'Local posters load through the resource handler')
            js("(async()=>{await openSettings();settingsState.tab='transfer';renderSettings();return true;})()")
            check(window.evaluate_js("!!document.querySelector('#automatic-completion-enabled')"),'Settings are accessible offline')
            js("document.querySelector('#settings-dialog').close();true")
            window.load_url(ORIGIN+'/?restart=1#games');ready()
            check('Portal 2' in window.evaluate_js('document.body.innerText'),'Reload opens Games with saved data offline')
            check(ok(api.get_item(game['id']))['status']=='played','Saved status survives offline reload')
            resources=window.evaluate_js("performance.getEntriesByType('resource').map(r=>({url:r.name,bytes:r.decodedBodySize,status:r.responseStatus}))")
            check(not any('127.0.0.1' in r['url'] or 'localhost' in r['url'] for r in resources),'No interface request uses localhost or a TCP server')
            check(all(r['bytes']>0 or r.get('status') in (200,304) for r in resources if r['url'].endswith(('.js','.css'))),'Scripts and styles load locally, including cached responses')
            report.update(ok=True,offline_catalog_requests=http.calls,resources=resources)
        except Exception as error:
            report['error']=str(error)
            try:report['page']=window.evaluate_js('({url:location.href,text:document.body.innerText.slice(0,500)})')
            except Exception:pass
            try:report['problems']=window.evaluate_js('window.localProblems');report['promise_probe']=js('Promise.resolve({probe:true})')
            except Exception as e:report['probe_error']=str(e)
        finally:
            api._completion.close(wait=True)
            (folder/'report.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
            window.destroy()
    webview.start(work,gui='edgechromium',private_mode=True,storage_path=str(folder/'webview'),http_server=False)
    print(json.dumps({k:v for k,v in report.items() if k!='resources'}));print('Report:',folder.relative_to(ROOT))
    return 0 if report['ok'] else 1


if __name__=='__main__':raise SystemExit(main())
