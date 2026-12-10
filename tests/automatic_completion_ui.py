"""Hidden real-WebView2 interactions with a gated, offline source fixture."""
import argparse
import json
import os
from pathlib import Path
import sys
import threading
import time
from uuid import uuid4

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
os.environ['TEMP']=os.environ['TMP']=str(ROOT/'.cache/tmp')
os.environ['PYWEBVIEW_LOG']='error'
from feinlist.api import LibraryAPI
from feinlist.catalog_http import CatalogError
from feinlist.local_content import BOOT_HTML,open_local_content
from tests.metadata_fixtures import StoreHTTP


class GateHTTP(StoreHTTP):
    def __init__(self):super().__init__();self.entered=threading.Event();self.release=threading.Event();self.hold=True
    def request(self,provider,url,**kwargs):
        if self.hold and not kwargs.get('image'):
            self.hold=False;self.entered.set()
            if not self.release.wait(25):raise TimeoutError('Fixture gate')
        return super().request(provider,url,**kwargs)
    def reset(self):self.hold=True;self.entered.clear();self.release.clear()


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--repro',action='store_true');args=parser.parse_args()
    folder=ROOT/'.cache/practical-qa-20261106'/('controls-'+uuid4().hex[:8]);folder.mkdir(parents=True)
    api=LibraryAPI(folder/'library.sqlite3',ROOT);http=GateHTTP();api._catalog.http=http
    report={'ok':False,'checks':[]}
    def ok(result):
        if not result['ok']:raise RuntimeError(result['error']['message'])
        return result['data']
    def check(value,label):
        if not value:raise AssertionError(label)
        report['checks'].append(label)
    import webview
    window=webview.create_window('FeinList hidden completion controls',html=BOOT_HTML,js_api=api,hidden=True,focus=False,width=1360,height=940)
    api._bind_window(window)
    def js(script):
        done=threading.Event();result={}
        window.evaluate_js('Promise.resolve().then(()=>eval('+json.dumps(script)+'))',callback=lambda v:(result.update(value=v),done.set()))
        if not done.wait(15):raise TimeoutError('Browser script')
        return result['value']
    def wait(predicate):
        deadline=time.monotonic()+15
        while time.monotonic()<deadline:
            if predicate():return
            time.sleep(.05)
        raise TimeoutError('State')
    def add(number):
        http.rows[str(number)]={'name':'Controlled game '+str(number)}
        return ok(api.add_item({'category':'game','title':'Controlled game '+str(number),'source_provider':'steam','source_id':str(number),'status':'played'}))
    def batch(numbers):
        api._completion._accept=False
        items=[add(n) for n in numbers]
        api._completion._accept=True;api._completion.enqueue([i['id'] for i in items])
        return items
    def work():
        try:
            if not window.events.loaded.wait(20):raise TimeoutError('Bootstrap')
            open_local_content(window,api._assets);wait(lambda:window.evaluate_js('Boolean(window.feinlistReady)'))
            api.start_automatic_completion();items=batch((901001,901002,901003))
            check(http.entered.wait(5),'Background request entered fixture gate')
            before=api._completion.status()
            js("(async()=>{await refreshCompletion();document.querySelector('[data-completion-history]').click();return true;})()")
            wait(lambda:js('matchingDialog.open&&!!matchingState.batch'))
            report['details_before']=before['state'];report['details_after']=api._completion.status()['state']
            report['details_caption']=js("document.querySelector('.matching-progress').textContent")
            if not args.repro:
                check(report['details_after']=='queued','Opening Details leaves automatic completion running')
                check('background' in report['details_caption'].lower(),'Details clearly describes background processing')
                check(js("!!document.querySelector('#matching-stop')"),'Details exposes Stop for the running background queue')
            js("matchingDialog.close();true");time.sleep(.2)
            report['after_close']=api._completion.status()['state']
            if not args.repro:check(report['after_close']=='queued','Closing Details does not stop background processing')
            http.release.set()
            if args.repro:report['ok']=True;return
            wait(lambda:all(json.loads(row['payload'])=='done' for row in api._completion._jobs()))
            check(all(ok(api.get_item(i['id']))['has_cover'] for i in items),'All gated works receive real-decoded saved posters')
            http.reset();next_items=batch((901004,901005))
            check(http.entered.wait(5),'Second request gate entered')
            js("(async()=>{await refreshCompletion();document.querySelector('[data-completion-history]').click();return true;})()")
            wait(lambda:js('matchingDialog.open&&!!matchingState.batch'))
            js("document.querySelector('#matching-stop').click();true")
            wait(lambda:api._completion.status()['state']=='paused')
            http.release.set();time.sleep(.3)
            calls=len(http.calls);time.sleep(.3)
            check(len(http.calls)==calls,'Stop in Details prevents subsequent background requests')
            js("matchingDialog.close();true");time.sleep(.1)
            js("(async()=>{await refreshCompletion();document.querySelector('[data-completion-resume]').click();return true;})()")
            wait(lambda:all(ok(api.get_item(i['id']))['has_cover'] for i in next_items))
            check(True,'Resume after Details Stop completes remaining works')
            check(all(ok(api.get_item(i['id']))['status']=='played' for i in items+next_items),'User statuses preserved')
            http.reset();last=batch((901006,901007));check(http.entered.wait(5),'Final request gate entered')
            ok(api.add_item({'category':'movie','title':'No connected movie source'}))
            js("(async()=>{await refreshCompletion();document.querySelector('[data-completion-stop]').click();return true;})()")
            wait(lambda:api._completion.status()['state']=='paused')
            js("(async()=>{await refreshCompletion();return true;})()")
            check(js("!!document.querySelector('[data-completion-resume]')"),'A later unsupported import cannot hide Resume')
            http.release.set();time.sleep(.2)
            js("document.querySelector('[data-completion-resume]').click();true")
            wait(lambda:all(ok(api.get_item(i['id']))['has_cover'] for i in last))
            check(True,'Earlier stopped work resumes after an unsupported import')
            http.hold=False
            for offset,(code,message) in enumerate((('rate_limited','The source request limit was reached.'),('http_401','The source key was not accepted.'),('http_403','The source denied access.'),('timeout','The source timed out.'),('connection','Could not connect to the catalog.'))):
                http.failure=CatalogError(code,message,60 if code=='rate_limited' else None)
                failed=batch((902000+offset*2,902001+offset*2))
                wait(lambda:api._completion.status()['state']=='blocked')
                count=len(http.calls);time.sleep(.3)
                check(len(http.calls)==count,'Blocked source stops subsequent requests: '+code)
                js("(async()=>{await refreshCompletion();return true;})()")
                check(message in js("document.querySelector('#automatic-completion').textContent"),'Concrete cause shown in UI: '+code)
                check(js("!document.querySelector('#open-add').disabled"),'Local interface usable during '+code)
                http.failure=None
                js("document.querySelector('[data-completion-resume]').click();true")
                wait(lambda:all(ok(api.get_item(i['id']))['has_cover'] for i in failed))
                check(True,'Explicit Resume recovers '+code)
            api._completion._accept=False
            custom=add(903001);placeholder=add(903002)
            api._file_picker=lambda:ROOT/'tests/fixtures/sample.png'
            cover=ok(api.choose_cover());custom=ok(api.set_cover(custom['id'],cover['token']))
            ok(api.set_cover(placeholder['id'],None,True))
            api._completion._accept=True;api._completion.enqueue([custom['id'],placeholder['id']])
            wait(lambda:all(ok(api.get_item(i['id']))['release_year'] for i in (custom,placeholder)))
            check(ok(api.get_item(custom['id']))['cover_path']==custom['cover_path'],'Custom poster survives real-decoded metadata completion')
            check(ok(api.get_item(placeholder['id']))['cover_mode']=='none','Explicit placeholder survives completion')
            from tests.steam_fixtures import SteamHTTP,STEAM_ID,game
            steam=SteamHTTP([game(620,'Portal 2',played=120),game(400,'Portal'),game(220,'Half-Life 2')])
            original_request=http.request
            def route_request(provider,url,**kwargs):
                return steam.request(provider,url,**kwargs) if 'GetOwnedGames' in url or 'ResolveVanityURL' in url else original_request(provider,url,**kwargs)
            http.request=route_request
            for number,title in ((620,'Portal 2'),(400,'Portal'),(220,'Half-Life 2')):http.rows[str(number)]={'name':title}
            ok(api.save_api_key('steam','fixture-only'))
            before=ok(api.get_library())['total']
            js("(async()=>{await openSteamImport();document.querySelector('#steam-profile').value='"+STEAM_ID+"';document.querySelector('#steam-profile-form').requestSubmit();return true;})()")
            wait(lambda:js('!!steamState.preview&&!steamState.busy'))
            check(js('steamState.preview.total===3'),'Steam profile import shows its controlled game list in real WebView2')
            check(ok(api.get_library())['total']==before,'Fetching Steam games does not import before confirmation')
            js("document.querySelector('#steam-confirm').click();true")
            wait(lambda:js('!steamDialog.open&&!steamState.busy'))
            imported=js('steamState.importedIds')
            wait(lambda:all(ok(api.get_item(ident))['has_cover'] for ident in imported))
            check(len(imported)==3 and ok(api.get_library())['total']==before+3,'One Steam import confirmation saves games and starts poster completion')
            check(ok(api.get_item(imported[0]))['status']=='played','Steam proposes and preserves Played without tracking hours')
            repeat=ok(api.prepare_steam_import(STEAM_ID));check(repeat['counts']['selected']==0,'Repeated Steam import does not select duplicates')
            report['ok']=True
        except Exception as error:report['error']=type(error).__name__+': '+str(error)
        finally:
            http.release.set();api._completion.close(wait=True)
            (folder/'report.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
            window.destroy()
    webview.start(work,gui='edgechromium',private_mode=True,storage_path=str(folder/'webview'),http_server=False)
    print(json.dumps(report));print('Report:',str(folder.relative_to(ROOT)))
    return 0 if report['ok'] else 1


if __name__=='__main__':raise SystemExit(main())
