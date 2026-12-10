"""Bounded HTTPS transport. Secrets and response bodies never enter errors/logs."""

import json
import socket
import threading
import time
from http.client import HTTPException
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from .configuration import VERSION
from .sources import SOURCES, CATALOGS

API_HOSTS = {host for source in SOURCES.values() for host in source.api_hosts}
IMAGE_HOSTS = {host for source in SOURCES.values() for host in source.image_hosts}


class CatalogError(Exception):
    def __init__(self, code, message, retry_after=None):
        super().__init__(message)
        self.code = code
        self.retry_after = retry_after


def pauses_search(error):
    """Source-wide failures must not turn the rest of a collection into errors."""
    return error.code in {"rate_limited","http_401","http_403","connection","timeout","invalid_response","response_size","not_configured","configuration","provider_error"} or error.code.startswith("http_5")


def omdb_failure(result):
    """Map provider text to fixed messages; never expose the response or a key."""
    error=str(result.get("Error","")).casefold()
    if "limit" in error:
        return CatalogError("rate_limited","The OMDb request quota has been reached. Resume after the quota resets; check your plan if needed.",60)
    if "api key" in error or "apikey" in error:
        return CatalogError("http_401","The OMDb key was not accepted. Check it in Settings.")
    if "too many" in error:
        return CatalogError("query","OMDb found too many matches. Refine the title.")
    return CatalogError("provider_error","OMDb could not process the request. Try later or add the work manually.")


def safe_url(url, hosts):
    if not isinstance(url, str) or len(url) > 2048 or any(ord(c) < 32 for c in url):
        raise CatalogError("unsafe_url", "The source returned an invalid URL.")
    try:
        parsed = urlsplit(url)
        valid = parsed.scheme == "https" and parsed.hostname in hosts and parsed.port in (None,443) and not parsed.username and not parsed.password and not parsed.fragment
    except ValueError:
        valid = False
    if not valid:
        raise CatalogError("unsafe_url", "Only HTTPS URLs of official sources are allowed.")
    return url


def retry_seconds(value, default=60):
    try:
        return max(1, int(value))
    except (TypeError, ValueError):
        try:
            return max(1, int((parsedate_to_datetime(value) - datetime.now(timezone.utc)).total_seconds()))
        except (TypeError, ValueError, OverflowError):
            return default


class SafeRedirect(HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, msg, headers, url):
        # Never forward a key or bearer token to another host, even an image CDN.
        safe_url(url, {urlsplit(request.full_url).hostname})
        return super().redirect_request(request, fp, code, msg, headers, url)


