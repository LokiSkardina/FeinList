"""One local settings file and the existing private provider-key file."""

import json
import os
import threading
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4

from .storage import ValidationError
from .sources import SOURCES, KEY_FIELDS

VERSION = "0.9.2"
DEFAULTS = {"status_display":"full","cover_preference":"official","automatic_completion":True}


class Configuration:
    _lock = threading.RLock()

    def __init__(self,directory):
        self.directory = Path(directory)
        self.preferences = self.directory / "settings.json"
        self.keys = self.directory / "api_keys.json"

    @staticmethod
    def read(path):
        if not path.exists(): return {}
        try:
            if path.stat().st_size>32768: raise ValueError()
            value=json.loads(path.read_text(encoding="utf-8-sig"))
            if not isinstance(value,dict): raise ValueError()
            return value
        except (ValueError,OSError):
            raise ValidationError("Could not read the configuration. Check its JSON format; existing values were preserved.") from None

    @staticmethod
    def write(path,value):
        path.parent.mkdir(parents=True,exist_ok=True)
        temporary=path.with_name("."+path.name+"-"+uuid4().hex+".tmp")
        try:
            with temporary.open("x",encoding="utf-8") as stream:
                json.dump(value,stream,ensure_ascii=False,indent=2)
                stream.flush();os.fsync(stream.fileno())
            os.replace(temporary,path)
        finally:
            temporary.unlink(missing_ok=True)

    def get(self):
        with self._lock:
            value=self.read(self.preferences)
            return {"status_display":value.get("status_display") if value.get("status_display") in ("full","dot","hidden") else "full", "cover_preference":value.get("cover_preference") if value.get("cover_preference") in ("official","generated") else "official","automatic_completion":value.get("automatic_completion",True) is not False}

    @contextmanager
    def _exclusive(self):
        with self._lock:
            self.directory.mkdir(parents=True,exist_ok=True)
            with (self.directory/".configuration.lock").open("a+b") as stream:
                stream.seek(0,2)
                if stream.tell()==0:stream.write(b"0");stream.flush()
                stream.seek(0)
                if os.name=="nt":
                    import msvcrt
                    msvcrt.locking(stream.fileno(),msvcrt.LK_LOCK,1)
                else:
                    import fcntl
                    fcntl.flock(stream.fileno(),fcntl.LOCK_EX)
                try:yield
                finally:
                    stream.seek(0)
                    if os.name=="nt":msvcrt.locking(stream.fileno(),msvcrt.LK_UNLCK,1)
                    else:fcntl.flock(stream.fileno(),fcntl.LOCK_UN)

    def save(self,changes):
        if not isinstance(changes,dict) or set(changes)-set(DEFAULTS):
            raise ValidationError("Unknown interface setting.")
        if "status_display" in changes and changes["status_display"] not in ("full","dot","hidden"):
            raise ValidationError("Choose a status display mode.")
        if "cover_preference" in changes and changes["cover_preference"] not in ("official","generated"):
            raise ValidationError("Choose an official or generated cover preference.")
        if "automatic_completion" in changes and type(changes["automatic_completion"]) is not bool:
            raise ValidationError("Choose whether to automatically complete missing details.")
        with self._exclusive():
            value=self.read(self.preferences)
            value.pop("language",None)
            self.write(self.preferences,{**value,**changes})
            return self.get()

    def save_key(self,provider,value=None,remove=False):
        if provider not in KEY_FIELDS: raise ValidationError("Unknown data source.")
        return self.save_credentials(provider,{KEY_FIELDS[provider]:value},remove)

    def save_credentials(self,provider,values=None,remove=False):
        source=SOURCES.get(provider)
        if not source or not source.enabled or not source.credentials:raise ValidationError("Unknown credential-based data source.")
        fields={c.field for c in source.credentials}
        if remove is not True and (not isinstance(values,dict) or set(values)!=fields or any(
            not isinstance(value,str) or not value.strip() or len(value)>4096 or any(ord(c)<32 for c in value) for value in values.values())):
            raise ValidationError("Enter valid source credentials or disconnect the source.")
        with self._exclusive():
            keys=self.read(self.keys)
            for field in fields:keys[field]="" if remove is True else values[field].strip()
            self.write(self.keys,keys)
        return {"saved":remove is not True}
