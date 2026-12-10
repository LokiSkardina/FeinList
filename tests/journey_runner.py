"""Opt-in journey workbench. All databases, commands and captures are isolated."""
import argparse
import json
import logging
import os
from pathlib import Path
import re
import threading
import time

ROOT=Path(__file__).resolve().parents[1]
os.environ["TEMP"]=os.environ["TMP"]=str(ROOT/".cache/tmp")
os.environ["PYWEBVIEW_LOG"]="error"

from feinlist.catalog_http import HTTPSClient, CatalogError
from tests.desktop_support import DesktopTestAPI


class JourneyAPI(DesktopTestAPI):
    def journey_capture_links(self):
        # Exercise the real URL validation without opening unrelated windows.
        import webbrowser
        if not hasattr(self,"_journey_links"):
            self._journey_links=[]
            def opened(url,*args,**kwargs):self._journey_links.append(url);return True
            webbrowser.open=opened
        return list(self._journey_links)

    def journey_window_size(self,width,height):
        if (width,height) not in ((980,720),(1280,720),(1360,940),(1600,900)):raise ValueError("Invalid test size")
        self._window.restore();self._window.resize(width,height)
        return True

    def journey_delete_failure(self,enabled=True):
        if self._store.path.parent.name!="interaction-final":raise ValueError("Only the interaction fixture supports controlled deletion failure")
        with self._store._connection(write=True) as c:
            c.execute("DROP TRIGGER IF EXISTS interaction_delete_failure")
            if enabled:c.execute("CREATE TRIGGER interaction_delete_failure BEFORE DELETE ON library_items WHEN old.id=2105 BEGIN SELECT RAISE(ABORT,'Controlled interaction test failure'); END")
        return True

    def journey_mode(self,mode="normal"):
        if mode not in ("normal","slow","offline","limit","no_poster"):raise ValueError("Invalid fixture mode")
        if not hasattr(self._catalog.http,"mode"):raise ValueError("Only fixture transport supports failures")
        self._catalog.http.mode=mode
        return True

    def journey_request_count(self):return getattr(self._catalog.http,"request_count",0)

    def journey_native_pickers(self):
        self._transfer_picker=self._pick_transfer_file
        return True

    def journey_prepare_files(self):
        from tests.journey_data import prepare
        return prepare(self._store.path.parent)

    def journey_backup_target(self,name):
        if not re.fullmatch(r"[a-z0-9-]+\.(json|zip|csv)",name):raise ValueError("Invalid fixture filename")
        self._transfer_selection=self._store.path.parent/"files"/name
        return True

    def journey_restore_file(self):
        source=ROOT/".cache/user-journey-20261023/collections/files/collection-with-cover.zip"
        self._transfer_selection=source
        return True

    def journey_transport(self,mode="public"):
        if mode=="public":self._catalog.http=PublicOnlyHTTP()
        elif mode=="fixtures":
            from tests.journey_fixtures import JourneyHTTP
            self._catalog.http=JourneyHTTP()
        else:raise ValueError("Unknown test transport")
        return True

    def journey_snapshot(self,name):
        if not re.fullmatch(r"[a-z0-9-]{1,60}",name):raise ValueError("Invalid capture name")
        from System import Action
        from System.IO import MemoryStream
        from Microsoft.Web.WebView2.Core import CoreWebView2CapturePreviewImageFormat
        stream=MemoryStream();tasks=[]
        try:
            self._window.native.Invoke(Action(lambda:tasks.append(self._window.native.webview.CoreWebView2.CapturePreviewAsync(CoreWebView2CapturePreviewImageFormat.Png,stream))))
            if not tasks[0].Wait(15000):raise TimeoutError("Capture")
            path=self._store.path.parent/(name+".png");path.write_bytes(bytes(stream.ToArray()))
            return str(path.relative_to(ROOT))
        finally:stream.Dispose()


class PublicOnlyHTTP(HTTPSClient):
    def request(self,provider,*args,**kwargs):
        if provider not in ("tvmaze","steam","steam_posters"):raise CatalogError("test_guard","Only keyless public sources are enabled for this test.")
        if (kwargs.get("params") or {}).get("key") or (kwargs.get("headers") or {}).get("Authorization"):raise AssertionError("Secrets are prohibited in public journey tests")
        return super().request(provider,*args,**kwargs)


def run():
    parser=argparse.ArgumentParser()
    parser.add_argument("--name",required=True)
    parser.add_argument("--network",choices=("public","fixtures"),default="fixtures")
    parser.add_argument("--script")
    args=parser.parse_args()
    if not re.fullmatch(r"[a-z0-9-]{1,60}",args.name):raise ValueError("Invalid test folder")
    folder=ROOT/".cache/user-journey-20261023"/args.name;folder.mkdir(exist_ok=True)
    commands=folder/"commands";commands.mkdir(exist_ok=True)
    logging.basicConfig(filename=folder/"journey.log",level=logging.INFO,encoding="utf-8")
    api=JourneyAPI(folder/"library.sqlite3",ROOT);api.journey_transport(args.network)
    import webview
    webview.settings["OPEN_EXTERNAL_LINKS_IN_BROWSER"]=False
    webview.settings["ALLOW_DOWNLOADS"]=False
    window=webview.create_window("FeinList — Journey "+args.name,url=api._assets,js_api=api,width=1360,height=940,min_size=(980,720),maximized=True,background_color="#101113",text_select=True)
    api._bind_window(window);stopped=threading.Event();window.events.closed+=stopped.set
    def evaluate(script):
        complete=threading.Event();report={}
        def receive(value):report["result"]=value;complete.set()
        started=time.perf_counter();window.evaluate_js("Promise.resolve().then(()=>eval("+json.dumps(script)+"))",callback=receive)
        while not complete.wait(.1):
            if stopped.is_set():raise RuntimeError("The test window closed during a check")
            if time.perf_counter()-started>180:raise TimeoutError("Journey script did not finish in 180 seconds")
        return {**report,"elapsed_seconds":round(time.perf_counter()-started,3)}
    def work():
        for _ in range(250):
            if stopped.is_set():return
            if window.evaluate_js("Boolean(window.feinlistReady)"):break
            stopped.wait(.1)
        else:raise TimeoutError("FeinList readiness")
        (folder/"ready.json").write_text(json.dumps({"ready":True,"database":str(api._store.path.relative_to(ROOT)),"network":args.network}),encoding="utf-8")
        if args.script:
            path=(ROOT/args.script).resolve()
            if not path.is_relative_to(ROOT):raise ValueError("Test script must be in FeinList")
            try:report=evaluate(path.read_text(encoding="utf-8"))
            except Exception as error:report={"error":type(error).__name__+": "+str(error)}
            (folder/(path.stem+"-result.json")).write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf-8")
            window.destroy();return
        while not stopped.wait(.15):
            for path in sorted(commands.glob("*.json")):
                if path.stem.endswith("-result") or path.with_name(path.stem+"-result.json").exists():continue
                try:
                    command=json.loads(path.read_text(encoding="utf-8"))
                    if command.get("close"):
                        path.with_name(path.stem+"-result.json").write_text('{"closed":true}',encoding="utf-8")
                        window.destroy();return
                    report=evaluate(command["script"])
                except Exception as error:report={"error":type(error).__name__+": "+str(error)}
                path.with_name(path.stem+"-result.json").write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf-8")
    webview.start(work,gui="edgechromium",private_mode=True,storage_path=str(folder/"webview"),http_server=True)


if __name__=="__main__":run()
