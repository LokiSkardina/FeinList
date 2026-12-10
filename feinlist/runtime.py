"""Portable launch paths and a native WebView2 availability check."""
import ctypes
import importlib.util
import os
from pathlib import Path
import sys
import tempfile


def application_root():
    if getattr(sys,'frozen',False):return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parents[1]


def prepare_directories(root):
    for name in ('.data','logs','.cache/tmp','.cache/webview'):
        (root/name).mkdir(parents=True,exist_ok=True)
    os.environ['TEMP']=os.environ['TMP']=str(root/'.cache/tmp')
    tempfile.tempdir=str(root/'.cache/tmp')
    os.environ['PYWEBVIEW_LOG']='error'


def webview2_version(loader=None):
    """Use Microsoft's loader API, rather than assuming Edge means WebView2."""
    if sys.platform!='win32':return None
    if loader is None:
        package=importlib.util.find_spec('webview')
        if not package or not package.origin:return None
        architecture='win-x64' if ctypes.sizeof(ctypes.c_void_p)==8 else 'win-x86'
        loader=Path(package.origin).parent/'lib/runtimes'/architecture/'native/WebView2Loader.dll'
    try:
        library=ctypes.WinDLL(str(loader))
        available=library.GetAvailableCoreWebView2BrowserVersionString
        available.argtypes=[ctypes.c_wchar_p,ctypes.POINTER(ctypes.c_void_p)]
        available.restype=ctypes.c_int32
        value=ctypes.c_void_p()
        result=available(None,ctypes.byref(value))
        try:return ctypes.wstring_at(value) if result>=0 and value.value else None
        finally:
            if value.value:
                release=ctypes.WinDLL('ole32').CoTaskMemFree
                release.argtypes=[ctypes.c_void_p];release.restype=None
                release(value)
    except (OSError,AttributeError):return None


def show_error(message):
    if sys.platform=='win32':ctypes.windll.user32.MessageBoxW(None,message,'FeinList',0x10)
    elif sys.stderr:print(message,file=sys.stderr)
