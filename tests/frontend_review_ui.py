"""Isolated WebView2 regression for failed Settings writes; no real catalogs."""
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
from feinlist.api import LibraryAPI
from feinlist.local_content import BOOT_HTML, open_local_content


def main():
    folder = ROOT / '.cache/code-review-20261116' / ('frontend-' + uuid4().hex[:8])
    folder.mkdir(parents=True)
    api = LibraryAPI(folder / 'library.sqlite3', ROOT)
    assert api.save_settings({'automatic_completion': False})['ok']
    report = {'ok': False, 'checks': []}
    import webview
    window = webview.create_window('FeinList hidden settings regression', html=BOOT_HTML,
                                   js_api=api, hidden=True, focus=False, width=1100, height=800)
    api._bind_window(window)

    def js(code):
        done = threading.Event()
        result = {}
        window.evaluate_js('Promise.resolve().then(()=>eval(' + json.dumps(code) + ')).catch(e=>({error:String(e)}))',
                           callback=lambda value: (result.update(value=value), done.set()))
        if not done.wait(20):
            raise TimeoutError('Browser check')
        if isinstance(result['value'], dict) and 'error' in result['value']:
            raise AssertionError(result['value'])
        return result['value']

    def check(value, label):
        report['checks'].append({'passed': bool(value), 'label': label})

    def work():
        try:
            if not window.events.loaded.wait(20):
                raise TimeoutError('Bootstrap')
            open_local_content(window, api._assets)
            end = time.monotonic() + 20
            while not js('Boolean(window.feinlistReady)'):
                if time.monotonic() > end:
                    raise TimeoutError('Application readiness')
                time.sleep(.05)
            js("(async()=>{settingsState.tab='interface';await openSettings();window.reviewApi=callApi;window.rejectPreference=true;callApi=async(method,...args)=>{if(method==='save_settings'&&rejectPreference)throw new Error('Simulated settings write failure');return reviewApi(method,...args);};return true;})()")
            js("(async()=>{const field=document.querySelector('#status-display');field.value='dot';field.dispatchEvent(new Event('change',{bubbles:true}));await preferenceQueue;return true;})()")
            check(js("document.querySelector('#status-display').value===preferences.status_display&&preferences.status_display==='full'"),
                  'Failed status preference restores the persisted selection')
            check(js("document.querySelector('#settings-error').textContent==='Simulated settings write failure'"),
                  'Write failure stays visible')
            js("(async()=>{rejectPreference=false;const field=document.querySelector('#status-display');field.value='dot';field.dispatchEvent(new Event('change',{bubbles:true}));await preferenceQueue;return true;})()")
            check(js("preferences.status_display==='dot'&&document.querySelector('#status-display').value==='dot'"),
                  'Status preference can be saved after a failure')
            check(js("document.querySelector('#settings-error').textContent===''"),
                  'Successful retry clears the obsolete error')
            js("settingsState.tab='transfer';renderSettings();rejectPreference=true;true")
            js("(async()=>{const field=document.querySelector('#poster-default');field.value='generated';field.dispatchEvent(new Event('change',{bubbles:true}));await preferenceQueue;return true;})()")
            check(js("document.querySelector('#poster-default').value===preferences.cover_preference&&preferences.cover_preference==='official'"),
                  'Failed poster preference restores the persisted selection')
            js("(async()=>{const field=document.querySelector('#automatic-completion-enabled');field.checked=true;field.dispatchEvent(new Event('change',{bubbles:true}));await preferenceQueue;return true;})()")
            check(js("!document.querySelector('#automatic-completion-enabled').checked&&!preferences.automatic_completion"),
                  'Automatic completion remains disabled after a failed write')
            js("(async()=>{rejectPreference=false;const field=document.querySelector('#poster-default');field.value='generated';field.dispatchEvent(new Event('change',{bubbles:true}));await preferenceQueue;return true;})()")
            check(js("document.querySelector('#poster-default').value==='generated'&&preferences.cover_preference==='generated'&&document.querySelector('#settings-error').textContent===''"),
                  'Poster preference retry succeeds and clears the error')
            saved = api.get_settings()['data']['preferences']
            check(saved == {'automatic_completion': False, 'status_display': 'dot', 'cover_preference': 'generated'},
                  'Only successful preferences were saved in isolated configuration')
            check(js('window.feinlistErrors.length===0'), 'No uncaught interface errors')
            report['ok'] = all(row['passed'] for row in report['checks'])
        except Exception as error:
            report['error'] = type(error).__name__ + ': ' + str(error)
        finally:
            api._completion.close(wait=True)
            (folder / 'report.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
            window.destroy()

    webview.start(work, gui='edgechromium', private_mode=True, storage_path=str(folder / 'webview'), http_server=False)
    print(json.dumps(report))
    print('Report:', folder.relative_to(ROOT))
    return 0 if report['ok'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
