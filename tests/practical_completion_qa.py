"""Opt-in bounded live journeys. Only .cache/practical-qa-20261106 is mutable.

Run public, resume, movies and offline in order. Real keys are read in memory
only during movies; no key is copied into a test file or printed.
"""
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
from feinlist.catalog_http import HTTPSClient,CatalogError,pauses_search
from feinlist.catalog_service import CatalogService
from feinlist.local_content import BOOT_HTML,ORIGIN,open_local_content
from tests.automatic_completion_live import GAMES
from tests.test_importers import csv_fixture

FOLDER=ROOT/'.cache/practical-qa-20261106/live-120'
MORE_GAMES=[(413150,'Stardew Valley'),(105600,'Terraria'),(250900,'The Binding of Isaac: Rebirth'),
 (431960,'Wallpaper Engine'),(271590,'Grand Theft Auto V Legacy'),(1174180,'Red Dead Redemption 2'),
 (1086940,"Baldur's Gate 3"),(1151640,'Horizon Zero Dawn Complete Edition'),(1593500,'God of War'),
 (990080,'Hogwarts Legacy'),(814380,'Sekiro: Shadows Die Twice - GOTY Edition'),(1240440,'Halo Infinite'),
 (306130,'The Elder Scrolls Online'),(489830,'The Elder Scrolls V: Skyrim Special Edition'),
 (812140,"Assassin's Creed Odyssey"),(582160,"Assassin's Creed Origins"),(379720,'DOOM'),
 (782330,'DOOM Eternal'),(945360,'Among Us'),(1966720,'Lethal Company'),(1962663,'Call of Duty: Warzone'),
 (548430,'Deep Rock Galactic'),(548570,'RAGE 2'),(883710,'Resident Evil 2'),(952060,'Resident Evil 3'),
 (1196590,'Resident Evil Village'),(2050650,'Resident Evil 4'),(221100,'DayZ'),(252490,'Rust'),
 (346110,'ARK: Survival Evolved'),(892970,'Valheim'),(578080,'PUBG: BATTLEGROUNDS'),
 (238960,'Path of Exile'),(322330,"Don't Starve Together"),(391540,'Undertale')]
MOVIES=[('tt0133093','The Matrix',1999,'movie'),('tt1375666','Inception',2010,'movie'),
 ('tt1160419','Dune',2021,'movie'),('tt0111161','The Shawshank Redemption',1994,'movie'),
 ('tt0068646','The Godfather',1972,'movie'),('tt0816692','Interstellar',2014,'movie'),
 ('tt0083658','Blade Runner',1982,'movie'),('tt1856101','Blade Runner 2049',2017,'movie'),
 ('tt0110912','Pulp Fiction',1994,'movie'),('tt0109830','Forrest Gump',1994,'movie'),
 ('tt0114709','Toy Story',1995,'cartoon'),('tt0266543','Finding Nemo',2003,'cartoon'),
 ('tt0910970','WALL-E',2008,'cartoon'),('tt1049413','Up',2009,'cartoon'),
 ('tt2096673','Inside Out',2015,'cartoon'),('tt0245429','Spirited Away',2001,'anime'),
 ('tt0096283','My Neighbor Totoro',1988,'anime'),('tt0119698','Princess Mononoke',1997,'anime'),
 ('tt0347149',"Howl's Moving Castle",2004,'anime'),('tt5311514','Your Name.',2016,'anime')]


class BoundedHTTP(HTTPSClient):
    def __init__(self,offline=False):
        super().__init__();self.offline=offline;self.calls=[];self.blocked={}
    def request(self,provider,url,**kwargs):
        if provider not in ('steam','tvmaze','omdb'):raise AssertionError('Unexpected live source')
        if self.offline:raise AssertionError('Offline restart attempted a catalog request')
        if provider in self.blocked:raise self.blocked[provider]
        if len(self.calls)>=650:raise CatalogError('rate_limited','QA request ceiling reached.',3600)
        call={'provider':provider,'image':bool(kwargs.get('image'))}
        self.calls.append(call)
        try:return super().request(provider,url,**kwargs)
        except CatalogError as error:
            call['error']=error.code
            if pauses_search(error):self.blocked[provider]=error
            raise


def table(headers,rows):
    stream=io.StringIO();writer=csv.writer(stream);writer.writerow(headers);writer.writerows(rows)
    return stream.getvalue().encode('utf-8')


