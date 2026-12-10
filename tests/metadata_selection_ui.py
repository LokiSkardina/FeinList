"""Opt-in hidden WebView2 regression checks with an isolated SQLite library."""
import json
import os
from pathlib import Path
import sys
import tempfile
import time

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
TMP=ROOT/'.cache/tmp'
TMP.mkdir(parents=True,exist_ok=True)
os.environ['TEMP']=os.environ['TMP']=str(TMP)
os.environ['PYWEBVIEW_LOG']='error'

from feinlist.api import LibraryAPI


class Bridge:
    def __init__(self,api):self._api=api
    def matching_items(self,filters,page):return self._api.matching_items(filters,page)
    def matching_options(self):return self._api.matching_options()


def main():
    import webview
    output=ROOT/'.cache/audit-four-fixes/ui.json'
    output.parent.mkdir(parents=True,exist_ok=True)
    report={}
    with tempfile.TemporaryDirectory(prefix='metadata-selection-',dir=TMP) as folder:
        api=LibraryAPI(Path(folder)/'library.sqlite3',ROOT)
        def add(title,category='game',**fields):
            response=api.add_item(dict(title=title,category=category,**fields))
            assert response['ok'],response
            return response['data']['id']
        complete={'release_year':2001,'cover_path':'web/assets/blank.svg'}
        ids={
            'empty':add('Selection empty'),
            'description':add('Selection description',genres=['Action'],**complete),
            'genres':add('Selection genres',description='Saved description',**complete),
            'outside':add('Outside current filter',genres=['Action'],**complete),
            'original':add('Original missing','movie',description='Saved description',genres=['Drama'],**complete),
        }
        for index in range(53):add('Page '+str(index),'movie',**complete)
        # These fixtures represent imported information, not manually locked edits.
        with api._store._connection(write=True) as connection:connection.execute('DELETE FROM manual_edits')
        scripts=''.join('<script>'+ (ROOT/'web'/name).read_text(encoding='utf-8')+'</script>' for name in ('matching.js','enrichment.js'))
        checks=(ROOT/'tests/metadata_selection_ui.js').read_text(encoding='utf-8')
        html='<html lang="en"><body><dialog id="detail-dialog"></dialog><dialog id="matching-dialog"></dialog><script>const fixtureIds='+json.dumps(ids)+';</script>'+scripts+'<script>'+checks+'</script></body></html>'
        window=webview.create_window('FeinList hidden metadata checks',html=html,js_api=Bridge(api),hidden=True,focus=False)
        def verify():
            try:
                if not window.events.loaded.wait(20):raise TimeoutError('WebView2 readiness')
                window.evaluate_js('void runMetadataChecks()')
                deadline=time.monotonic()+40
                while time.monotonic()<deadline:
                    value=window.evaluate_js('window.metadataResult||null')
                    if value:report.update(value);break
                    time.sleep(.05)
                else:raise TimeoutError('Metadata UI checks')
            except Exception as error:report.update(ok=False,error=str(error))
            finally:
                output.write_text(json.dumps(report,indent=2),encoding='utf-8')
                window.destroy()
        webview.start(verify,gui='edgechromium',private_mode=True,storage_path=str(Path(folder)/'webview'))
    print(json.dumps(report))
    return 0 if report.get('ok') else 1


if __name__=='__main__':raise SystemExit(main())
