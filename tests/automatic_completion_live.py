"""Opt-in hidden full-app checks and bounded public-source experiment. No personal keys."""
import argparse
import csv
import hashlib
import io
import json
import os
from pathlib import Path
import sys
import threading
import time

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
os.environ['TEMP']=os.environ['TMP']=str(ROOT/'.cache/tmp')
os.environ['PYWEBVIEW_LOG']='error'
from feinlist.api import LibraryAPI
from feinlist.catalog_http import HTTPSClient, CatalogError

GAMES=[(620,'Portal 2'),(400,'Portal'),(220,'Half-Life 2'),(500,'Left 4 Dead'),(550,'Left 4 Dead 2'),(440,'Team Fortress 2'),(570,'Dota 2'),(730,'Counter-Strike 2'),(10,'Counter-Strike'),(70,'Half-Life'),(80,'Counter-Strike: Condition Zero'),(240,'Counter-Strike: Source'),(300,'Day of Defeat: Source'),(320,'Half-Life 2: Deathmatch'),(340,'Half-Life 2: Lost Coast'),(360,'Half-Life Deathmatch: Source'),(380,'Half-Life 2: Episode One'),(420,'Half-Life 2: Episode Two'),(4000,"Garry's Mod"),(377160,'Fallout 4'),(292030,'The Witcher 3: Wild Hunt'),(1245620,'ELDEN RING'),(1091500,'Cyberpunk 2077'),(1145360,'Hades'),(367520,'Hollow Knight')]


class PublicHTTP(HTTPSClient):
    def __init__(self):super().__init__();self.counts={}
    def request(self,provider,url,**kwargs):
        if provider not in ('steam','tvmaze'):raise AssertionError('Only keyless sources are allowed')
        self.counts[provider]=self.counts.get(provider,0)+1
        return super().request(provider,url,**kwargs)


def table(headers,rows):
    stream=io.StringIO();writer=csv.writer(stream);writer.writerow(headers);writer.writerows(rows)
    return stream.getvalue().encode('utf-8')


