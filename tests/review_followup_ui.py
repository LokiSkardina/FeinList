"""Opt-in real WebView2 regressions; hidden window, fake catalogs, separate DB."""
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
from tests.test_enrichment import Adapter,candidate
from tests.metadata_fixtures import StoreHTTP


def main():
    folder=ROOT/'.cache/code-review-20261106'/('ui-'+uuid4().hex[:8]);folder.mkdir(parents=True)
    api=LibraryAPI(folder/'library.sqlite3',ROOT);api._catalog.http=StoreHTTP()
    adapter=Adapter([candidate(),candidate(number='movie:52')])
    api._catalog._adapter_provider=lambda provider:adapter
    report={'ok':False,'checks':[]}
    def ok(value):
        if not value['ok']:raise AssertionError(value['error']['message'])
        return value['data']
    def check(value,label):report['checks'].append({'passed':bool(value),'label':label})
    import webview
    window=webview.create_window('FeinList hidden review regression',html=BOOT_HTML,js_api=api,hidden=True,focus=False,width=1280,height=900)
    api._bind_window(window)
    def js(code):
        event=threading.Event();result={}
        window.evaluate_js('Promise.resolve().then(()=>eval('+json.dumps(code)+'))',callback=lambda value:(result.update(value=value),event.set()))
        if not event.wait(15):raise TimeoutError('Browser check')
        return result['value']
    def wait(predicate):
        end=time.monotonic()+15
        while time.monotonic()<end:
            if predicate():return
            time.sleep(.05)
        raise TimeoutError('UI state')
    def work():
        try:
            if not window.events.loaded.wait(20):raise TimeoutError('Bootstrap')
            open_local_content(window,api._assets)
            wait(lambda:window.evaluate_js('Boolean(window.feinlistReady)'))
            ok(api.save_api_key('tmdb','fixture-only'))
            item=ok(api.add_item({'category':'movie','title':'A Verified Film','release_year':2001}))
            api._completion._accept=True;job=api._completion.enqueue([item['id']]);api._completion.step()
            check(ok(api.get_matching_job(job))['counts']['review']==1,'Ambiguous fixture requires review')
            js("(async()=>{await openEnrichment();matchingState.batch=await callApi('get_matching_job',"+json.dumps(job)+");matchingState.stage='review';renderMatchingBatch();await refreshCompletion();})()")
            js("window.reviewDetails=document.querySelector('.result-details');reviewDetails.open=true;reviewDetails.querySelector('summary').focus();true")
            js('refreshCompletion()')
            check(js("document.querySelector('.result-details').open"),'Polling keeps expanded result explanation')
            check(js("document.activeElement===document.querySelector('.result-details summary')"),'Polling preserves focused explanation')
            # Even a changed background row must preserve the explanation state.
            with api._store._connection(write=True) as c:
                c.execute("UPDATE matching_work SET message=message||' More details.' WHERE job_id=?",(job,))
            js("document.querySelector('.result-details').open=true;document.querySelector('.result-details summary').focus();true")
            js('refreshCompletion()')
            check(js("document.querySelector('.result-details').open"),'Changed batch keeps expanded explanation')
            check(js("document.querySelector('.result-details').textContent.includes('More details.')"),'Changed batch still receives fresh data')
            js("document.querySelector('[data-review-row]').click();true")
            wait(lambda:js("!matchingState.busy&&document.querySelectorAll('.single-candidate').length===2"))
            js('refreshCompletion()')
            check(js("document.querySelectorAll('.single-candidate').length===2"),'Polling does not dismiss candidate selection')
            # Reopen the candidate step if the unfixed poll dismissed it.
            if not js("document.querySelector('.single-candidate')!==null"):
                js("document.querySelector('[data-review-row]').click();true")
                wait(lambda:js("!matchingState.busy&&!!document.querySelector('.single-candidate')"))
            js("document.querySelector('#matching-back').click();true")
            wait(lambda:js('!completionState.busy'))
            js("window.reviewCallApi=callApi;window.releaseReviewPoll=null;callApi=async(method,...args)=>{const result=await reviewCallApi(method,...args);if(method==='get_matching_job')await new Promise(resolve=>window.releaseReviewPoll=resolve);return result;};window.reviewPoll=refreshCompletion();true")
            wait(lambda:js("typeof releaseReviewPoll==='function'"))
            js("document.querySelector('[data-review-row]').click();true")
            wait(lambda:js("!matchingState.busy&&!!document.querySelector('.single-candidate')"))
            js("(async()=>{releaseReviewPoll();await reviewPoll;callApi=reviewCallApi;return true;})()")
            check(js("document.querySelectorAll('.single-candidate').length===2"),'Late poll response cannot replace newer candidate navigation')
            js("document.querySelector('.single-candidate').click();true")
            wait(lambda:js('!matchingState.busy&&!!matchingState.preview'))
            js('refreshCompletion()')
            check(js("!!document.querySelector('.metadata-preview')"),'Polling keeps the selected work preview')
            js("document.querySelector('#matching-back').click();true")
            js('refreshCompletion()')
            check(js("!!document.querySelector('.metadata-results')"),'Returning to results restores live batch view')
            report['ok']=all(row['passed'] for row in report['checks'])
        except Exception as error:report['error']=type(error).__name__+': '+str(error)
        finally:
            api._completion.close(wait=True)
            (folder/'report.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
            window.destroy()
    webview.start(work,gui='edgechromium',private_mode=True,storage_path=str(folder/'webview'),http_server=False)
    print(json.dumps(report));print('Report:',folder.relative_to(ROOT))
    return 0 if report['ok'] else 1


if __name__=='__main__':raise SystemExit(main())
