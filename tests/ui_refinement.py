"""Opt-in WebView2 journeys: isolated data, synthetic catalogs, off-screen window."""
import json
import os
from pathlib import Path
import sys
import threading
import time
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
(ROOT / '.cache/tmp').mkdir(parents=True, exist_ok=True)
os.environ['TEMP'] = os.environ['TMP'] = str(ROOT / '.cache/tmp')
os.environ['PYWEBVIEW_LOG'] = 'error'
os.environ['WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS'] = '--disable-backgrounding-occluded-windows --disable-renderer-backgrounding --disable-background-timer-throttling'
from feinlist.api import LibraryAPI
from feinlist.local_content import BOOT_HTML, open_local_content
from tests.metadata_fixtures import StoreHTTP


def main():
    folder = ROOT / '.cache/ui-refinement-20261108' / ('run-' + uuid4().hex[:8])
    folder.mkdir(parents=True)
    api = LibraryAPI(folder / 'library.sqlite3', ROOT)
    api._catalog.http = StoreHTTP()
    api._catalog.http.rows = {'620': {'name': 'Portal 2'}, '400': {'name': 'Portal'}}
    report = {'ok': False, 'checks': []}

    def ok(response):
        if not response['ok']:
            raise AssertionError(response['error']['message'])
        return response['data']

    def check(value, label):
        if not value:
            raise AssertionError(label)
        report['checks'].append(label)

    ok(api.get_library())
    ok(api.save_settings({'automatic_completion': False}))
    ids = []
    for appid, title in [('620', 'Portal 2'), ('400', 'Portal')]:
        ids.append(ok(api.add_item(dict(category='game', title=title, status='paused', source_provider='steam', source_id=appid, source_url=f'https://store.steampowered.com/app/{appid}/')))['id'])
    with api._store._connection(write=True) as connection:
        connection.execute('DELETE FROM manual_edits')
    import webview
    window = webview.create_window('FeinList isolated UI review', html=BOOT_HTML, js_api=api, focus=False, x=-16000, y=0, width=1360, height=940)
    api._bind_window(window)

    def js(code):
        done = threading.Event()
        result = {}
        window.evaluate_js('Promise.resolve().then(()=>eval(' + json.dumps(code) + ')).catch(e=>({__error:String(e),stack:e.stack}))', callback=lambda value: (result.update(value=value), done.set()))
        if not done.wait(20):
            raise TimeoutError('Browser script')
        value = result['value']
        if isinstance(value, dict) and '__error' in value:
            raise AssertionError(value)
        return value

    def wait(predicate):
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            if predicate():
                return
            time.sleep(.05)
        raise TimeoutError('UI state')

    def click(selector):
        check(js(f'Boolean(document.querySelector({json.dumps(selector)}))'), 'Control exists: ' + selector)
        js(f'document.querySelector({json.dumps(selector)}).click();true')

    def idle():
        wait(lambda: js('!matchingState.busy&&!matchingState.running'))

    def capture(name):
        from System import Action
        from System.IO import FileStream, FileMode, FileAccess
        from Microsoft.Web.WebView2.Core import CoreWebView2CapturePreviewImageFormat
        time.sleep(.25)
        stream = FileStream(str(folder / (name + '.png')), FileMode.Create, FileAccess.Write)
        tasks = []
        try:
            window.native.Invoke(Action(lambda: tasks.append(window.native.webview.CoreWebView2.CapturePreviewAsync(CoreWebView2CapturePreviewImageFormat.Png, stream))))
            if not tasks[0].Wait(10000):
                raise TimeoutError('Capture')
        finally:
            stream.Dispose()

    def fits():
        return js("(()=>{const d=matchingDialog,r=d.getBoundingClientRect(),b=d.querySelector('#matching-apply,#matching-create'),a=b?.getBoundingClientRect();return r.left>=0&&r.right<=innerWidth+1&&r.top>=0&&r.bottom<=innerHeight+1&&d.scrollWidth<=d.clientWidth+1&&(!a||a.bottom<=r.bottom&&a.top>=r.top);})()")

    def work():
        try:
            if not window.events.loaded.wait(20):
                raise TimeoutError('Bootstrap')
            open_local_content(window, api._assets)
            wait(lambda: js('Boolean(window.feinlistReady)&&appState.loaded'))
            scripts = {name: (ROOT / 'tests' / name).read_text(encoding='utf-8') for name in ('catalog_smoke.js', 'integration_smoke.js', 'omdb_smoke.js', 'sources_smoke.js', 'final_ui_layout.js', 'qa_findings_smoke.js', 'qa_findings_followup.js', 'settings_refinement_smoke.js', 'journey_public.js', 'interaction_layout.js', 'matching_smoke.js')}
            check(js('Object.values(' + json.dumps(scripts) + ').every(code=>{new Function(code);return true;})'), 'Updated interaction scripts parse in WebView2')
            for route in ['games', 'screen/films', 'home']:
                js(f"(async()=>{{history.replaceState(null,'','#{route}');await route();return true;}})()")
                time.sleep(.3)
                report['navigation'] = js("(()=>{const n=document.querySelector('.main-nav'),a=n.querySelector('[aria-current=page]'),s=getComputedStyle(n,'::before');return {route:appState.route,left:a.offsetLeft,width:a.offsetWidth,transform:s.transform,pillWidth:s.width,color:s.backgroundColor,hidden:document.hidden,css:n.style.cssText};})()")
                capture('navigation-' + route.replace('/', '-'))
                check(js("(()=>{const n=document.querySelector('.main-nav'),a=n.querySelector('[aria-current=page]'),s=getComputedStyle(n,'::before');return Math.abs(new DOMMatrix(s.transform).m41-a.offsetLeft)<1&&Math.abs(parseFloat(s.width)-a.offsetWidth)<1&&s.backgroundColor==='rgb(223, 167, 125)';})()"), 'Accent pill follows ' + route)
            capture('home-navigation')
            js("(async()=>{settingsState.tab='sources';await openSettings();return true;})()")
            check(js("getComputedStyle(document.querySelector('.sources-heading h3')).color==='rgb(223, 167, 125)'"), 'Sources section heading uses accent')
            js("document.querySelector('[data-provider=steam_store]').open=true;true")
            check(js("(()=>{const s=[...document.querySelectorAll('#settings-content summary')];return s.every(e=>getComputedStyle(e).listStyleType==='none'&&getComputedStyle(e,'::after').borderRightStyle==='solid');})()"), 'Source and diagnostic disclosures share a chevron')
            capture('sources')
            click('[data-settings-tab=about]')
            click('.settings-credits>summary')
            check(js("document.querySelector('.settings-credits').open&&!document.querySelector('#credits-dialog').open"), 'Credits expand inside About')
            check(js("document.querySelector('.settings-credits-content').innerHTML===document.querySelector('#catalog-credits-content').innerHTML"), 'All provider credits and links retained')
            capture('about-credits')
            js("document.querySelector('#settings-dialog').close();true")
            time.sleep(.1)
            js(f'openDetail({ids[0]})')
            check(js("!document.querySelector('#detail-dialog [data-match-item]')"), 'Detail no longer duplicates metadata action')
            click('#edit-item')
            check(js("!document.querySelector('#editor-find-metadata').hidden"), 'Metadata action remains in Edit')
            # Exercise real Save & find flow and preserve the manual edit.
            js("document.querySelector('#add-status').value='completed';document.querySelector('#add-status').dispatchEvent(new Event('change',{bubbles:true}));true")
            check(js("document.querySelector('#editor-find-metadata').textContent==='Save & find metadata'"), 'Unsaved edits are disclosed before search')
            click('#editor-find-metadata')
            wait(lambda: js('!!matchingState.preview&&!matchingState.busy'))
            check(ok(api.get_item(ids[0]))['status'] == 'completed', 'Edit status is saved before searching')
            check(js("document.querySelectorAll('.metadata-overview [data-source-provider]').length===1&&!document.querySelector('.metadata-overview').textContent.includes('application / edition')"), 'Preview has one source link and a readable work type')
            check(js("document.querySelector('#matching-change-summary').textContent.includes('year, cover')"), 'Summary describes selected missing values')
            check(js("!document.querySelector('[data-match-skip]')&&!document.querySelector('#matching-another')"), 'Single preview has no duplicate navigation or batch Skip')
            check(js("document.querySelector('#matching-cover').complete&&document.querySelector('#matching-cover').naturalWidth===600&&document.querySelector('#matching-cover-preview').hidden"), 'Cover preview decodes automatically without a redundant button')
            capture('metadata-preview')
            check(fits(), 'Normal preview fits; Save stays visible')
            window.resize(980, 720)
            time.sleep(.4)
            check(fits(), 'Small preview fits; Save stays visible')
            capture('metadata-small')
            # Empty selections survive a round trip to history and back.
            js("document.querySelector('.metadata-comparison').open=true;for(const e of document.querySelectorAll('[data-match-field]')){e.checked=false;e.dispatchEvent(new Event('change',{bubbles:true}));}true")
            check(js("document.querySelector('#matching-apply').disabled"), 'No selected fields disables Save')
            click('[data-match-history]')
            idle()
            click('#matching-back')
            idle()
            check(js("document.querySelector('#matching-apply').disabled&&document.querySelector('.metadata-comparison').open"), 'History preserves empty selection and expanded fields')
            for field in ['release_year', 'cover', 'description']:
                click(f'[data-match-field={field}]')
            check(js("document.querySelector('#matching-change-summary').textContent.includes('description')"), 'Explicit English confirmation updates the save summary')
            capture('metadata-fields-small')
            click('#matching-apply')
            wait(lambda: js('!matchingState.busy&&!matchingDialog.open'))
            saved = ok(api.get_item(ids[0]))
            check(saved['has_cover'] and saved['release_year'] == 2011 and bool(saved['description']), 'Selected metadata and official cover saved to isolated SQLite')
            check(saved['status'] == 'completed' and saved['category'] == 'game', 'Metadata keeps status and category')
            click('#edit-item')
            click('#editor-find-metadata')
            wait(lambda: js('!!matchingState.preview&&!matchingState.busy'))
            check(js("document.querySelector('#matching-change-summary').textContent.startsWith('Year and cover are already saved.')&&document.querySelector('#matching-apply').disabled"), 'Saved year and cover are described as saved, not unavailable')
            js('matchingDialog.close();true')
            time.sleep(.1)
            js(f"openMatching([{ids[0]}],null,false,false,'cover')")
            idle()
            check(js("document.querySelector('#matching-title').textContent==='Find cover'&&document.querySelector('#matching-apply').textContent==='Save official cover'&&!document.querySelector('.metadata-comparison').open"), 'Find cover has one clear action and collapsed supporting details')
            capture('cover-small')
            # A preview failure still offers the existing retry path.
            js("window.refineCallApi=callApi;callApi=async(method,...args)=>method==='catalog_thumbnail'?null:refineCallApi(method,...args);matchingCoverPreview()")
            check(js("!document.querySelector('#matching-cover-preview').hidden"), 'Unavailable image preview offers Retry')
            js('callApi=refineCallApi;true')
            click('#matching-cover-preview')
            idle()
            check(js("document.querySelector('#matching-cover-preview').hidden"), 'Successful retry removes redundant preview action')
            js("matchingState.preview.cover_available=false;matchingState.preview.cover_token=null;renderMatchingPreview();true")
            check(js("document.querySelector('#matching-apply').disabled&&document.querySelector('#matching-change-summary').textContent.includes('no official cover')"), 'Missing cover is distinct from an already saved cover')
            js("matchingDialog.close();document.querySelector('#detail-dialog').close();true")
            time.sleep(.1)
            js(f'openEnrichment([{ids[1]}])')
            idle()
            check(js("document.querySelector('.enrichment-fill-summary').textContent.includes('Year, Cover')&&!document.querySelector('#enrichment-configure').open"), 'Completion displays chosen fields without expanding options')
            capture('completion-small')
            click('#enrichment-configure>summary')
            click('#enrichment-field-description')
            idle()
            check(js("document.querySelector('.enrichment-fill-summary').textContent.includes('English description')&&document.querySelector('#enrichment-configure').open"), 'Field changes update the completion summary without closing options')
            click('#enrichment-works>summary')
            check(fits(), 'Expanded completion keeps Start and Close reachable')
            capture('completion-options-small')
            window.resize(1360, 940)
            time.sleep(.4)
            capture('completion-options')
            js('matchingDialog.close();true')
            time.sleep(.1)
            js(f'openDetail({ids[0]})')
            check(js("document.querySelector('.detail-cover').complete&&document.querySelector('.detail-cover').naturalWidth===600"), 'Saved official poster displays in the work card')
            capture('detail')
            # Reopen via a fresh storage instance; no working library is used.
            fresh = LibraryAPI(folder / 'library.sqlite3', ROOT)
            persisted = ok(fresh.get_item(ids[0]))
            check(persisted['cover_path'] == saved['cover_path'] and persisted['description'] == saved['description'], 'Saved metadata and cover path survive reopening SQLite')
            report['ok'] = True
        except Exception as error:
            report['error'] = type(error).__name__ + ': ' + str(error)
        finally:
            api._completion.close(wait=True)
            (folder / 'report.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
            window.destroy()

    webview.start(work, gui='edgechromium', private_mode=True, storage_path=str(folder / 'webview'), http_server=False)
    print(json.dumps(report))
    print('Evidence:', folder.relative_to(ROOT))
    return 0 if report['ok'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
