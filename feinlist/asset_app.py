"""Same-origin, read-only web assets and local covers; never expose .data."""
import mimetypes
from pathlib import Path
from urllib.parse import quote, unquote
from wsgiref.util import FileWrapper


class AssetApp:
    def __init__(self, root, covers):
        root = Path(root).resolve()
        self.web = (root / "web").resolve()
        self.covers = Path(covers).resolve()
        self.posters = self.covers.parent / "posters"
        if not self.web.is_relative_to(root) or not self.covers.is_relative_to(root):
            raise ValueError("Asset directories must stay inside FeinList")

    def cover_url(self, path, stat):
        if path.is_relative_to(self.posters):
            relative=path.relative_to(self.posters).as_posix()
            return "/local-posters/"+quote(relative,safe="/")+f"?v={stat.st_mtime_ns:x}-{stat.st_size:x}"
        relative = path.relative_to(self.covers).as_posix()
        return "/local-covers/" + quote(relative, safe="/") + f"?v={stat.st_mtime_ns:x}-{stat.st_size:x}"

    def __call__(self, environ, start_response):
        method = environ.get("REQUEST_METHOD", "GET")
        if method not in ("GET", "HEAD"):
            start_response("405 Method Not Allowed", [("Allow", "GET, HEAD"), ("Content-Length", "0")]); return []
        requested = unquote(environ.get("PATH_INFO", "/"))
        poster=requested.startswith("/local-posters/")
        cover = poster or requested.startswith("/local-covers/")
        base = self.posters if poster else self.covers if cover else self.web
        prefix="/local-posters/" if poster else "/local-covers/"
        relative = requested[len(prefix):] if cover else requested.lstrip("/") or "index.html"
        allowed = {".png", ".jpg", ".jpeg", ".webp", ".gif"} if cover else {".html", ".css", ".js", ".svg", ".png", ".jpg", ".jpeg", ".webp", ".gif", ".ico", ".json"}
        try:
            if "\\" in relative or any(part.startswith(".") or ":" in part for part in relative.split("/")):
                raise ValueError()
            path = (base / relative).resolve()
            if not path.is_relative_to(base) or path.suffix.lower() not in allowed or not path.is_file():
                raise ValueError()
            stat = path.stat()
            if cover and stat.st_size > 10 * 1024 * 1024: raise ValueError()
            etag = f'"{stat.st_mtime_ns:x}-{stat.st_size:x}"'
            headers = [("ETag", etag), ("Cache-Control", "private, max-age=31536000, immutable" if cover and environ.get("QUERY_STRING") == "v="+etag.strip('"') else "no-cache"), ("X-Content-Type-Options", "nosniff")]
            if environ.get("HTTP_IF_NONE_MATCH") == etag:
                start_response("304 Not Modified", headers); return []
            mime = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
            headers += [("Content-Type", mime), ("Content-Length", str(stat.st_size))]
            if method == "HEAD":
                start_response("200 OK", headers); return []
            stream = path.open("rb")
        except (OSError, ValueError):
            start_response("404 Not Found", [("Content-Length", "0")]); return []
        start_response("200 OK", headers)
        return FileWrapper(stream)
