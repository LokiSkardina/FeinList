"""Offline, isolated WebView2 measurements. Run with the project's Python only."""
import argparse
import ctypes
from ctypes import wintypes
import hashlib
import json
import os
from pathlib import Path
import random
import shutil
import sqlite3
import struct
import threading
import time
import zlib

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / ".cache/performance"
BASE.mkdir(parents=True, exist_ok=True)
for name in ("TEMP", "TMP"):
    os.environ[name] = str(ROOT / ".cache/tmp")
(ROOT / ".cache/tmp").mkdir(parents=True, exist_ok=True)

from feinlist.api import LibraryAPI


def protected_files():
    # Byte fingerprints only: no working SQLite connection or credential parsing.
    paths = [ROOT / ".data" / name for name in ("library.sqlite3", "library.sqlite3-wal", "library.sqlite3-shm", "api_keys.json", "settings.json")]
    paths += list((ROOT / ".data/covers").glob("*"))
    return {str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest() for p in paths if p.is_file()}


def memory_tree():
    """Working sets of this Python process and descendants, not other apps."""
    class Entry(ctypes.Structure):
        _fields_ = [("size", wintypes.DWORD), ("usage", wintypes.DWORD), ("pid", wintypes.DWORD), ("heap", ctypes.c_size_t), ("module", wintypes.DWORD), ("threads", wintypes.DWORD), ("parent", wintypes.DWORD), ("priority", wintypes.LONG), ("flags", wintypes.DWORD), ("name", wintypes.WCHAR * 260)]
    class Counters(ctypes.Structure):
        _fields_ = [("size", wintypes.DWORD), ("faults", wintypes.DWORD)] + [(name, ctypes.c_size_t) for name in ("peak_working", "working", "peak_paged", "paged", "peak_nonpaged", "nonpaged", "pagefile", "peak_pagefile", "private")]
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    kernel.OpenProcess.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel.Process32FirstW.argtypes = [wintypes.HANDLE, ctypes.POINTER(Entry)]
    kernel.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(Entry)]
    snapshot = kernel.CreateToolhelp32Snapshot(2, 0)
    entry = Entry(); entry.size = ctypes.sizeof(entry)
    entries = []
    more = kernel.Process32FirstW(snapshot, ctypes.byref(entry))
    while more:
        entries.append((entry.pid, entry.parent, entry.name))
        more = kernel.Process32NextW(snapshot, ctypes.byref(entry))
    kernel.CloseHandle(snapshot)
    ids = {os.getpid()}
    while True:
        expanded = ids | {pid for pid, parent, _ in entries if parent in ids}
        if expanded == ids: break
        ids = expanded
    psapi = ctypes.WinDLL("psapi")
    psapi.GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(Counters), wintypes.DWORD]
    output = []
    for pid, _, name in entries:
        if pid not in ids: continue
        handle = kernel.OpenProcess(0x410, False, pid)
        if not handle: continue
        counters = Counters(); counters.size = ctypes.sizeof(counters)
        if psapi.GetProcessMemoryInfo(handle, ctypes.byref(counters), counters.size):
            output.append({"name":name,"working_bytes":counters.working,"private_bytes":counters.private})
        kernel.CloseHandle(handle)
    return {"processes":output,"working_bytes":sum(p["working_bytes"] for p in output),"private_bytes":sum(p["private_bytes"] for p in output)}


def image_bytes(index):
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xffffffff)
    rng = random.Random(index)
    pixels = b"".join(b"\0" + rng.randbytes(120 * 3) for _ in range(180))
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 120, 180, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(pixels)) + chunk(b"IEND", b"")


class PerformanceAPI(LibraryAPI):
    def __init__(self, database, root):
        super().__init__(database, root)
        self._measurements = []

    def get_library(self, filters=None):
        start = time.perf_counter()
        result = super().get_library(filters)
        self._measurements.append({"ms":(time.perf_counter()-start)*1000,"items":len(result.get("data",{}).get("items",[]))})
        return result

    def test_metrics(self):
        result = {"backend":self._measurements[:],"memory":memory_tree()}
        self._measurements.clear()
        return result

    def test_resize(self,width,height):
        if (width,height) not in ((980,720),(1360,940),(1706,1000)):raise ValueError("Unsupported test size")
        self._window.resize(width,height)
        return True

    def test_capture(self,name):
        if name not in ("home","collection","hover","detail","settings","narrow","last-row","collection-selection","collection-menu"):raise ValueError("Invalid screenshot name")
        from System import Action
        from System.IO import MemoryStream
        from Microsoft.Web.WebView2.Core import CoreWebView2CapturePreviewImageFormat
        stream=MemoryStream();tasks=[]
        try:
            self._window.native.Invoke(Action(lambda:tasks.append(self._window.native.webview.CoreWebView2.CapturePreviewAsync(CoreWebView2CapturePreviewImageFormat.Png,stream))))
            if not tasks[0].Wait(15000):raise TimeoutError("Screenshot")
            path=self._store.path.parent/(name+".png")
            path.write_bytes(bytes(stream.ToArray()))
            return str(path.relative_to(ROOT))
        finally:stream.Dispose()


