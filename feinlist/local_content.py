"""Serve the existing read-only assets inside WebView2, without a TCP server."""
import logging
from base64 import b64encode
from urllib.parse import urlsplit

from .runtime import application_root

ORIGIN='https://feinlist.invalid'


def _boot_mark():
    try:
        svg=(application_root()/'web/assets/mark.svg').read_bytes()
    except OSError:
        return ''
    return '<img width="40" height="40" alt="" src="data:image/svg+xml;base64,'+b64encode(svg).decode('ascii')+'">'


BOOT_HTML='''<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>FeinList</title>
<style>
*{box-sizing:border-box}
body{margin:0;min-height:100vh;min-height:100dvh;display:grid;place-items:center;
background:radial-gradient(ellipse at 40% 45%,#dca88108,transparent 50%),
radial-gradient(ellipse at 65% 60%,#508b8508,transparent 50%),#101113;
color:#e8e6e3;font:15px/1.6 "Segoe UI",sans-serif}
.opening{padding:32px;text-align:center;max-width:100%}
.brand{display:flex;justify-content:center;align-items:center;gap:12px}
.brand img{flex:none}
h1{margin:0;font-size:26px;line-height:1.3;font-weight:600;letter-spacing:-1px}
h1 span{font-weight:300;color:#aaa7a6}
p{margin:22px 0 18px;color:#aaa7a6}
.progress{width:112px;height:2px;margin:auto;overflow:hidden;border-radius:2px;background:#ffffff0c}
.progress::after{content:"";display:block;width:40%;height:100%;border-radius:inherit;
background:#dca881;animation:opening 1.8s ease-in-out infinite}
@keyframes opening{from{transform:translateX(-100%)}to{transform:translateX(350%)}}
@media(prefers-reduced-motion:reduce){.progress::after{animation:none;margin:auto}}
</style>
</head>
<body>
<main class="opening" role="status" aria-live="polite">
<div class="brand"><!-- FeinList mark --><h1>Fein<span>List</span></h1></div>
<p>Opening your collection…</p>
<div class="progress" aria-hidden="true"></div>
</main>
</body>
</html>'''.replace('<!-- FeinList mark -->',_boot_mark())


def response(assets,uri,method='GET',etag=None):
    """Keep AssetApp's path, extension, cache and private-data restrictions."""
    parsed=urlsplit(uri)
    if parsed.scheme!='https' or parsed.netloc!='feinlist.invalid':return None
    result={}
    def start(status,headers):result.update(status=status,headers=headers)
    environ={'REQUEST_METHOD':method,'PATH_INFO':parsed.path,'QUERY_STRING':parsed.query}
    if etag:environ['HTTP_IF_NONE_MATCH']=etag
    body=assets(environ,start)
    try:data=b''.join(body)
    finally:
        if hasattr(body,'close'):body.close()
    code,reason=result['status'].split(' ',1)
    return int(code),reason,'\r\n'.join(name+': '+value for name,value in result['headers']),data


def open_local_content(window,assets):
    """Install before navigating: every app request is fulfilled from local files.

    The reserved .invalid hostname is only an origin, never a remote service.
    No file:// access flags, system proxy changes or folder-wide mapping.
    """
    from System import Action,Convert
    from System.IO import MemoryStream
    from Microsoft.Web.WebView2.Core import CoreWebView2WebResourceContext
    def install():
        core=window.native.webview.CoreWebView2
        def requested(sender,args):
            uri=str(args.Request.Uri)
            if urlsplit(uri).netloc!='feinlist.invalid':return
            try:
                headers=args.Request.Headers
                etag=headers.GetHeader('If-None-Match') if headers.Contains('If-None-Match') else None
                value=response(assets,uri,str(args.Request.Method),etag)
                if value is None:value=(403,'Forbidden','Content-Length: 0',b'')
            except Exception as error:
                # Static resource diagnostics contain no URL, query or key.
                logging.getLogger(__name__).error('Local resource failed: %s',type(error).__name__)
                value=(500,'Internal Server Error','Content-Length: 0',b'')
            code,reason,headers,data=value
            # Decode in .NET to avoid marshalling each byte through Python.NET
            # on the window thread. The response carries the original bytes.
            stream=MemoryStream(Convert.FromBase64String(b64encode(data).decode('ascii'))) if data else MemoryStream()
            args.Response=core.Environment.CreateWebResourceResponse(stream,code,reason,headers)
        core.AddWebResourceRequestedFilter(ORIGIN+'/*',CoreWebView2WebResourceContext.All)
        core.WebResourceRequested+=requested
        # Retain the Python callback while the native event owns it.
        window._feinlist_local_handler=requested
    window.native.Invoke(Action(install))
    window.load_url(ORIGIN+'/')