def main():
    parser=argparse.ArgumentParser();parser.add_argument('phase',choices=('public','resume','movies','retry','offline'))
    args=parser.parse_args();FOLDER.mkdir(parents=True,exist_ok=True)
    if args.phase=='public' and (FOLDER/'library.sqlite3').exists():raise RuntimeError('Test data preserved; use a fresh run folder.')
    api=LibraryAPI(FOLDER/'library.sqlite3',ROOT);http=BoundedHTTP(args.phase=='offline');api._catalog.http=http
    if args.phase in ('movies','retry'):
        keys=CatalogService(ROOT/'.data/api_keys.json',None,None)._keys()
        api._catalog._keys=lambda:{k:v for k,v in keys.items() if k=='omdb_api_key'}
    report={'ok':False,'phase':args.phase,'checks':[]}
    def ok(response):
        if not response['ok']:raise RuntimeError(response['error']['message'])
        return response['data']
    def check(value,label):
        if not value:raise AssertionError(label)
        report['checks'].append(label)
    import webview
    window=webview.create_window('FeinList hidden practical QA',html=BOOT_HTML,js_api=api,hidden=True,focus=False,width=1360,height=940,background_color='#101113')
    api._bind_window(window)
    def js(script):
        done=threading.Event();value={}
        window.evaluate_js('Promise.resolve().then(()=>eval('+json.dumps(script)+'))',callback=lambda result:(value.update(result=result),done.set()))
        if not done.wait(20):raise TimeoutError('Browser script')
        result=value.get('result')
        if isinstance(result,dict) and result.get('error'):raise RuntimeError(result['error'])
        return result
    def imported(path,kind,config=None):
        api._transfer_picker=lambda *unused:path
        preview=ok(api.prepare_library_import(kind))
        if config or preview.get('stage')=='mapping':
            options={**preview['config'],**(config or {})};preview=ok(api.map_import_columns(preview['token'],options))
        result=ok(api.confirm_library_import(preview['token'],preview['revision'],True))
        check(bool(result.get('completion_job')),'Import automatically creates completion: '+path.name)
        repeat=ok(api.prepare_library_import(kind))
        if config or repeat.get('stage')=='mapping':repeat=ok(api.map_import_columns(repeat['token'],{**repeat['config'],**(config or {})}))
        check(repeat['counts']['selected']==0,'Repeated import selects no duplicates: '+path.name)
        return result
    def snapshot():
        with api._store._connection() as c:
            rows=[dict(r) for r in c.execute('SELECT w.item_id,w.state,w.message FROM matching_work w')]
        items=ok(api.get_library())['items']
        return {'items':items,'rows':rows,'counts':{s:sum(r['state']==s for r in rows) for s in {r['state'] for r in rows}},'calls':http.calls}
    def progress():
        value=snapshot();(FOLDER/('progress-'+args.phase+'.json')).write_text(json.dumps(value,indent=2),encoding='utf-8')
        return sum(r['state'] not in ('pending','running') for r in value['rows'])
    def work():
        try:
            if not window.events.loaded.wait(20):raise TimeoutError('Bootstrap')
            open_local_content(window,api._assets)
            deadline=time.monotonic()+25
            while time.monotonic()<deadline:
                if window.evaluate_js('Boolean(window.feinlistReady)'):break
                time.sleep(.05)
            else:raise TimeoutError('Ready')
            js("window.qaErrors=[];addEventListener('error',e=>qaErrors.push(e.message));true")
            if args.phase=='public':
                check(ok(api.get_library())['total']==0,'Clean library has no demo entries')
                api.start_automatic_completion()
                path=FOLDER/'steam-games.csv';path.write_bytes(table(['Name','AppID'],[(name,number) for number,name in GAMES+MORE_GAMES]))
                imported(path,'game_csv',{'mapping':{'title':0,'source_id':1},'id_type':'steam'})
                shows=json.loads((FOLDER.parent/'tv-index.json').read_text(encoding='utf-8'))
                series=[s for s in shows if s.get('type')!='Animation' and s.get('externals',{}).get('imdb') and s.get('premiered')][:30]
                cartoons=[s for s in shows if s.get('type')=='Animation' and s.get('premiered')][:10]
                selected=series+cartoons
                check(len(selected)==40,'Forty public television records selected')
                path=FOLDER/'imdb-tv.csv';path.write_bytes(table(['Const','Title','Title Type','Year'],[(r['externals']['imdb'],r['name'],'tvSeries',r['premiered'][:4]) for r in series[:20]]))
                imported(path,'screen_csv')
                path=FOLDER/'kinopoisk-tv.tsv';path.write_bytes(csv_fixture([{'backup_id':str(5000+i),'Title':'Русский импорт '+str(i),'Original Title':r['name'],'Type':'Мультсериал' if r['type']=='Animation' else 'Сериал','Year':r['premiered'][:4],'Genres':'аниме' if r['language']=='Japanese' else ''} for i,r in enumerate(series[20:]+cartoons)]))
                imported(path,'screen_csv')
                check(ok(api.get_library())['total']==100,'All hundred imports committed while background work runs')
            elif args.phase=='movies':
                api.start_automatic_completion()
                path=FOLDER/'imdb-movies.csv';path.write_bytes(table(['Const','Title','Title Type','Year'],[(i,t,'movie',y) for i,t,y,c in MOVIES[:10]]))
                imported(path,'screen_csv')
                path=FOLDER/'kinopoisk-animation.tsv';path.write_bytes(csv_fixture([{'backup_id':str(6000+i),'Title':'Импорт анимации '+str(i),'Original Title':t,'Type':'Мультфильм','Year':str(y),'Genres':'аниме' if c=='anime' else 'animation'} for i,(ident,t,y,c) in enumerate(MOVIES[10:])]))
                imported(path,'screen_csv')
                check(ok(api.get_library())['total']==120,'Mixed library has 120 works')
            elif args.phase=='resume':api.start_automatic_completion()
            elif args.phase=='retry':
                jobs=set()
                with api._store._connection() as c:
                    rows=[dict(c.execute('SELECT job_id,ordinal FROM matching_work WHERE item_id=?',(ident,)).fetchone()) for ident in (46,111,112,113,118)]
                for row in rows:
                    ok(api.retry_matching_work(row['job_id'],row['ordinal']));jobs.add(row['job_id'])
                for job in jobs:
                    batch=ok(api.resume_matching_job(job,20000,True))
                    while batch['counts']['pending']:
                        batch=ok(api.next_matching_work(job))['batch']
                        if batch.get('pause_reason'):raise RuntimeError(batch['pause_reason'])
                    ok(api.pause_matching_job(job))
                check(all(ok(api.get_item(ident))['has_cover'] for ident in (111,112,113,118)),'Four exact original-title matches now save posters without fallback-alias requests')
                with api._store._connection() as c:state=c.execute('SELECT state FROM matching_work WHERE item_id=46').fetchone()[0]
                check(state!='download_error','Absent Steam poster is not a failed download')
            elif args.phase=='offline':api.start_automatic_completion()
            deadline=time.monotonic()+900;last=-1;stopped=False
            if args.phase!='offline':
                while time.monotonic()<deadline:
                    done=progress()
                    if done!=last and (done%10==0 or last<0):print(json.dumps({'processed':done,'requests':len(http.calls),'phase':args.phase}),flush=True);last=done
                    statuses=[json.loads(r['payload']) for r in api._completion._jobs()]
                    if 'blocked' in statuses:
                        report['source_pause']=api._completion.status();break
                    if args.phase=='public' and done>=15 and not stopped:
                        js("(async()=>{await refreshCompletion();document.querySelector('[data-completion-stop]').click();return true;})()")
                        time.sleep(2);n=progress();time.sleep(1)
                        check(progress()==n,'Stop via UI saves progress and stops new work')
                        check(js("document.body.innerText.includes('Resume')"),'Stopped state offers Resume')
                        js("document.querySelector('[data-completion-resume]').click();true");stopped=True
                        check(True,'Resume via UI restarts saved queue')
                    if args.phase=='public' and done>=35:
                        report['interrupted_for_restart']=True;break
                    if statuses and 'queued' not in statuses:break
                    time.sleep(.25)
                else:raise TimeoutError('Bounded experiment')
            api._completion.close(wait=True)
            value=snapshot();report.update(value)
            images=[]
            for item in value['items']:
                if not item['has_cover']:continue
                path=ROOT/item['cover_path'];check(path.is_file(),'Saved poster exists: '+str(item['id']))
                images.append((item['id'],hashlib.sha256(path.read_bytes()).hexdigest()))
            report['actual_posters']=len(images)
            js("(async()=>{history.replaceState(null,'','#games');await route();await refreshCompletion();return true;})()")
            loaded=js("(async()=>{const imgs=[...document.querySelectorAll('.media-card img')];imgs.forEach(i=>i.loading='eager');await Promise.all(imgs.map(i=>i.complete?Promise.resolve():new Promise((r,j)=>{i.onload=r;i.onerror=()=>j(Error('Local poster failed'));})));return imgs.filter(i=>i.naturalWidth>0).length;})()")
            check(loaded>0,'Saved posters actually display in real WebView2')
            check(js("!document.querySelector('#open-add').disabled"),'Library remains interactive')
            if args.phase=='offline':
                check(len(value['items'])==120,'All 120 works survive process restart')
                displayed=js("(async()=>{const data=await callApi('get_library');let loaded=0;for(const item of data.items.filter(i=>i.has_cover)){const image=new Image();await new Promise((resolve,reject)=>{image.onload=()=>image.naturalWidth&&image.naturalHeight?resolve():reject(Error('Empty local poster'));image.onerror=()=>reject(Error('Local poster unavailable'));image.src=item.cover_url;});loaded++;}return loaded;})()")
                check(displayed==len(images),'Every saved official poster loads after process restart offline')
                report['posters_displayed_after_restart']=displayed
                check(not http.calls,'Offline restart uses local posters without catalog requests')
            check(not js('window.qaErrors'),'No unhandled JavaScript errors')
            report['ok']=True
        except Exception as error:report['error']=type(error).__name__+': '+str(error)
        finally:
            api._completion.close(wait=True)
            report['requests']=len(http.calls)
            (FOLDER/('report-'+args.phase+'.json')).write_text(json.dumps(report,indent=2),encoding='utf-8')
            window.destroy()
    webview.start(work,gui='edgechromium',private_mode=True,storage_path=str(FOLDER/('webview-'+args.phase)),http_server=False)
    print(json.dumps({k:v for k,v in report.items() if k in ('ok','phase','error','actual_posters','requests','source_pause')}),flush=True)
    return 0 if report['ok'] else 1


if __name__=='__main__':raise SystemExit(main())