def run():
    parser = argparse.ArgumentParser()
    parser.add_argument("--label", required=True)
    parser.add_argument("--count", type=int, required=True)
    parser.add_argument("--covers", action="store_true")
    parser.add_argument("--experiment", action="store_true")
    parser.add_argument("--verify", action="store_true")
    args = parser.parse_args()
    if args.count not in (100, 1000, 1383, 5000, 10000): raise ValueError("Unsupported fixture size")
    if not args.label.replace("-", "").isalnum(): raise ValueError("Invalid label")
    before = protected_files()
    baseline = BASE / "protected-before.json"
    if not baseline.exists(): baseline.write_text(json.dumps(before), encoding="utf-8")
    source_copy = BASE / "source-before"
    if args.label == "before" and not source_copy.exists():
        source_copy.mkdir()
        for name in ("web", "feinlist"):
            shutil.copytree(ROOT / name, source_copy / name, ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copy2(ROOT / "main.py", source_copy / "main.py")
    name = f"{args.label}-{args.count}-{'covers' if args.covers else 'blank'}"
    folder = BASE / (name + "-" + str(time.time_ns()))
    folder.mkdir()
    api = PerformanceAPI(folder / "library.sqlite3", ROOT)
    api._store.initialize()
    api._covers.mkdir()
    rows = []
    for index in range(args.count):
        cover = None
        if args.covers:
            path = api._covers / f"cover-{index}.png"
            path.write_bytes(image_bytes(index))
            cover = path.relative_to(ROOT).as_posix()
        rows.append((f"История {index:05d}", f"Story {index:05d}", ("movie","series","anime","cartoon")[index % 4], 1980+index%45, "completed" if index%3==0 else None, cover, "Описание. "*30, "[\"Драма\"]", f"2026-01-01T00:00:{index%60:02d}", "2026-01-01"))
    with sqlite3.connect(api._store.path) as connection:
        connection.executemany("INSERT INTO library_items(title,original_title,category,release_year,status,cover_path,description,genres,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?)", rows)
    del rows
    import webview
    window = webview.create_window("FeinList — isolated performance", getattr(api, "_assets", str(ROOT / "web/index.html")), width=1360, height=940, min_size=(980,720), js_api=api, background_color="#101113")
    api._bind_window(window)
    result = {"label":args.label,"count":args.count,"covers":args.covers,"fixture_image":"unique seeded noise PNG 120x180, about 65 KB" if args.covers else None}
    def started():
        try:
            if not window.events.loaded.wait(30): raise TimeoutError("Window load")
            for _ in range(300):
                if window.evaluate_js("Boolean(window.feinlistReady)"): break
                time.sleep(.1)
            else: raise TimeoutError("Application readiness")
            if args.experiment:
                window.evaluate_js("""(() => {
                    const style=document.createElement('style');
                    style.textContent='.large-collection {grid-auto-rows:var(--card-height)}';
                    document.head.append(style);
                    const original=updateGrid;
                    updateGrid=function(...args){original(...args); const grid=document.querySelector('#collection-grid'), card=grid?.firstElementChild; if(card?.matches('.media-card')) grid.style.setProperty('--card-height',card.getBoundingClientRect().height+'px');};
                })()""")
            finished = threading.Event()
            def received(value):
                result.update(value or {"error":"Empty benchmark result"}); finished.set()
            window.evaluate_js((ROOT / "tests/performance_smoke.js").read_text(encoding="utf-8"), callback=received)
            if not finished.wait(240): raise TimeoutError("Benchmark deadline")
            if args.verify and result.get("ok"):
                verified=threading.Event()
                def receive_checks(value):
                    result["regressions"]=value;verified.set()
                window.evaluate_js((ROOT/"tests/optimization_smoke.js").read_text(encoding="utf-8"),callback=receive_checks)
                if not verified.wait(120):raise TimeoutError("Regression deadline")
                if not result["regressions"].get("ok"):result["ok"]=False
                if result.get("ok"):
                    collection_finished=threading.Event()
                    def receive_collection(value):
                        result["collection_regressions"]=value;collection_finished.set()
                    window.evaluate_js((ROOT/"tests/collection_performance_smoke.js").read_text(encoding="utf-8"),callback=receive_collection)
                    if not collection_finished.wait(90):raise TimeoutError("Collection regression deadline")
                    if not result["collection_regressions"].get("ok"):result["ok"]=False
            result["protected_files_unchanged"] = protected_files() == before
        except Exception as error:
            result["error"] = type(error).__name__ + ": " + str(error)
        finally:
            (BASE / f"{name}.json").write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding="utf-8")
            window.destroy()
    webview.start(started, gui="edgechromium", debug=False, private_mode=True, storage_path=str(folder / "webview"), http_server=True)
    if hasattr(api, "_close"): api._close()
    print(json.dumps({k:result.get(k) for k in ("label","count","covers","ok","error","scroll","protected_files_unchanged")},ensure_ascii=True))
    return 0 if result.get("ok") and result.get("protected_files_unchanged") else 1


if __name__ == "__main__":
    raise SystemExit(run())
