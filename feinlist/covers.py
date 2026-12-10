"""Bounded image import. Only a native picker may authorize an external read."""

import base64
import hashlib
import os
import stat
import struct
import threading
import zlib
from functools import lru_cache, partial
from pathlib import Path
from uuid import uuid4

from .storage import ValidationError

MAX_BYTES = 10 * 1024 * 1024
MAX_PIXELS = 32_000_000
MAX_DIMENSION = 16384
SUFFIXES = {".png": "png", ".jpg": "jpeg", ".jpeg": "jpeg", ".webp": "webp"}
MIMES = {"png": "image/png", "jpeg": "image/jpeg", "webp": "image/webp"}


def _validate_png_stream(parts, width, height, depth, color, interlace):
    """Check zlib checksum, scanline lengths and filter bytes with bounded RAM.

    Chromium may decode a broken PNG as a partial/blank image successfully.
    Validate both regular scanlines and the seven Adam7 passes independently.
    """
    channels = {0:1, 2:3, 3:1, 4:2, 6:4}.get(color)
    allowed = {0:(1,2,4,8,16), 2:(8,16), 3:(1,2,4,8), 4:(8,16), 6:(8,16)}
    if not channels or depth not in allowed[color] or interlace not in (0, 1):
        raise ValueError()
    passes = ((0,0,8,8), (4,0,8,8), (0,4,4,8), (2,0,4,4), (0,2,2,4), (1,0,2,2), (0,1,1,2)) if interlace else ((0,0,1,1),)
    filters, expected = [], 0
    for x, y, dx, dy in passes:
        columns = max(0, (width - x + dx - 1) // dx)
        rows = max(0, (height - y + dy - 1) // dy)
        if not columns or not rows:
            continue
        stride = 1 + (columns * channels * depth + 7) // 8
        filters.extend(range(expected, expected + rows * stride, stride))
        expected += rows * stride
    filter_index, total = 0, 0
    decoder = zlib.decompressobj()
    packed = b"".join(parts)
    while packed:
        raw = decoder.decompress(packed, 1024 * 1024)
        packed = decoder.unconsumed_tail
        end = total + len(raw)
        if end > expected:
            raise ValueError()
        while filter_index < len(filters) and filters[filter_index] < end:
            if raw[filters[filter_index] - total] > 4:
                raise ValueError()
            filter_index += 1
        total = end
    if not decoder.eof or decoder.unused_data or total != expected:
        raise ValueError()


def image_info(data: bytes, suffix: str):
    """Validate the container and dimensions before the existing browser decoder.

    Browser Image.decode() checks the actual compressed image afterwards.
    """
    kind = SUFFIXES.get(suffix.lower())
    if not kind:
        raise ValidationError("Choose a JPG, PNG or WebP image. SVG import is not supported.")
    if not data or len(data) > MAX_BYTES:
        raise ValidationError("A cover must be between 1 byte and 10 MB.")
    width = height = 0
    try:
        if kind == "png":
            if data[:8] != b"\x89PNG\r\n\x1a\n":
                raise ValueError()
            offset, seen_data, ended = 8, False, False
            png_parts = []
            while offset + 12 <= len(data):
                length = struct.unpack(">I", data[offset:offset + 4])[0]
                tag = data[offset + 4:offset + 8]
                end = offset + 12 + length
                if end > len(data):
                    raise ValueError()
                payload = data[offset + 8:offset + 8 + length]
                crc = struct.unpack(">I", data[offset + 8 + length:end])[0]
                if zlib.crc32(tag + payload) & 0xFFFFFFFF != crc:
                    raise ValueError()
                if offset == 8:
                    if tag != b"IHDR" or length != 13:
                        raise ValueError()
                    width, height = struct.unpack(">II", payload[:8])
                    depth, color, compression, filtering, interlace = payload[8:13]
                    if compression or filtering:
                        raise ValueError()
                if tag == b"IDAT":
                    seen_data = True
                    png_parts.append(payload)
                if tag == b"IEND":
                    if length or end != len(data):
                        raise ValueError()
                    ended = True
                    break
                offset = end
            if not ended or not seen_data:
                raise ValueError()
        elif kind == "jpeg":
            if not data.startswith(b"\xff\xd8\xff") or not data.endswith(b"\xff\xd9"):
                raise ValueError()
            offset = 2
            while offset + 4 <= len(data):
                if data[offset] != 0xFF:
                    raise ValueError()
                while data[offset] == 0xFF:
                    offset += 1
                marker = data[offset]
                offset += 1
                if marker in (0xDA, 0xD9):
                    break
                if marker in range(0xD0, 0xD9) or marker == 0x01:
                    continue
                length = struct.unpack(">H", data[offset:offset + 2])[0]
                if length < 2 or offset + length > len(data):
                    raise ValueError()
                if marker in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
                    height, width = struct.unpack(">HH", data[offset + 3:offset + 7])
                    break
                offset += length
        else:
            if data[:4] != b"RIFF" or data[8:12] != b"WEBP" or struct.unpack("<I", data[4:8])[0] + 8 != len(data):
                raise ValueError()
            offset = 12
            while offset + 8 <= len(data):
                tag = data[offset:offset + 4]
                length = struct.unpack("<I", data[offset + 4:offset + 8])[0]
                payload = data[offset + 8:offset + 8 + length]
                if len(payload) != length or offset + 8 + length + (length % 2) > len(data):
                    raise ValueError()
                if tag == b"VP8X" and length >= 10:
                    width, height = int.from_bytes(payload[4:7], "little") + 1, int.from_bytes(payload[7:10], "little") + 1
                elif tag == b"VP8L" and length >= 5 and payload[0] == 0x2F and not width:
                    bits = int.from_bytes(payload[1:5], "little")
                    width, height = (bits & 0x3FFF) + 1, ((bits >> 14) & 0x3FFF) + 1
                elif tag == b"VP8 " and length >= 10 and payload[3:6] == b"\x9d\x01\x2a" and not width:
                    width, height = struct.unpack("<HH", payload[6:10])
                    width &= 0x3FFF
                    height &= 0x3FFF
                offset += 8 + length + length % 2
            if offset != len(data):
                raise ValueError()
    except (ValueError, IndexError, struct.error):
        raise ValidationError("The file is damaged or its contents do not match the image format.") from None
    if not width or not height:
        raise ValidationError("Could not determine the image size. Choose another file.")
    if width > MAX_DIMENSION or height > MAX_DIMENSION or width * height > MAX_PIXELS:
        raise ValidationError("The image exceeds 32 megapixels or 16,384 pixels per side.")
    if kind == "png":
        try:
            _validate_png_stream(png_parts, width, height, depth, color, interlace)
        except (ValueError, zlib.error):
            raise ValidationError("The PNG is damaged: image data validation failed. The previous cover was preserved.") from None
    return {"kind": kind, "mime": MIMES[kind], "width": width, "height": height}


class CoverManager:
    def __init__(self, directory: Path, project_root: Path, decoder):
        self.directory = directory
        self.root = project_root.resolve()
        self.posters = directory.parent / "posters"
        self.decoder = decoder
        self.lock = threading.RLock()
        self._pending = {}

    def cover_info(self, value, *, resolve_directory=Path.resolve):
        """Return the validated local file path and metadata, if displayable."""
        if not value:
            return None
        try:
            path = (self.root / value).resolve()
            if not path.is_relative_to(self.root):
                return None
            assets = resolve_directory(self.root / 'web/assets')
            if path.is_relative_to(assets):
                allowed = {'.svg', '.png', '.jpg', '.jpeg', '.webp', '.gif'}
            elif path.is_relative_to(resolve_directory(self.directory)) or path.is_relative_to(resolve_directory(self.posters)):
                allowed = {'.png', '.jpg', '.jpeg', '.webp', '.gif'}
            else:
                return None
            if path.suffix.lower() not in allowed:
                return None
            info = path.stat()
            if stat.S_ISREG(info.st_mode) and info.st_size <= MAX_BYTES:
                return path, info
        except (OSError, RuntimeError, TypeError, ValueError):
            return None

    def available(self, value):
        return self.cover_info(value) is not None

    def cover_lookup(self):
        """Reuse checks during one request, then observe file changes on the next."""
        resolve_directory = lru_cache(maxsize=3)(Path.resolve)
        return lru_cache(maxsize=2048)(partial(self.cover_info, resolve_directory=resolve_directory))

    def store_catalog(self, data, suffix, category="movie"):
        return self.store_variant(data,suffix,"official",category)

    def catalog_owned(self,value):
        try:
            path=(self.root/value).resolve()
            return path.is_relative_to(self.root) and path.parent in (self.directory.resolve(),(self.posters/'official/screen').resolve(),(self.posters/'official/games').resolve())
        except (OSError,ValueError,TypeError):return False

    def store_variant(self, data, suffix, kind, category):
        if kind not in ("official","generated","custom") or category not in ("movie","series","anime","cartoon","game"):
            raise ValidationError("Invalid poster type or category.")
        """Persist a verified catalog image once, without using external paths."""
        info = image_info(data,suffix)
        url = f"data:{info['mime']};base64," + base64.b64encode(data).decode("ascii")
        decoded = self.decoder(url)
        size = (decoded.get("width"),decoded.get("height")) if isinstance(decoded,dict) else None
        if not decoded or not decoded.get("ok") or size not in ((info["width"],info["height"]),(info["height"],info["width"])):
            raise ValidationError("The catalog returned a damaged image.")
        with self.lock:
            directory = (self.posters / kind / ("games" if category=="game" else "screen")).resolve()
            if not directory.is_relative_to(self.root):
                raise ValidationError("The cover directory must be inside FeinList.")
            directory.mkdir(parents=True,exist_ok=True)
            digest = hashlib.sha256(data).hexdigest()
            extension = "jpg" if info["kind"] == "jpeg" else info["kind"]
            path = directory / f"cat-{digest[:32]}.{extension}"
            if path.exists():
                if path.resolve().parent != directory or hashlib.sha256(path.read_bytes()).hexdigest() != digest:
                    raise ValidationError("Could not safely save the cover.")
            else:
                temporary = directory / f".cat-{uuid4().hex}.tmp"
                with temporary.open("xb") as stream:
                    stream.write(data); stream.flush(); os.fsync(stream.fileno())
                # Only a complete, flushed file becomes a referenced cover.
                os.replace(temporary,path)
            return path.relative_to(self.root).as_posix()

    def stage_selected(self, selected_path):
        """Call only with a path returned by the native picker (or test picker)."""
        source = Path(selected_path)
        if source.suffix.lower() not in SUFFIXES:
            raise ValidationError("Choose a JPG, PNG or WebP image. SVG import is not supported.")
        if not source.is_file() or source.stat().st_size > MAX_BYTES:
            raise ValidationError("The image is unavailable or exceeds 10 MB.")
        with source.open("rb") as stream:
            data = stream.read(MAX_BYTES + 1)
        info = image_info(data, source.suffix)
        url = f"data:{info['mime']};base64," + base64.b64encode(data).decode("ascii")
        decoded = self.decoder(url)
        size = (decoded.get("width"), decoded.get("height")) if isinstance(decoded, dict) else None
        if not decoded or not decoded.get("ok") or size not in ((info["width"], info["height"]), (info["height"], info["width"])):
            raise ValidationError("Could not open the image. It may be damaged; the previous cover was preserved.")
        directory = self.directory.resolve()
        if not directory.is_relative_to(self.root):
            raise ValidationError("The cover directory must be inside FeinList.")
        directory.mkdir(parents=True, exist_ok=True)
        token = uuid4().hex
        suffix = "jpg" if info["kind"] == "jpeg" else info["kind"]
        path = directory / f"fl-{token}.{suffix}"
        # Exclusive creation cannot overwrite any existing or shared image.
        with path.open("xb") as destination:
            destination.write(data)
            destination.flush()
            os.fsync(destination.fileno())
        with self.lock:
            self._pending[token] = {"path": path, "sha256": hashlib.sha256(data).hexdigest()}
        return {"token": token, "cover_url": url, "width": info["width"], "height": info["height"]}

    def fields(self, change, category="movie"):
        if change is None:
            return {}
        if not isinstance(change, dict):
            raise ValidationError("Invalid cover action.")
        if change.get("action") == "remove":
            return {"cover_path": None, "cover_mode": "none"}
        token = change.get("token")
        pending = self._pending.get(token) if change.get("action") == "replace" and isinstance(token, str) else None
        if pending is None:
            raise ValidationError("Choose the image again: the temporary selection is no longer available.")
        path = pending["path"].resolve()
        if path.parent != self.directory.resolve() or not path.is_relative_to(self.root) or path.stat().st_size > MAX_BYTES:
            raise ValidationError("The selected image is no longer available. Choose it again.")
        if hashlib.sha256(path.read_bytes()).hexdigest() != pending["sha256"]:
            raise ValidationError("The cover file changed after validation. Choose it again.")
        value=self.store_variant(path.read_bytes(),path.suffix,"custom",category)
        return {"cover_path": value, "cover_mode": "user"}

    def finish(self, change):
        if isinstance(change, dict) and change.get("action") == "replace":
            self._pending.pop(change.get("token"), None)

    def discard(self, token):
        with self.lock:
            self._pending.pop(token, None)
        # Retain unused copies conservatively. Never delete a shared/old cover,
        # including after a database error, cancellation or a crashed process.
        return True
