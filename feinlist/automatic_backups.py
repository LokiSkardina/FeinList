"""In-process scheduling of verified, existing-format library ZIP snapshots."""
import calendar
from contextlib import closing, contextmanager
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import tempfile
import threading
from uuid import uuid4
import zipfile

from .configuration import Configuration
from .storage import LibraryStore, ValidationError
from .transfer import TransferService, fingerprint, MAX_ARCHIVE, MAX_JSON, read_json

FREQUENCIES=('daily','weekly','monthly')
KEEP=7


class InterruptedBackup(Exception):
    pass


def utcnow():
    return datetime.now(timezone.utc)


def next_date(value,frequency):
    if frequency=='daily':return value+timedelta(days=1)
    if frequency=='weekly':return value+timedelta(days=7)
    year=value.year+(value.month==12);month=value.month%12+1
    return value.replace(year=year,month=month,day=min(value.day,calendar.monthrange(year,month)[1]))


def iso(value):
    return value.isoformat()


def parse_date(value):
    try:
        result=datetime.fromisoformat(value)
        return result if result.tzinfo else result.replace(tzinfo=timezone.utc)
    except (ValueError,TypeError):return None


def digest_file(path,cancel=lambda:False):
    digest=hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda:stream.read(1024*1024),b''):
            if cancel():raise InterruptedBackup()
            digest.update(chunk)
    return digest.hexdigest()