class HTTPSClient:
    def __init__(self):
        self._opener = build_opener(SafeRedirect())
        self._locks = {name:threading.Lock() for name in (*CATALOGS,"anilist","images")}
        self._next = {}
        self._cooldown = {}
        self._last_retry = {}

    def cooldown(self,provider,seconds=60):
        self._cooldown[provider] = time.monotonic() + seconds

    def request(self, provider, url, *, params=None, headers=None, payload=None, image=False, head=False, timeout=8, cancel=None):
        def interrupted():
            if cancel and cancel():raise CatalogError("cancelled", "The optional image operation was stopped.")
        interrupted()
        source=CATALOGS.get(provider) or SOURCES.get(provider)
        if not source:raise CatalogError("invalid_source","Unknown data source.")
        safe_url(url,set(source.image_hosts if image else source.api_hosts))
        if params:
            url += "?" + urlencode(params)
        body = json.dumps(payload,ensure_ascii=False).encode() if payload is not None else None
        request = Request(url, data=body, method="HEAD" if head else None, headers={"User-Agent":f"FeinList/{VERSION} (local personal library)", "Accept":"image/jpeg,image/png,image/webp" if image else "application/json", **({"Content-Type":"application/json"} if body else {}), **(headers or {})})
        key = "images" if image else provider
        while not self._locks[key].acquire(timeout=0.1):interrupted()
        try:
            interrupted()
            delay = self._cooldown.get(key,0) - time.monotonic()
            if delay > 0:
                raise CatalogError("rate_limited", f"The catalog has limited requests. Try again in {int(delay)+1} seconds.", int(delay)+1)
            interval = source.interval if source and not image else 0.15
            delay = self._next.get(key,0) - time.monotonic()
            if delay > 0:
                end=time.monotonic()+delay
                while time.monotonic()<end:
                    interrupted();time.sleep(min(0.1,max(0,end-time.monotonic())))
            try:
                self._next[key] = time.monotonic() + interval
                with self._opener.open(request, timeout=timeout) as response:
                    limit = 10 * 1024 * 1024 if image or provider == "steam" else 2 * 1024 * 1024
                    length = response.headers.get("Content-Length")
                    if length and int(length) > limit:
                        raise CatalogError("response_size", "The source response exceeds the size limit.")
                    if head:
                        interrupted()
                        return {"content_type":response.headers.get("Content-Type", ""),"content_length":int(length) if length else None}
                    chunks, size, deadline = [], 0, time.monotonic() + 12
                    while True:
                        interrupted()
                        if time.monotonic() > deadline:
                            raise CatalogError("timeout", "The source timed out. Try later or add the work manually.")
                        # read1 returns available bytes rather than waiting for a
                        # complete 64 KiB block from a slowly streaming server.
                        reader = response.read1 if cancel and hasattr(response,"read1") else response.read
                        chunk = reader(min(65536, limit + 1 - size))
                        if not chunk:
                            break
                        chunks.append(chunk); size += len(chunk)
                        if size > limit:
                            raise CatalogError("response_size", "The source response exceeds the size limit.")
                    if response.headers.get("X-RateLimit-Remaining") == "0":
                        reset = response.headers.get("X-RateLimit-Reset")
                        try: seconds = max(1, float(reset) - time.time())
                        except (TypeError,ValueError): seconds = 60
                        self._cooldown[key] = time.monotonic() + seconds
                    if response.headers.get("Retry-After"):
                        self._last_retry[key] = retry_seconds(response.headers.get("Retry-After"))
                    data = b"".join(chunks)
                    return (data, response.headers.get("Content-Type", "")) if image else json.loads(data)
            except HTTPError as error:
                interrupted()
                status = error.code
                # OMDb may return its JSON error with an HTTP rejection. Read a
                # bounded body only to classify known failures, never to log it.
                if provider=="omdb" and not image and status in (400,401,403,429):
                    try:
                        body=error.read(32769)
                        value=json.loads(body) if len(body)<=32768 else None
                        if isinstance(value,dict) and value.get("Response") in (False,"False"):
                            failure=omdb_failure(value)
                            if failure.code=="rate_limited":
                                self.cooldown(key,failure.retry_after)
                                raise failure from None
                            if failure.code in ("http_401","query"):raise failure from None
                    except (ValueError,UnicodeError,OSError,HTTPException):pass
                    finally:error.close()
                if status == 429:
                    seconds = retry_seconds(error.headers.get("Retry-After"))
                    self._cooldown[key] = time.monotonic() + seconds
                    raise CatalogError("rate_limited", f"The source request limit was reached. Try again in {seconds} seconds.", seconds) from None
                messages = {401:"The source key was not accepted. Check it in Settings.",403:"The source denied access. Check source permissions or try again later.",404:"This work is no longer available in the catalog."}
                raise CatalogError(f"http_{status}", messages.get(status,"The catalog server failed. Try later or add the work manually.")+f" (HTTP {status})") from None
            except (TimeoutError, socket.timeout):
                interrupted()
                raise CatalogError("timeout", "The source timed out. Manual entry is available.") from None
            except (URLError, OSError):
                interrupted()
                raise CatalogError("connection", "Could not connect to the catalog. Check your connection or add the work manually.") from None
            except HTTPException:
                interrupted()
                raise CatalogError("connection","The source connection ended before a complete response was received. Try again later.") from None
            except (ValueError, UnicodeError):
                interrupted()
                raise CatalogError("invalid_response", "The catalog returned an invalid response.") from None
        finally:
            self._locks[key].release()

    def graphql_error(self, errors):
        status = next((e.get("status") for e in errors if isinstance(e,dict) and e.get("status")), None)
        if status == 429:
            seconds = self._last_retry.get("anilist",60)
            self._cooldown["anilist"] = time.monotonic() + seconds
            raise CatalogError("rate_limited", f"AniList has limited requests. Try again in {seconds} seconds.",seconds)
        raise CatalogError("graphql", "AniList could not process the request. Try later or add the work manually.")