def run():
    parser=argparse.ArgumentParser();parser.add_argument('--live',action='store_true');parser.add_argument('--name');args=parser.parse_args()
    folder=ROOT/'.cache/automatic-library'/(args.name or ('live' if args.live else 'ui'))
    folder.mkdir(parents=True,exist_ok=True)
    if (folder/'library.sqlite3').exists():raise RuntimeError('Existing test library preserved; choose a fresh test directory')
    api=LibraryAPI(folder/'library.sqlite3',ROOT)
    def ok(response):
        if not response['ok']:raise RuntimeError(response['error']['message'])
        return response['data']
    ok(api.get_library())
    if args.live:http=PublicHTTP();api._catalog.http=http
    else:
        from tests.metadata_fixtures import StoreHTTP
        from tests.test_enrichment import Adapter,candidate
        http=StoreHTTP();api._catalog.http=http
        ok(api.save_api_key('tmdb','fixture-only'))
        adapter=Adapter([candidate(title='Verified Movie'),candidate(title='Remake',year=2001,number='movie:52'),candidate(title='Remake',year=2020,number='movie:53')])
        original=api._catalog._adapter_provider
        api._catalog._adapter_provider=lambda name:adapter if name=='tmdb' else original(name)
        http.rows['620']={'name':'Portal 2'}
    import webview
    # In this host WebView2's localhost navigation is blocked. Loading the
    # identical scripts inline still exercises the real DOM/bridge and decoder.
    import re
    html=(ROOT/'web/index.html').read_text(encoding='utf-8')
    html=re.sub(r'<meta http-equiv="Content-Security-Policy"[^>]+>','',html)
    html=html.replace('<head>','<head><base href="http://127.0.0.1/">')
    html=re.sub(r'<script src="([^"]+)" defer></script>',lambda m:'<script>'+ (ROOT/'web'/m[1]).read_text(encoding='utf-8')+'</script>',html)
    html=html.replace('<link rel="stylesheet" href="styles.css">','<style>'+(ROOT/'web/styles.css').read_text(encoding='utf-8')+'</style>')
    # Defer inline scripts until the document exists, as the real index does.
    scripts=re.findall(r'<script>(.*?)</script>',html,re.S)
    html=re.sub(r'<script>.*?</script>','',html,flags=re.S)
    html=html.replace('</body>',''.join('<script>'+s+'</script>' for s in scripts)+'</body>')
    window=webview.create_window('FeinList hidden automatic completion check',html=html,js_api=api,hidden=True,focus=False,width=1360,height=940)
    api._bind_window(window);report={'ok':False,'mode':'public' if args.live else 'fixtures'}
    def js(script):
        done=threading.Event();value={}
        window.evaluate_js(script,callback=lambda result:(value.update(result=result),done.set()))
        if not done.wait(20):raise TimeoutError('JavaScript check')
        return value.get('result')
    def imported(path,kind):
        api._transfer_picker=lambda *unused:path
        preview=ok(api.prepare_library_import(kind))
        if preview.get('stage')=='mapping':preview=ok(api.map_import_columns(preview['token'],preview['config']))
        return ok(api.confirm_library_import(preview['token'],preview['revision'],True))
    def work():
        try:
            if not window.events.loaded.wait(25):raise TimeoutError('WebView2 load')
            for _ in range(200):
                if window.evaluate_js('Boolean(window.feinlistReady)'):break
                time.sleep(.05)
            else:raise TimeoutError('Full application readiness')
            report['empty_first_launch']=ok(api.get_library())['total']==0
            # Real browser image decoding remains enabled in both modes.
            api.start_automatic_completion()
            if args.live:
                # Public index selects 25 real TV works and their supplied IDs.
                shows=http.request('tvmaze','https://api.tvmaze.com/shows',params={'page':0})
                series=[row for row in shows if row.get('type')!='Animation' and (row.get('externals') or {}).get('imdb')][:25]
                path=folder/'imdb.csv';path.write_bytes(table(['Const','Title','Title Type','Year'],[(r['externals']['imdb'],r['name'],'tvSeries',str(r.get('premiered') or '')[:4]) for r in series]))
                first=imported(path,'screen_csv')
                path=folder/'games.csv';path.write_bytes(table(['Name','AppID'],[(name,appid) for appid,name in GAMES]))
                api._transfer_picker=lambda *unused:path
                preview=ok(api.prepare_library_import('game_csv'));config=preview['config'];config.update(mapping={'title':0,'source_id':1},id_type='steam')
                preview=ok(api.map_import_columns(preview['token'],config));second=ok(api.confirm_library_import(preview['token'],preview['revision'],True))
                report['imported']=len(first['item_ids'])+len(second['item_ids'])
            else:
                from tests.test_importers import csv_fixture
                path=folder/'kinopoisk.tsv';path.write_bytes(csv_fixture([{'Title':'Проверенный фильм','Original Title':'Verified Movie','Year':'2001'},{'Title':'Ремейк','Original Title':'Remake','Year':''}]))
                result=imported(path,'screen_csv');report['imported']=result['added']
                ok(api.add_item({'title':'Portal 2','category':'game','source_provider':'steam','source_id':'620','status':'played'}))
            deadline=time.monotonic()+(540 if args.live else 30)
            while time.monotonic()<deadline:
                jobs=api._completion._jobs()
                if jobs and not any(json.loads(r['payload'])=='queued' for r in jobs):break
                time.sleep(.2)
            else:raise TimeoutError('Bounded automatic completion experiment')
            report['jobs']=[]
            counts={};primary={'completed':0,'partial':0,'empty':0}
            with api._store._connection() as c:
                for row in c.execute("SELECT w.state,w.message,w.snapshot FROM matching_work w JOIN matching_requests r ON r.job_id=w.job_id AND r.ordinal=-1 AND r.request_key='automatic-completion'"):
                    counts[row['state']]=counts.get(row['state'],0)+1;snapshot=json.loads(row['snapshot'])
                    report['jobs'].append({'title':snapshot['title'],'state':row['state'],'reason':row['message']})
            items=ok(api.get_library())['items']
            for item in items:
                primary['completed' if item['release_year'] and item['has_cover'] else 'partial' if item['release_year'] or item['has_cover'] else 'empty']+=1
            report.update(counts=counts,actual_saved=primary,total=len(items),requests=http.counts if args.live else len(http.calls))
            checks=js("""(async()=>{
              await refreshCompletion(); const checks=[];
              if(document.querySelector('#automatic-completion').hidden)throw Error('Missing completion summary');checks.push('Summary visible');
              await openSettings();settingsState.tab='transfer';renderSettings();
              if(!document.querySelector('#automatic-completion-enabled').checked)throw Error('Default setting is off');checks.push('Default setting enabled');
              document.querySelector('#settings-dialog').close();
              await route();await refreshCompletion();checks.push('Library remains usable');
              document.querySelector('#automatic-completion').hidden=true;
              await refreshCompletion();
              if(!document.querySelector('#automatic-completion').hidden)throw Error('Dismissed summary reopened without progress');checks.push('Dismissed summary stays hidden');
              const job=completionState.value.job;
              await openEnrichment();matchingState.batch=await callApi('get_matching_job',job,0,true);matchingState.stage='review';renderMatchingBatch();
              const originalCall=callApi;let release,waiting=false;
              const gate=new Promise(resolve=>{release=resolve;});
              callApi=async(method,...args)=>{if(method==='get_matching_job'){waiting=true;await gate;}return originalCall(method,...args);};
              try{
                const pending=refreshCompletion();
                for(let n=0;n<100&&!waiting;n++)await new Promise(resolve=>setTimeout(resolve,10));
                if(!waiting)throw Error('History refresh not started');
                matchingDialog.close();await new Promise(resolve=>setTimeout(resolve,20));
                await openEnrichment();const listing=matchingState.listing;
                release();await pending;
                if(matchingState.batch||matchingState.listing!==listing)throw Error('Stale history refresh changed a new selection');
                checks.push('Late history result cannot overwrite a reopened selection');
              }finally{release();callApi=originalCall;matchingDialog.close();}
              return checks;
            })()""")
            report['ui_checks']=checks;report['ok']=True
        except Exception as error:
            report['error']=type(error).__name__+': '+str(error)
            try:report['browser']=window.evaluate_js("({ready:document.readyState,bridge:!!window.pywebview?.api,body:document.body?.innerText.slice(0,500),scripts:[...document.scripts].map(s=>s.src),url:location.href})")
            except Exception:pass
        finally:
            api._completion.close(wait=True)
            (folder/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
            window.destroy()
    webview.start(work,gui='edgechromium',private_mode=True,storage_path=str(folder/'webview'),http_server=True)
    print(json.dumps({k:v for k,v in report.items() if k!='jobs'},ensure_ascii=True))
    return 0 if report['ok'] else 1


if __name__=='__main__':raise SystemExit(run())