class AutomaticBackups:
    def __init__(self,transfer,clock=utcnow):
        self.transfer=transfer;self.store=transfer.store;self.root=transfer.root
        self.directory=self.store.path.parent
        self.config_file=self.directory/'automatic_backups.json'
        self.state_file=self.directory/'automatic_backup_state.json'
        self.work=self.directory/'.backup-work'
        self.clock=clock
        self._lock=threading.RLock();self._job_lock=threading.Lock()
        self._stop=threading.Event();self._wake=threading.Event();self._thread=None
        self._running=False;self._forced=False;self._generation=0
        self._error=None;self._retry_at=None;self._other=False

    def config(self):
        value=Configuration.read(self.config_file)
        return {'enabled':value.get('enabled') is True,'frequency':value.get('frequency') if value.get('frequency') in FREQUENCIES else 'daily','folder':value.get('folder')}

    def folder(self,config=None):
        value=(config or self.config()).get('folder')
        if not isinstance(value,dict) or set(value)!={'kind','path'} or not isinstance(value['path'],str):return None
        if value['kind']=='relative':
            path=(self.root/value['path']).resolve()
            if not path.is_relative_to(self.root):return None
            return path
        if value['kind']=='absolute' and Path(value['path']).is_absolute():return Path(value['path'])
        return None

    def validate_folder(self,path):
        path=Path(path).resolve()
        forbidden=(self.transfer.covers.directory.resolve(),self.transfer.covers.posters.resolve(),(self.root/'web').resolve(),self.work.resolve())
        if any(path==base or path.is_relative_to(base) for base in forbidden):
            raise ValidationError('Choose a backup folder outside FeinList images, web assets and temporary backup files.')
        if not path.is_dir():raise ValidationError('The backup folder is unavailable. Connect the drive or choose another folder.')
        probe=path/('.FeinList-write-check-'+uuid4().hex+'.tmp')
        try:
            with probe.open('xb') as stream:stream.write(b'FeinList');stream.flush();os.fsync(stream.fileno())
        except OSError:raise ValidationError('Cannot write to the backup folder. Check access or choose another folder.') from None
        finally:probe.unlink(missing_ok=True)
        return path

    def configure(self,changes=None,folder=None):
        changes=changes or {}
        if not isinstance(changes,dict) or set(changes)-{'enabled','frequency'}:raise ValidationError('Invalid automatic backup settings.')
        if 'enabled' in changes and type(changes['enabled']) is not bool:raise ValidationError('Choose whether automatic backups are enabled.')
        if 'frequency' in changes and changes['frequency'] not in FREQUENCIES:raise ValidationError('Choose Daily, Weekly or Monthly.')
        with Configuration(self.directory)._exclusive():
            config=self.config();previous=dict(config);config.update(changes)
            if folder is not None:
                path=self.validate_folder(folder)
                config['folder']={'kind':'relative','path':path.relative_to(self.root).as_posix()} if path.is_relative_to(self.root) else {'kind':'absolute','path':str(path)}
            if config['enabled']:
                path=self.folder(config)
                if path is None:raise ValidationError('Choose a backup folder first.')
                self.validate_folder(path)
            Configuration.write(self.config_file,config)
        if config!=previous:
            with self._lock:self._generation+=1;self._error=None;self._retry_at=None
        self._wake.set()
        return self.status()

    @staticmethod
    def _has_latest_backup(folder,state):
        managed=state.get('managed',[])
        if not folder or not isinstance(managed,list) or not managed or not isinstance(managed[-1],dict):return False
        name=managed[-1].get('name')
        if not isinstance(name,str) or not name.startswith('FeinList-Backup-') or Path(name).name!=name:return False
        try:return (folder/name).is_file() and not (folder/name).is_symlink()
        except OSError:return False

    def status(self):
        config=self.config();state=Configuration.read(self.state_file);folder=self.folder(config)
        same_folder=state.get('folder')==config['folder']
        due=parse_date(state.get('next_backup')) if same_folder and state.get('frequency')==config['frequency'] else None
        if not same_folder or not state.get('last_success') or not self._has_latest_backup(folder,state):due=None
        with self._lock:
            error=self._error or (state.get('error') if same_folder else None)
            label='in_progress' if self._running or self._forced or self._other else 'failed' if error else 'disabled' if not config['enabled'] else 'due' if not due or due<=self.clock() else 'up_to_date'
        return {'enabled':config['enabled'],'frequency':config['frequency'],'folder':str(folder) if folder else '',
            'keep':KEEP,'status':label,'error':error,'last_success':state.get('last_success'),
            'next_backup':iso(due or self.clock()) if config['enabled'] else None,'warning':state.get('warning') if same_folder else None}

    def start(self):
        with self._lock:
            if self._thread and self._thread.is_alive():return
            self._stop.clear()
            self._thread=threading.Thread(target=self._loop,name='FeinList backups',daemon=True);self._thread.start()

    def close(self,wait=False):
        self._stop.set();self._wake.set()
        if wait and self._thread:self._thread.join(timeout=3)

    def request(self):
        if not self.folder():raise ValidationError('Choose a backup folder first.')
        with self._lock:
            if not self._running:self._forced=True
            self._retry_at=None
        self.start();self._wake.set()
        return self.status()

    def _loop(self):
        while not self._stop.is_set():
            self._wake.clear()
            with self._lock:force=self._forced;self._forced=False
            try:self.check(force)
            except Exception:
                # No exception text or destination paths go into shared logs.
                with self._lock:self._error='Could not read automatic backup settings. Check the configuration and retry.'
            self._wake.wait(30)

    @contextmanager
    def _exclusive(self):
        self.directory.mkdir(parents=True,exist_ok=True)
        with (self.directory/'.automatic-backup.lock').open('a+b') as stream:
            stream.seek(0,2)
            if stream.tell()==0:stream.write(b'0');stream.flush()
            stream.seek(0);acquired=False
            try:
                try:
                    if os.name=='nt':
                        import msvcrt
                        msvcrt.locking(stream.fileno(),msvcrt.LK_NBLCK,1)
                    else:
                        import fcntl
                        fcntl.flock(stream.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
                    acquired=True
                except OSError:pass
                yield acquired
            finally:
                if acquired:
                    stream.seek(0)
                    if os.name=='nt':msvcrt.locking(stream.fileno(),msvcrt.LK_UNLCK,1)
                    else:fcntl.flock(stream.fileno(),fcntl.LOCK_UN)

    def _files(self,manifest):
        files={}
        for item in manifest['items']:
            for record in item.get('posters',{}).values():
                if record['path']:
                    path=(self.transfer.covers.directory.parent/record['path']).resolve()
                    if not any(path.is_relative_to(base.resolve()) for base in (self.transfer.covers.directory,self.transfer.covers.posters)):
                        raise ValidationError('A saved poster has an unsupported location. The backup was not created.')
                    files[path.relative_to(self.root).as_posix()]=path
                elif record['asset']:
                    path=(self.root/'web/assets'/record['asset']).resolve()
                    if path.parent!=(self.root/'web/assets').resolve():raise ValidationError('Invalid bundled cover reference.')
                    files[path.relative_to(self.root).as_posix()]=path
        return files

    @staticmethod
    def _stamps(files):
        result={}
        for name,path in files.items():
            try:
                info=path.stat()
                if not path.is_file():raise OSError()
                result[name]=(info.st_size,info.st_mtime_ns,info.st_ctime_ns,info.st_ino)
            except OSError:raise ValidationError('Some saved cover files are missing or unreadable. Restore the files and retry.') from None
        return result

    def _input(self,transfer=None):
        manifest,_,_=(transfer or self.transfer).snapshot(False)
        files=self._files(manifest);stamps=self._stamps(files)
        stable={key:value for key,value in manifest.items() if key!='created_at'}
        return manifest,files,stamps,fingerprint({'library':stable,'files':stamps})

    @staticmethod
    def _complete(manifest,missing):
        if missing or any(record['path'] and not record['file'] for item in manifest['items'] for record in item.get('posters',{}).values()):
            raise ValidationError('Some saved cover files could not be included. Restore the files and retry.')

    def _verify(self,path,manifest,cancel):
        if path.stat().st_size>MAX_ARCHIVE:raise ValidationError('The ZIP exceeds the existing Restore size limit. Previous backups were kept.')
        expected={'library.json'}|{item['cover_file'] for item in manifest['items'] if item['cover_file']}
        expected.update(record['file'] for item in manifest['items'] for record in item.get('posters',{}).values() if record['file'])
        with zipfile.ZipFile(path) as archive:
            names=archive.namelist()
            if len(names)!=len(expected) or set(names)!=expected:raise ValidationError('Backup verification failed. No previous backups were changed.')
            data=archive.read('library.json')
            if len(data)>MAX_JSON or read_json(data)!=manifest:raise ValidationError('Backup verification failed. No previous backups were changed.')
            self.transfer._manifest(data)
            for name in names:
                if cancel():raise InterruptedBackup()
                if name=='library.json':continue
                digest=hashlib.sha256()
                with archive.open(name) as stream:
                    for chunk in iter(lambda:stream.read(1024*1024),b''):
                        if cancel():raise InterruptedBackup()
                        digest.update(chunk)
                if digest.hexdigest()!=Path(name).stem:raise ValidationError('Backup image verification failed.')

    def check(self,force=False):
        if not self._job_lock.acquire(blocking=False):return False
        config=None;state={};generation=self._generation
        try:
            config=self.config();state=Configuration.read(self.state_file);now=self.clock()
            if not force and (not config['enabled'] or self._retry_at and self._retry_at>now):return False
            same=state.get('folder')==config['folder'] and state.get('frequency')==config['frequency']
            due=parse_date(state.get('next_backup')) if same else None
            if not force and due and due>now and self._has_latest_backup(self.folder(config),state):return False
            with self._exclusive() as acquired:
                with self._lock:self._other=not acquired
                if not acquired:return False
                # Another process may have finished while this one was waiting.
                state=Configuration.read(self.state_file)
                due=parse_date(state.get('next_backup')) if state.get('folder')==config['folder'] and state.get('frequency')==config['frequency'] else None
                if not force and due and due>now and self._has_latest_backup(self.folder(config),state):return False
                with self._lock:self._running=True;self._error=None
                cancel=lambda:self._stop.is_set() or generation!=self._generation or self.config()!=config
                folder=self.folder(config)
                if folder is None:raise ValidationError('Choose a backup folder first.')
                folder=self.validate_folder(folder)
                _,files,stamps,signature=self._input()
                if not force and state.get('folder')==config['folder'] and state.get('fingerprint')==signature and self._has_latest_backup(folder,state):
                    state.update(next_backup=iso(next_date(now,config['frequency'])),frequency=config['frequency'],error=None)
                    Configuration.write(self.state_file,state)
                    return False
                result=self._create(folder,files,stamps,signature,cancel)
                if cancel():raise InterruptedBackup()
                managed=state.get('managed',[]) if state.get('folder')==config['folder'] else []
                updated={**state}
                updated.update(folder=config['folder'],frequency=config['frequency'],last_success=iso(self.clock()),
                    next_backup=iso(next_date(self.clock(),config['frequency'])),fingerprint=signature,error=None,warning=None,
                    managed=[*managed,result])
                Configuration.write(self.state_file,updated)
                state=updated
                try:self._prune(folder,state)
                except OSError:
                    state['warning']='Backup saved. Older copies could not be checked; they were kept.'
                    try:Configuration.write(self.state_file,state)
                    except OSError:pass
                return True
        except InterruptedBackup:
            return False
        except Exception as error:
            message=str(error) if isinstance(error,ValidationError) else 'Could not complete the backup. Check folder access and free space, then retry.'
            with self._lock:self._error=message;self._retry_at=self.clock()+timedelta(minutes=10)
            # Failed snapshots never replace the last successful fingerprint/date.
            if config is not None:
                try:
                    state['error']=message
                    Configuration.write(self.state_file,state)
                except OSError:pass
            return False
        finally:
            with self._lock:self._running=False;self._other=False
            self._job_lock.release()

    def _create(self,folder,files,stamps,signature,cancel):
        estimate=sum(info[0] for info in stamps.values())+min(2*self.store.path.stat().st_size,MAX_JSON)+1024*1024
        self.work.mkdir(parents=True,exist_ok=True)
        if shutil.disk_usage(folder).free<estimate or shutil.disk_usage(self.work).free<estimate+self.store.path.stat().st_size:
            raise ValidationError('Not enough free space for a verified backup. Free space or choose another folder.')
        name='FeinList-Backup-'+self.clock().astimezone().strftime('%Y-%m-%d_%H-%M-%S')+'_'+uuid4().hex+'.zip'
        final=folder/name;temporary=folder/('.'+name+'.tmp')
        try:
            with tempfile.TemporaryDirectory(prefix='snapshot-',dir=self.work) as work, closing(sqlite3.connect(self.store.path,timeout=5)) as source:
                version=source.execute('PRAGMA data_version').fetchone()[0]
                database=Path(work)/'library.sqlite3'
                def progress(*_):
                    if cancel():raise InterruptedBackup()
                with closing(sqlite3.connect(database)) as target:source.backup(target,pages=128,progress=progress)
                snapshot=TransferService(LibraryStore(database),self.transfer.covers,self.root)
                if self._input(snapshot)[3]!=signature:raise ValidationError('The library changed during backup. It will be retried; previous backups are safe.')
                manifest,images,missing=snapshot.snapshot(True);self._complete(manifest,missing)
                if cancel():raise InterruptedBackup()
                # Also verify that each reference has the exact bytes captured in ZIP.
                for item in manifest['items']:
                    for record in item.get('posters',{}).values():
                        if record['path']:
                            path=(self.transfer.covers.directory.parent/record['path']).resolve()
                            if digest_file(path,cancel)!=Path(record['file']).stem:raise ValidationError('Cover files changed during backup. Retry when the changes finish.')
                archive=Path(work)/'backup.zip'
                snapshot.write_snapshot(archive,'zip',manifest,images,missing)
                del images
                self._verify(archive,manifest,cancel)
                with archive.open('rb') as src,temporary.open('xb') as dest:
                    for chunk in iter(lambda:src.read(1024*1024),b''):
                        if cancel():raise InterruptedBackup()
                        dest.write(chunk)
                    dest.flush();os.fsync(dest.fileno())
                self._verify(temporary,manifest,cancel)
                digest=digest_file(temporary,cancel)
                # Only this short final guard blocks library writers.
                with source:
                    source.execute('BEGIN IMMEDIATE')
                    if source.execute('PRAGMA data_version').fetchone()[0]!=version or self._stamps(files)!=stamps:
                        raise ValidationError('The library or covers changed during backup. Retry when the changes finish.')
                    if cancel():raise InterruptedBackup()
                    if os.name=='nt':os.rename(temporary,final)
                    else:os.link(temporary,final)
                return {'name':name,'sha256':digest}
        finally:temporary.unlink(missing_ok=True)

    def _prune(self,folder,state):
        managed=state['managed'];remaining=[]
        for record in managed[:-KEEP]:
            name=record.get('name','')
            if not name.startswith('FeinList-Backup-') or Path(name).name!=name:continue
            path=folder/name
            try:
                # Name alone never establishes ownership. Replaced files and links stay.
                if path.is_file() and not path.is_symlink() and digest_file(path)==record['sha256']:path.unlink()
            except OSError:
                remaining.append(record);state['warning']='Backup saved. Some older automatic copies could not be removed.'
        state['managed']=[*remaining,*managed[-KEEP:]]
        Configuration.write(self.state_file,state)
