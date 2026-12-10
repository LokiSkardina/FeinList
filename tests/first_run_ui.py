"""Opt-in first-run journeys in hidden WebView2, using an isolated library."""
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
from feinlist.local_content import BOOT_HTML,open_local_content
from tests.metadata_fixtures import StoreHTTP
from tests.test_importers import csv_fixture
from tests.steam_fixtures import SteamHTTP,STEAM_ID,game


class JourneyHTTP(StoreHTTP):
    def __init__(self):
        super().__init__();self.steam=SteamHTTP([game(620,'Portal 2',played=120),game(400,'Portal')])
        self.rows={'620':{'name':'Portal 2'},'400':{'name':'Portal'}}
    def request(self,provider,url,**kwargs):
        if 'GetOwnedGames' in url or 'ResolveVanityURL' in url:return self.steam.request(provider,url,**kwargs)
        if provider=='omdb':
            self.calls.append((provider,url,kwargs))
            if kwargs.get('image'):return self.poster,'image/png'
            params=kwargs.get('params') or {}
            titles={'tt9000041':'First Journey Film','tt9000042':'Next Journey Film'}
            ident=params.get('i') or next((key for key,title in titles.items() if title==params.get('s',params.get('t'))),'tt9000041')
            row=dict(Title=titles[ident],Year='2001',Type='movie',imdbID=ident,Poster='https://m.media-amazon.com/images/M/'+ident+'.png',Genre='Drama',Plot='A young explorer travels with her friends and discovers their forgotten history.')
            return {'Response':'True','Search':[row],'totalResults':'1'} if 's' in params else {'Response':'True',**row}
        return super().request(provider,url,**kwargs)


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--repro',action='store_true');parser.add_argument('--visible',action='store_true');args=parser.parse_args()
    folder=ROOT/'.cache/first-run-20261107'/('ui-'+uuid4().hex[:8]);folder.mkdir(parents=True)
    api=LibraryAPI(folder/'library.sqlite3',ROOT);http=JourneyHTTP();api._catalog.http=http
    report={'ok':False,'checks':[],'observed':{}}
    def ok(value):
        if not value['ok']:raise RuntimeError(value['error']['message'])
        return value['data']
    def check(value,label):
        if not value:raise AssertionError(label)
        report['checks'].append(label)
    import webview
    window=webview.create_window('FeinList isolated first run',html=BOOT_HTML,js_api=api,hidden=not args.visible,focus=False,width=1360,height=940)
    api._bind_window(window)
    def js(script):
        done=threading.Event();result={}
        window.evaluate_js('Promise.resolve().then(()=>eval('+json.dumps(script)+'))',callback=lambda value:(result.update(value=value),done.set()))
        if not done.wait(15):raise TimeoutError('Browser script')
        return result['value']
    def wait(predicate):
        deadline=time.monotonic()+15
        while time.monotonic()<deadline:
            if predicate():return
            time.sleep(.05)
        raise TimeoutError('State')
    def capture(name):
        if not args.visible:return
        from System import Action
        from System.IO import FileStream,FileMode,FileAccess
        from Microsoft.Web.WebView2.Core import CoreWebView2CapturePreviewImageFormat
        time.sleep(.3)
        stream=FileStream(str(folder/(name+'.png')),FileMode.Create,FileAccess.Write);tasks=[]
        try:
            window.native.Invoke(Action(lambda:tasks.append(window.native.webview.CoreWebView2.CapturePreviewAsync(CoreWebView2CapturePreviewImageFormat.Png,stream))))
            if not tasks[0].Wait(10000):raise TimeoutError('Capture')
        finally:stream.Dispose()
    def work():
        try:
            if not window.events.loaded.wait(20):raise TimeoutError('Bootstrap')
            open_local_content(window,api._assets);wait(lambda:js('Boolean(window.feinlistReady)&&appState.loaded'))
            check(ok(api.get_library())['total']==0,'First launch has an empty library')
            report['observed']['direct_import']=js('!!document.querySelector("[data-open-import]")')
            if not args.repro:
                js('document.querySelector("[data-open-import]").click();true')
                check(js('document.querySelector("#transfer-dialog").open&&!document.querySelector("#settings-dialog").open'),'Import opens without visiting Settings')
                check(js('!!document.querySelector("#transfer-dialog [data-import-library=screen_csv]")&&!!document.querySelector("#transfer-dialog [data-open-steam-import]")'),'Home offers existing Screen and Games import methods')
                capture('import-chooser')
                api._transfer_picker=lambda *args:None
                js('document.querySelector("#transfer-dialog [data-import-library=screen_csv]").click();true')
                wait(lambda:js('!transferState.busy'))
                check(js('document.querySelector("#transfer-dialog").open&&!transferState.preview'),'Canceling file selection keeps the chooser usable')
                js('document.querySelector("#transfer-dialog").close();true')
                capture('empty-library')
            # Exercise the current Settings route as well as the new shortcut.
            js('(async()=>{settingsState.tab="transfer";await openSettings();return true;})()')
            path=folder/'kinopoisk.tsv';path.write_bytes(csv_fixture([{'Title':'Тестовый фильм','Original Title':'First Journey Film','Year':'2001'}]))
            api._transfer_picker=lambda *args:path
            js('document.querySelector("[data-import-library=screen_csv]").click();true')
            wait(lambda:js('!!transferState.preview&&!transferState.busy'))
            check(js('transferState.preview.total===1'),'Kinopoisk is recognized without column mapping')
            check(ok(api.get_library())['total']==0,'Preview does not modify the library')
            api._completion._accept=True
            js('document.querySelector("#import-confirm").click();true')
            wait(lambda:js('!transferState.busy&&!document.querySelector("#transfer-dialog").open'))
            report['observed']['settings_after_import']=js('document.querySelector("#settings-dialog").open')
            for _ in range(3):api._completion.step()
            js('(async()=>{document.querySelector("#settings-dialog").close();await refreshCompletion();return true;})()')
            report['observed']['no_key_summary']=js('document.querySelector("#automatic-completion").textContent')
            report['observed']['no_key_state']=api._completion.status()
            check(len(http.calls)==0,'Import without a film catalog makes no network requests')
            check(ok(api.get_library())['total']==1,'Offline import retains the work')
            capture('no-catalog')
            if not args.repro:
                check(report['observed']['direct_import'],'Empty library offers a direct import action')
                check(not report['observed']['settings_after_import'],'Successful import returns to the library')
                check('connected source' in report['observed']['no_key_summary'],'Missing catalog is explained without calling it an outage')
                js('document.querySelector("[data-completion-sources]").click();true')
                wait(lambda:js('document.querySelector("#settings-dialog").open'))
                check(js('settingsState.tab==="sources"'),'Missing catalog action opens Sources directly')
                js('document.querySelector("#source-add").click();document.querySelector("[data-source-add=omdb]").click();document.querySelector("#key-omdb").value="fixture-only";document.querySelector("#key-omdb").dispatchEvent(new Event("input",{bubbles:true}));document.querySelector("[data-key-form=omdb]").requestSubmit();true')
                wait(lambda:js('!settingsState.busy&&settingsState.sources.omdb?.saved'))
                js('document.querySelector("#settings-dialog").close();document.querySelector("[data-completion-resume]").click();true')
                wait(lambda:api._completion.status()['state']=='queued')
                for _ in range(4):api._completion.step()
                first=ok(api.get_library())['items'][0]
                check(ok(api.get_item(first['id']))['has_cover'],'Connecting a source and Retry fills the existing imported work')
                check(len(api._completion._jobs())==1,'Retry reuses the original queue without reimport')
                api.start_automatic_completion()
                # Existing IMDb importer and real OMDb adapter, controlled HTTP.
                path=folder/'imdb.csv';path.write_text('Const,Title,Title Type,Year\ntt9000042,Next Journey Film,movie,2001\n',encoding='utf-8')
                api._transfer_picker=lambda *args:path
                js('(async()=>{settingsState.tab="transfer";await openSettings();document.querySelector("[data-import-library=screen_csv]").click();return true;})()')
                wait(lambda:js('!!transferState.preview&&!transferState.busy'))
                check(js('transferState.preview.info.profile==="IMDb"'),'IMDb export is recognized without mapping')
                js('document.querySelector("#import-confirm").click();true')
                wait(lambda:js('!transferState.busy&&!document.querySelector("#transfer-dialog").open'))
                ids=js('transferState.importedIds')
                wait(lambda:all(ok(api.get_item(ident))['has_cover'] for ident in ids))
                check(True,'One IMDb confirmation starts completion and saves a poster without Apply')
                check(js('appState.route==="screen"&&!document.querySelector("dialog[open]")'),'Imported films are shown in Screen')
                repeat=ok(api.prepare_library_import('screen_csv'))
                check(repeat['counts']['selected']==0,'Repeated IMDb import does not select duplicates')
                ok(api.discard_library_import(repeat['token']))
                js('(async()=>{history.replaceState(null,"","#games");await route();document.querySelector("[data-open-import]").click();return true;})()')
                check(js('!document.querySelector("#transfer-dialog [data-import-library=screen_csv]")'),'Games shortcut shows only relevant import methods')
                js('document.querySelector("[data-open-title-import]").click();true')
                check(js('!!document.querySelector("#import-title-list")'),'Existing paste-a-game-list flow is directly accessible')
                js('document.querySelector("#transfer-dialog").close();document.querySelector("[data-open-import]").click();true')
                ok(api.save_api_key('steam','fixture-only'))
                js('document.querySelector("#transfer-dialog [data-open-steam-import]").click();true')
                wait(lambda:js('steamDialog.open&&!steamState.busy'))
                check(js('!document.querySelector("#transfer-dialog").open'),'Steam starts without a second chooser left underneath')
                js('document.querySelector("#steam-profile").value='+json.dumps(STEAM_ID)+';document.querySelector("#steam-profile").dispatchEvent(new Event("input",{bubbles:true}));document.querySelector("#steam-profile-form").requestSubmit();true')
                wait(lambda:js('!!steamState.preview&&!steamState.busy'))
                check(js('steamState.preview.total===2'),'Steam preview shows the controlled account library')
                js('document.querySelector("#steam-confirm").click();true')
                wait(lambda:js('!steamState.busy&&!steamDialog.open'))
                ids+=js('steamState.importedIds')
                wait(lambda:all(ok(api.get_item(ident))['has_cover'] for ident in ids))
                check(js('appState.route==="games"&&!document.querySelector("dialog[open]")'),'Steam import returns directly to Games')
                check(True,'Steam posters and years are saved automatically after one confirmation')
                wait(lambda:api._completion.status()['state']=='done')
                js('(async()=>{await refreshCompletion();return true;})()')
                # Hidden windows do not consistently activate lazy images.
                js('document.querySelectorAll(".cover img").forEach(img=>img.loading="eager");true')
                wait(lambda:js('[...document.querySelectorAll(".cover img")].length===2&&[...document.querySelectorAll(".cover img")].every(img=>img.complete&&img.naturalWidth===600)'))
                check(True,'Saved official poster files decode and display in the library grid')
                capture('completed-games')
                # Reload the real web frontend and reopen SQLite through a fresh API.
                api._completion.close(wait=True)
                fresh=LibraryAPI(folder/'library.sqlite3',ROOT)
                records=ok(fresh.get_library())['items']
                check(len(records)==4 and all(ok(fresh.get_item(row['id']))['has_cover'] for row in records),'Fresh SQLite connection retains all four posters')
                window.evaluate_js('window.firstRunReloadMarker=true;setTimeout(()=>location.reload(),0);true')
                wait(lambda:window.evaluate_js('!window.firstRunReloadMarker&&Boolean(window.feinlistReady)&&appState.loaded'))
                check(js('appState.items.length===2&&appState.items.every(item=>item.has_cover)'),'Reloaded WebView2 displays saved game covers')
                # Blank/filtered states must retain Add and search-reset semantics.
                js('appState.query="NoSuchFixture";loadItems();true');wait(lambda:js('!appState.pending'))
                check(js('!!document.querySelector("#reset-filters")&&!document.querySelector("[data-open-import]")'),'No search results is not misrepresented as an empty library')
                calls=len(http.calls)
                js('(async()=>{settingsState.tab="transfer";await openSettings();document.querySelector("#import-titles").click();document.querySelector("#import-title-list").value="Title-only game";document.querySelector("#import-title-list").dispatchEvent(new Event("input",{bubbles:true}));document.querySelector("#import-titles-form").requestSubmit();return true;})()')
                wait(lambda:js('!!transferState.preview&&!transferState.busy'))
                js('document.querySelector("#import-confirm").click();true')
                wait(lambda:js('!transferState.busy&&!document.querySelector("#transfer-dialog").open'))
                # Restart the worker after the frontend reload.
                api.start_automatic_completion()
                wait(lambda:api._completion.status()['state']=='done')
                check(ok(api.get_library())['total']==5,'Pasted game list imports without a metadata key')
                check(api._completion.status()['counts'].get('not_configured')==1 and len(http.calls)==calls,'Title-only games without RAWG report a missing connection and make no hidden requests')
                check(js('appState.query===""&&appState.items.length===3'),'Import clears stale search filters so new works are visible')
                report['posters']=len(records)
            report['ok']=True
        except Exception as error:report['error']=type(error).__name__+': '+str(error)
        finally:
            api._completion.close(wait=True)
            (folder/'report.json').write_text(json.dumps(report,indent=2),encoding='utf-8');window.destroy()
    webview.start(work,gui='edgechromium',private_mode=True,storage_path=str(folder/'webview'),http_server=False)
    print(json.dumps(report));print('Report:',str(folder.relative_to(ROOT)))
    return 0 if report['ok'] else 1


if __name__=='__main__':raise SystemExit(main())
