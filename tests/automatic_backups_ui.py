"""Opt-in hidden WebView2 checks; all fixtures and captures stay in .cache."""
import base64
import hashlib
import json
import logging
import mimetypes
import os
from pathlib import Path
import re
import sys
import tempfile
import threading
import time

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
os.environ['TEMP']=os.environ['TMP']=str(ROOT/'.cache/tmp')
os.environ['PYWEBVIEW_LOG']='error'
from tests.desktop_support import DesktopTestAPI


def fingerprint():
    result={}
    for path in sorted((ROOT/'.data').rglob('*')):
        if path.is_file():
            digest=hashlib.sha256()
            with path.open('rb') as stream:
                for chunk in iter(lambda:stream.read(1024*1024),b''):digest.update(chunk)
            result[path.relative_to(ROOT).as_posix()]=digest.hexdigest()
    return result


class BackupTestAPI(DesktopTestAPI):
    def _cover(self,*args,**kwargs):
        result=super()._cover(*args,**kwargs)
        if not result['has_cover']:
            result['cover_url']='data:image/svg+xml;base64,'+base64.b64encode((ROOT/'web/assets/blank.svg').read_bytes()).decode('ascii')
        return result

    def backup_test_prepare(self):
        self.destination=self._store.path.parent/'Резервные копии'
        self.destination.mkdir()
        self._pick_poster_folder=lambda:self.destination
        return True

    def backup_test_slow(self):
        self.gate=threading.Event();original=self._automatic_backups._create
        def delayed(*args):
            if not self.gate.wait(15):raise TimeoutError('Fixture gate')
            return original(*args)
        self._automatic_backups._create=delayed
        return True

    def backup_test_release(self):
        self.gate.set();return True

    def backup_test_count(self):
        return len(list(self.destination.glob('*.zip')))

    def backup_test_missing_folder(self):
        self.hidden_destination=self.destination.with_name('disconnected-test-folder')
        for path in (self.destination,self.hidden_destination):
            if not path.resolve().is_relative_to(self._store.path.parent.resolve()):raise ValueError('Fixture path')
        self.destination.rename(self.hidden_destination);return True

    def backup_test_restore_folder(self):
        for path in (self.destination,self.hidden_destination):
            if not path.resolve().is_relative_to(self._store.path.parent.resolve()):raise ValueError('Fixture path')
        self.hidden_destination.rename(self.destination);return True

    def backup_test_size(self):
        self._window.resize(980,720);return True


def run():
    base=ROOT/'.cache/automatic-backups';base.mkdir(parents=True,exist_ok=True)
    folder=Path(tempfile.mkdtemp(prefix='ui-',dir=base))
    logging.basicConfig(filename=folder/'test.log',level=logging.INFO,encoding='utf-8')
    before=fingerprint()
    api=BackupTestAPI(folder/'library.sqlite3',ROOT)
    # Embed the actual assets to test WebView2 without a loopback-network dependency.
    html=(ROOT/'web/index.html').read_text(encoding='utf-8')
    scripts=re.findall(r'<script src="([^"]+)" defer></script>',html)
    html=re.sub(r'<script src="[^"]+" defer></script>','',html)
    html=html.replace('<link rel="stylesheet" href="styles.css">','<style>'+(ROOT/'web/styles.css').read_text(encoding='utf-8')+'</style>')
    html=html.replace('</body>',''.join('<script>'+(ROOT/'web'/script).read_text(encoding='utf-8')+'</script>' for script in scripts)+'</body>')
    for asset in (ROOT/'web/assets').rglob('*'):
        if asset.is_file():
            reference='assets/'+asset.relative_to(ROOT/'web/assets').as_posix()
            if reference in html:
                url='data:'+(mimetypes.guess_type(asset.name)[0] or 'application/octet-stream')+';base64,'+base64.b64encode(asset.read_bytes()).decode('ascii')
                html=html.replace(reference,url)
    import webview
    window=webview.create_window('FeinList - automatic backup checks',html=html,js_api=api,width=1360,height=940,min_size=(980,720),hidden=True,focus=False,background_color='#101113')
    api._bind_window(window);report={}
    def work():
        try:
            for _ in range(120):
                if window.evaluate_js('Boolean(window.feinlistReady)'):break
                time.sleep(.1)
            else:raise TimeoutError('Application readiness')
            done=threading.Event()
            def received(result):report['result']=result;done.set()
            window.evaluate_js((ROOT/'tests/automatic_backups_smoke.js').read_text(encoding='utf-8'),callback=received)
            if not done.wait(90):raise TimeoutError('UI check deadline')
        except Exception as error:report['error']=str(error)
        finally:
            api._automatic_backups.close(wait=True)
            report['working_data_unchanged']=fingerprint()==before
            report['working_files_checked']=len(before)
            (folder/'result.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
            window.destroy()
    webview.start(work,gui='edgechromium',private_mode=True,storage_path=str(folder/'webview'))
    print(json.dumps({'report':str((folder/'result.json').relative_to(ROOT)),**report},ensure_ascii=True))
    return 0 if report.get('result',{}).get('ok') and report.get('working_data_unchanged') else 1


if __name__=='__main__':raise SystemExit(run())
